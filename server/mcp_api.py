"""MCP 工具接口。

两条通道：
* `/mcp`：标准 MCP Streamable HTTP（JSON-RPC），供 MCP 客户端/其他服务器使用；
* `/api/mcp/tools...`：同一套工具的 REST 目录、详情与调用接口，便于非 MCP 调用方。

工具本身仍由项目根目录 `tools/` 动态加载。
"""

from __future__ import annotations

import json
from typing import Any

from mcp.server import Server
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import CallToolResult, ListToolsResult, TextContent, Tool
from pydantic import ValidationError

from . import __version__
from .config import settings
from tools import load_tools


def _schema(tool) -> dict[str, Any]:
    if tool.args_schema is None:
        return {"type": "object", "properties": {}}
    return tool.args_schema.model_json_schema()


def tool_specs() -> list[dict[str, Any]]:
    """当前动态加载到的工具目录（名称、说明、参数 JSON Schema）。"""
    return [
        {
            "name": tool.name,
            "description": tool.description,
            "input_schema": _schema(tool),
        }
        for tool in load_tools()
    ]


def get_tool_spec(name: str) -> dict[str, Any] | None:
    for spec in tool_specs():
        if spec["name"] == name:
            return spec
    return None


def _error_message(exc: Exception) -> str:
    if isinstance(exc, ValidationError):
        parts = []
        for error in exc.errors():
            location = ".".join(str(part) for part in error.get("loc", ()))
            message = str(error.get("msg", "参数不合法"))
            parts.append(f"{location}: {message}" if location else message)
        return "参数错误：" + "；".join(parts)
    return str(exc) or exc.__class__.__name__


def _error_result(name: str, message: str) -> dict[str, Any]:
    payload = {"error": message}
    return {
        "name": name,
        "is_error": True,
        "content": json.dumps(payload, ensure_ascii=False),
        "result": payload,
    }


def invoke_tool(name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
    """执行工具，返回统一的 {name, is_error, content, result}。"""
    tool_map = {tool.name: tool for tool in load_tools()}
    tool = tool_map.get(name)
    if tool is None:
        return _error_result(name, f"未知工具：{name}")

    try:
        raw = tool.invoke(arguments or {})
    except Exception as exc:  # 参数校验失败、数据源异常等
        return _error_result(name, _error_message(exc))

    content = raw if isinstance(raw, str) else json.dumps(raw, ensure_ascii=False, default=str)
    try:
        parsed: Any = json.loads(content)
    except (ValueError, TypeError):
        parsed = content

    is_error = isinstance(parsed, dict) and "error" in parsed
    return {"name": name, "is_error": is_error, "content": content, "result": parsed}


async def _list_tools(context, params) -> ListToolsResult:
    return ListToolsResult(
        tools=[
            Tool(
                name=spec["name"],
                description=spec["description"],
                inputSchema=spec["input_schema"],
            )
            for spec in tool_specs()
        ]
    )


async def _call_tool(context, params) -> CallToolResult:
    outcome = invoke_tool(params.name, params.arguments or {})
    return CallToolResult(
        content=[TextContent(type="text", text=outcome["content"])],
        is_error=outcome["is_error"],
    )


def create_mcp_http_app():
    """标准 MCP Streamable HTTP 应用，挂载到 `/mcp`。

    stateless + JSON 响应：无需会话，方便其他服务器直接调用。
    """
    server = Server(
        "runningtrace",
        version=__version__,
        title="RunningTrace",
        description="校园操场跑步人数查询与预测工具",
        instructions=(
            "提供两个只读工具：查询历史跑步人数、线性回归预测某一时刻的跑步人数。"
            "参数日期格式 YYYY-MM-DD，时间点格式 YYYY-MM-DDTHH:MM。"
        ),
        on_list_tools=_list_tools,
        on_call_tool=_call_tool,
    )
    return server.streamable_http_app(
        streamable_http_path="/",
        stateless_http=True,
        json_response=True,
        host=settings.host,
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )
