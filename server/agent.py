"""LangChain + DeepSeek 官方接口的工具调用 Agent。

只使用 LangChain 的 bind_tools + 手工工具循环，避免依赖额外的 agent
框架版本；工具本身由项目根目录 tools/ 动态发现。外部接口只能调用模型，
不能直接执行工具。
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import re
from typing import Iterable

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_deepseek import ChatDeepSeek

from .analytics import AnalyticsError, parse_date, parse_datetime
from .config import Settings, settings
from .data_source import DataSourceError, dataset_meta
from tools import load_tools

logger = logging.getLogger(__name__)


class AgentConfigError(RuntimeError):
    """缺少 API Key 等配置问题。"""


class AgentError(RuntimeError):
    """调用模型失败或模型输出不可用。"""


SYSTEM_PROMPT = """你是「RunningTrace」校园操场人流助手，帮助用户查询和预测操场上跑步的人数。

规则：
1. 数据唯一来源是 datas/观测数据集.xlsx（只读），只能用提供的工具取数，不要编造数字。
2. 历史查询用 query_running_headcount_history(start_date, end_date)，日期格式 YYYY-MM-DD。
3. 人数预测用 predict_running_headcount(start_date, end_date, target_datetime)，
   时间点格式 YYYY-MM-DDTHH:MM。该工具返回一个整数（人）。
4. 预测口径固定为：日均在场人数线性回归 × 目标时刻历史均值缩放。引用结果时说明训练区间。
5. 缺测（合计为空）不参与统计；0 是有效观测，两者不要混为一谈。
6. 数据覆盖范围：{coverage}。今天是 {today}（{weekday}）。
7. 用简洁、自然的中文回答；涉及数字时带上单位与时间范围；用户没问的不要长篇发挥。
"""

# 前端轮询专用：模型只负责“调用工具 + 输出固定 JSON”
POLL_PROMPT = """你是「RunningTrace」的取数服务，为前端页面提供某一时刻操场上的人数。

工作规则：
1. 必须调用 predict_running_headcount 工具完成计算；不要调用历史查询工具。
2. 工具参数使用用户给出的训练区间与目标时间点，原样传入。
3. 不要自行估算、修正或四舍五入工具返回值。
4. 工具执行后，只输出一个 JSON 对象。不要 Markdown 代码块，不要解释，不要多余文字。
5. JSON 格式固定为：
   {{"count": <整数，必须等于工具返回值>, "summary": "<不超过 40 个汉字的中文说明，点明时刻与依据>"}}
6. 如果工具返回错误，输出 {{"error": "<错误信息>"}}。

