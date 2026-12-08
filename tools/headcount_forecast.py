"""工具：跑步人数线性回归预测。"""

from __future__ import annotations

import json

from pydantic import BaseModel, Field

from server.analytics import AnalyticsError, forecast_headcount
from .registry import register_tool


class ForecastArgs(BaseModel):
    start_date: str = Field(description="训练数据开始日期（含），格式 YYYY-MM-DD")
    end_date: str = Field(description="训练数据结束日期（含），格式 YYYY-MM-DD")
    target_datetime: str = Field(
        description="要预测的时间点，格式 YYYY-MM-DDTHH:MM，例如 2026-12-08T20:00"
    )


@register_tool(
    name="predict_running_headcount",
    description=(
        "预测某个时间点操场上的人数，返回一个整数。"
        "做法：先用训练区间内每天的日均在场人数对日期做线性回归，得到目标日期当天的人数预测；"
        "再用该预测值除以历史一天平均人数，乘到目标时刻（HH:MM）的历史平均人数上。"
        "结果已按 max(0, …) 处理并四舍五入；目标时刻在观测窗口之外时返回 0。"
    ),
    args_schema=ForecastArgs,
)
def predict_running_headcount(start_date: str, end_date: str, target_datetime: str) -> str:
    try:
        result = forecast_headcount(start_date, end_date, target_datetime)
    except AnalyticsError as exc:
        return json.dumps({"error": str(exc)}, ensure_ascii=False)
    return str(result["predicted_count"])
