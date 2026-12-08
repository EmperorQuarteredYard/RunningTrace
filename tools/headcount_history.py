"""工具：跑步人数历史数据查询。"""

from __future__ import annotations

import json

from pydantic import BaseModel, Field

from server.analytics import AnalyticsError, history_summary
from .registry import register_tool


class HistoryArgs(BaseModel):
    start_date: str = Field(description="开始日期（含），格式 YYYY-MM-DD，例如 2026-11-01")
    end_date: str = Field(description="结束日期（含），格式 YYYY-MM-DD，例如 2026-11-30")


@register_tool(
    name="query_running_headcount_history",
    description=(
        "查询指定日期区间内操场跑步人数的历史观测数据，返回 JSON。"
        "overview 含区间内全部有效观测的 mean（平均数）与 median（中位数），以及样本数、观测日数、缺测数、极值；"
        "detail 按日期给出每天的均值、中位数、峰值时刻、时间窗口与天气；"
        "time_profile 给出每个时刻（每 5 分钟）的平均人数。"
        "缺测记录（合计为空）不参与统计，人数 0 是有效观测。"
    ),
    args_schema=HistoryArgs,
)
def query_running_headcount_history(start_date: str, end_date: str) -> str:
    try:
        result = history_summary(start_date, end_date)
    except AnalyticsError as exc:
        return json.dumps({"error": str(exc)}, ensure_ascii=False)
    return json.dumps(result, ensure_ascii=False)