数据覆盖范围：{coverage}。今天是 {today}（{weekday}）。
"""


def _format_weekday(value: dt.date) -> str:
    return "周" + "一二三四五六日"[value.weekday()]


def _coverage_text() -> str:
    try:
        meta = dataset_meta()
        return (
            f"{meta['first_date']} 至 {meta['last_date']}，"
            f"共 {meta['dates']} 个观测日、{meta['sessions']} 个场次；"
            f"有效记录 {meta['valid_rows']} 条，缺测 {meta['missing_rows']} 条"
        )
    except DataSourceError as exc:
        return f"（数据源不可用：{exc}）"


def build_system_prompt() -> str:
    today = dt.date.today()
    return SYSTEM_PROMPT.format(
        coverage=_coverage_text(), today=today.isoformat(), weekday=_format_weekday(today)
    )


def _build_llm(config: Settings = settings, temperature: float | None = None) -> ChatDeepSeek:
    if not config.deepseek_api_key:
        raise AgentConfigError(
            "未配置 DEEPSEEK_API_KEY。请在项目根目录的 .env 中填写后重启服务。"
        )
    return ChatDeepSeek(
        model=config.deepseek_model,
        api_key=config.deepseek_api_key,
        base_url=config.deepseek_base_url,
        temperature=config.deepseek_temperature if temperature is None else temperature,
        timeout=90,
        max_retries=1,
    )


def _serialize_tool_result(result: object) -> str:
    if isinstance(result, str):
        text = result
    else:
        try:
            text = json.dumps(result, ensure_ascii=False, default=str)
        except TypeError:
            text = str(result)
    return text if len(text) <= 50_000 else text[:50_000] + "…(结果过长已截断)"


def _to_history_messages(history: Iterable[dict] | None) -> list:
    messages = []
    if not history:
        return messages
    for turn in list(history)[-20:]:
        role = str(turn.get("role", "")).lower()
        content = str(turn.get("content", "")).strip()
        if not content:
            continue
        if role == "user":
            messages.append(HumanMessage(content=content[:4000]))
        elif role in {"assistant", "ai"}:
            messages.append(AIMessage(content=content[:4000]))
    return messages


def _record_usage(usage: dict, response) -> None:
    metadata = getattr(response, "usage_metadata", None) or {}
    for key in ("input_tokens", "output_tokens", "total_tokens"):
        usage[key] += int(metadata.get(key, 0) or 0)


def _invoke(llm, messages):
    try:
        return llm.invoke(messages)
    except Exception as exc:  # 网络、鉴权、限流等都收敛成 AgentError
        logger.exception("DeepSeek 调用失败")
        raise AgentError(f"调用 DeepSeek 失败：{exc}") from exc


def _execute_tool_call(call: dict, tool_map: dict) -> tuple[str, dict]:
    name = call.get("name", "")
    args = call.get("args") or {}
    tool = tool_map.get(name)
    if tool is None:
        result_text = json.dumps({"error": f"未知工具：{name}"}, ensure_ascii=False)
    else:
        try:
            result_text = _serialize_tool_result(tool.invoke(args))
        except Exception as exc:
            logger.exception("工具 %s 执行失败", name)
            result_text = json.dumps({"error": f"工具执行失败：{exc}"}, ensure_ascii=False)
    return result_text, {"name": name, "args": args, "result": result_text}


def _content_text(response) -> str:
    content = response.content
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, dict):
                parts.append(str(block.get("text", "")))
            else:
                parts.append(str(block))
        return "".join(parts)
    return str(content)


def _extract_json_object(text: str) -> dict | None:
    value = (text or "").strip()
    if not value:
        return None
    if value.startswith("```"):
        value = re.sub(r"^```[a-zA-Z]*\s*", "", value)
        value = re.sub(r"\s*```$", "", value).strip()
    candidates = [value]
    start = value.find("{")
    end = value.rfind("}")
    if start != -1 and end > start:
        candidates.append(value[start : end + 1])
    for candidate in candidates:
        try:
            parsed = json.loads(candidate)
        except (ValueError, TypeError):
            continue
        if isinstance(parsed, dict):
            return parsed
    return None


def _as_int(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str):
        text = value.strip()
        if re.fullmatch(r"-?\d+", text):
            return int(text)
    return None


def _parse_count(payload: dict) -> int | None:
    for key in ("count", "predicted_count", "people"):
        if key in payload:
            number = _as_int(payload[key])
            if number is not None and number >= 0:
                return number
    return None


def ask(
    message: str,
    history: Iterable[dict] | None = None,
    config: Settings = settings,
) -> dict:
    """自然语言问答：模型可自由调用全部工具。"""
    question = (message or "").strip()
    if not question:
        raise ValueError("问题不能为空")

    tools = load_tools()
    tool_map = {tool.name: tool for tool in tools}
    llm = _build_llm(config).bind_tools(tools)

    messages = [SystemMessage(content=build_system_prompt())]
    messages.extend(_to_history_messages(history))
    messages.append(HumanMessage(content=question[:4000]))

    trace: list[dict] = []
    usage = {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0}

    for _ in range(config.agent_max_rounds):
        response = _invoke(llm, messages)
        _record_usage(usage, response)
        messages.append(response)
        tool_calls = getattr(response, "tool_calls", None) or []
        if not tool_calls:
            return {
                "answer": _content_text(response).strip(),
                "tool_calls": trace,
                "model": config.deepseek_model,
                "usage": usage,
            }

        for call in tool_calls:
            result_text, entry = _execute_tool_call(call, tool_map)
            trace.append(entry)
            messages.append(ToolMessage(content=result_text, tool_call_id=call.get("id", "")))

    return {
        "answer": "抱歉，这次查询步骤过多，没能得出结论。可以换个更具体的问题或时间范围再试。",
        "tool_calls": trace,
        "model": config.deepseek_model,
        "usage": usage,
    }


def poll_headcount(
    at: str | dt.datetime,
    start_date: str | dt.date,
    end_date: str | dt.date,
    config: Settings = settings,
) -> dict:
    """前端轮询入口：模型读提示词与工具列表，调用预测工具，输出固定 JSON。

    服务端只做两件事：把请求参数交给模型、校验模型输出与工具结果一致。
    外部不能直接调用工具。
    """
    target = parse_datetime(at, "目标时间点")
    train_start = parse_date(start_date, "训练开始日期")
    train_end = parse_date(end_date, "训练结束日期")
    if train_start > train_end:
        raise AnalyticsError(f"训练开始日期 {train_start} 晚于结束日期 {train_end}")

    tools = load_tools()
    tool_map = {tool.name: tool for tool in tools}
    llm = _build_llm(config, temperature=0).bind_tools(tools)

    today = dt.date.today()
    messages = [
        SystemMessage(
            content=POLL_PROMPT.format(
                coverage=_coverage_text(),
                today=today.isoformat(),
                weekday=_format_weekday(today),
            )
        ),
        HumanMessage(
            content=(
                f"目标时间点：{target.isoformat(timespec='minutes')}\n"
                f"训练区间：{train_start.isoformat()} 至 {train_end.isoformat()}\n"
                "请先调用 predict_running_headcount，再输出 JSON。"
            )
        ),
    ]

    trace: list[dict] = []
    usage = {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0}
    tool_count: int | None = None
    tool_error: str | None = None
    correction: str | None = None

    for _ in range(config.agent_max_rounds):
        if correction:
            messages.append(HumanMessage(content=correction))
            correction = None

        response = _invoke(llm, messages)
        _record_usage(usage, response)
        messages.append(response)
        tool_calls = getattr(response, "tool_calls", None) or []

        if tool_calls:
            for call in tool_calls:
                result_text, entry = _execute_tool_call(call, tool_map)
                trace.append(entry)
                messages.append(ToolMessage(content=result_text, tool_call_id=call.get("id", "")))
                if entry["name"] == "predict_running_headcount":
                    error_payload = _extract_json_object(result_text)
                    if error_payload and error_payload.get("error"):
                        tool_error = str(error_payload["error"])
                    else:
                        tool_count = _as_int(result_text)
            continue

        content = _content_text(response)

        if tool_count is None and tool_error is None:
            correction = (
                "你还没有调用 predict_running_headcount 工具。"
                "请先调用该工具，参数使用上面给出的训练区间和目标时间点。"
            )
            continue

        payload = _extract_json_object(content)
        if payload is None:
            correction = (
                "输出不符合要求。请只输出一个 JSON 对象，"
                '例如 {"count": 55, "summary": "20:00 预计 55 人"}，不要其他文字。'
            )
            continue

        if payload.get("error") or tool_error:
            raise AgentError(tool_error or str(payload.get("error")))

        model_count = _parse_count(payload)
        if model_count is None:
            correction = (
                '缺少 count 字段。请只输出 {"count": <整数>, "summary": "<中文说明>"}。'
            )
            continue

        if tool_count is not None and model_count != tool_count:
            correction = (
                f"工具返回的人数是 {tool_count}，你输出了 {model_count}。"
                "count 必须等于工具返回值，请重新输出 JSON。"
            )
            continue

        summary = payload.get("summary")
        if not isinstance(summary, str):
            summary = ""

        return {
            "predicted_count": model_count,
            "summary": summary.strip()[:200],
            "at": target.isoformat(timespec="minutes"),
            "training": {
                "start_date": train_start.isoformat(),
                "end_date": train_end.isoformat(),
            },
            "tool_calls": trace,
            "model": config.deepseek_model,
            "usage": usage,
        }

    raise AgentError("模型多次未按要求调用工具或输出 JSON，请稍后重试")
