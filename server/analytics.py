"""跑步人数的统计与预测。

预测口径（按需求固定）：
1. 用训练区间内每个观测日的「日均在场人数」对日期做一元线性回归，
   得到目标日期当天的人数预测值；
2. 历史每个时刻（HH:MM）的人数均值，乘以
   max(0, 当天预测人数) / 历史一天平均人数，
   得到目标时刻的预测人数。
"""

from __future__ import annotations

import datetime as dt
import math
import statistics
from collections import defaultdict
from typing import Iterable

from .data_source import Observation, load_observations


class AnalyticsError(ValueError):
    """参数或数据范围不可用。"""


def parse_date(value: str | dt.date, field_name: str = "日期") -> dt.date:
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    if not isinstance(value, str) or not value.strip():
        raise AnalyticsError(f"{field_name}不能为空，格式应为 YYYY-MM-DD")
    text = value.strip().replace("/", "-")
    try:
        return dt.date.fromisoformat(text)
    except ValueError as exc:
        raise AnalyticsError(f"{field_name}格式不正确：{value!r}，应为 YYYY-MM-DD") from exc


def parse_datetime(value: str | dt.datetime, field_name: str = "时间点") -> dt.datetime:
    if isinstance(value, dt.datetime):
        return value.replace(second=0, microsecond=0)
    if isinstance(value, dt.date):
        return dt.datetime.combine(value, dt.time(0, 0))
    if not isinstance(value, str) or not value.strip():
        raise AnalyticsError(f"{field_name}不能为空，格式应为 YYYY-MM-DDTHH:MM")
    text = value.strip().replace("/", "-").replace(" ", "T")
    for fmt in ("%Y-%m-%dT%H:%M", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
        try:
            parsed = dt.datetime.strptime(text, fmt)
            return parsed.replace(second=0, microsecond=0)
        except ValueError:
            continue
    raise AnalyticsError(f"{field_name}格式不正确：{value!r}，应为 YYYY-MM-DDTHH:MM")


def _round(value: float | None, digits: int = 1) -> float | None:
    return None if value is None else round(float(value), digits)


def _mean(values: Iterable[float]) -> float | None:
    values = list(values)
    return statistics.fmean(values) if values else None


def _median(values: Iterable[float]) -> float | None:
    values = list(values)
    return statistics.median(values) if values else None


def _in_range(
    observations: tuple[Observation, ...], start: dt.date, end: dt.date
) -> list[Observation]:
    if start > end:
        raise AnalyticsError(f"开始日期 {start.isoformat()} 晚于结束日期 {end.isoformat()}")
    return [item for item in observations if start <= item.date <= end]


def _date_span(observations: list[Observation]) -> tuple[dt.date, dt.date]:
    dates = [item.date for item in observations]
    return min(dates), max(dates)


def history_summary(start_date: str | dt.date, end_date: str | dt.date) -> dict:
    """查询某日期区间内的历史人数。

    overview 为区间内所有有效观测（合计非空）的均值/中位数；
    detail 为按日期聚合的明细（每天一条），另附按时刻的平均人数
    time_profile，便于回答「几点人最多」之类的追问。
    """
    start = parse_date(start_date, "开始日期")
    end = parse_date(end_date, "结束日期")
    observations = load_observations()
    subset = _in_range(observations, start, end)
    if not subset:
        first, last = _date_span(list(observations))
        raise AnalyticsError(
            f"{start.isoformat()} 至 {end.isoformat()} 没有观测数据；"
            f"数据覆盖 {first.isoformat()} 至 {last.isoformat()}"
        )

    valid = [item for item in subset if item.valid]
    if not valid:
        raise AnalyticsError(
            f"{start.isoformat()} 至 {end.isoformat()} 内的观测全部缺测，无法统计"
        )

    totals = [item.total for item in valid]
    by_date: dict[dt.date, list[Observation]] = defaultdict(list)
    for item in valid:
        by_date[item.date].append(item)

    detail = []
    for day in sorted(by_date):
        items = by_date[day]
        day_totals = [item.total for item in items]
        peak = max(items, key=lambda item: item.total)
        all_items = [item for item in subset if item.date == day]
        detail.append(
            {
                "date": day.isoformat(),
                "weekday": items[0].weekday,
                "session_ids": sorted({item.session_id for item in items}),
                "samples": len(items),
                "missing_samples": len(all_items) - len(items),
                "mean": _round(_mean(day_totals)),
                "median": _round(_median(day_totals)),
                "max": max(day_totals),
                "min": min(day_totals),
                "peak_time": peak.clock,
                "window": f"{min(i.clock for i in items)}-{max(i.clock for i in items)}",
                "weather": next((item.weather for item in items if item.weather), None),
            }
        )

    by_clock: dict[str, list[int]] = defaultdict(list)
    for item in valid:
        by_clock[item.clock].append(item.total)
    time_profile = [
        {"time": clock, "mean": _round(statistics.fmean(values)), "samples": len(values)}
        for clock, values in sorted(by_clock.items())
    ]

    covered = _date_span(valid)
    return {
        "query": {"start_date": start.isoformat(), "end_date": end.isoformat()},
        "overview": {
            "mean": _round(statistics.fmean(totals)),
            "median": _round(statistics.median(totals)),
            "total_samples": len(totals),
            "observed_dates": len(by_date),
            "missing_samples": len(subset) - len(valid),
            "min": min(totals),
            "max": max(totals),
            "covered_from": covered[0].isoformat(),
            "covered_to": covered[1].isoformat(),
        },
        "detail": detail,
        "time_profile": time_profile,
    }


def _linear_fit(points: list[tuple[float, float]]) -> tuple[float, float]:
    """最小二乘 y = intercept + slope * x。"""
    n = len(points)
    mean_x = statistics.fmean(x for x, _ in points)
    mean_y = statistics.fmean(y for _, y in points)
    denominator = sum((x - mean_x) ** 2 for x, _ in points)
    if n < 2 or denominator == 0:
        return mean_y, 0.0
    numerator = sum((x - mean_x) * (y - mean_y) for x, y in points)
    slope = numerator / denominator
    return mean_y - slope * mean_x, slope


def _minute_of_day(value: dt.time) -> int:
    return value.hour * 60 + value.minute


def _slot_mean(
    profile: list[tuple[int, float]], target_minute: int
) -> tuple[float, str, int | None]:
    """取目标时刻的历史均值；落在观测窗口外则视为 0。"""
    if not profile:
        raise AnalyticsError("训练区间内没有有效观测，无法计算时段均值")
    if target_minute < profile[0][0] or target_minute > profile[-1][0]:
        return 0.0, "outside_window", None

    for minute, value in profile:
        if minute == target_minute:
            return value, "exact", minute

    for (left_minute, left_value), (right_minute, right_value) in zip(profile, profile[1:]):
        if left_minute < target_minute < right_minute:
            ratio = (target_minute - left_minute) / (right_minute - left_minute)
            return left_value + (right_value - left_value) * ratio, "interpolated", right_minute
    return 0.0, "outside_window", None


def forecast_headcount(
    start_date: str | dt.date,
    end_date: str | dt.date,
    target: str | dt.datetime,
) -> dict:
    """按需求口径预测目标时刻的在场人数。"""
    start = parse_date(start_date, "训练开始日期")
    end = parse_date(end_date, "训练结束日期")
    target_dt = parse_datetime(target)
    observations = load_observations()
    subset = _in_range(observations, start, end)
    valid = [item for item in subset if item.valid]
    if not valid:
        raise AnalyticsError(
            f"{start.isoformat()} 至 {end.isoformat()} 内没有有效观测，无法拟合回归"
        )

    by_date: dict[dt.date, list[int]] = defaultdict(list)
    for item in valid:
        by_date[item.date].append(item.total)
    daily_means = {day: statistics.fmean(values) for day, values in by_date.items()}
    if len(daily_means) < 2:
        raise AnalyticsError(
            f"{start.isoformat()} 至 {end.isoformat()} 只有 {len(daily_means)} 个观测日，"
            "不足以做线性回归，请扩大时间范围"
        )

    origin = min(daily_means)
    points = [((day - origin).days, mean) for day, mean in sorted(daily_means.items())]
    intercept, slope = _linear_fit(points)
    predicted_daily_raw = intercept + slope * (target_dt.date() - origin).days
    predicted_daily = max(0.0, predicted_daily_raw)
    historical_daily_average = statistics.fmean(daily_means.values())

    scale = (
        max(0.0, predicted_daily_raw) / historical_daily_average
        if historical_daily_average > 0
        else 0.0
    )

    by_clock: dict[int, list[int]] = defaultdict(list)
    for item in valid:
        by_clock[_minute_of_day(item.time)].append(item.total)
    profile = sorted((minute, statistics.fmean(values)) for minute, values in by_clock.items())

    slot_average, slot_method, nearest_minute = _slot_mean(
        profile, _minute_of_day(target_dt.time())
    )
    predicted = max(0.0, slot_average * scale)

    # 取整：四舍五入到整数人
    predicted_count = int(math.floor(predicted + 0.5))

    return {
        "at": target_dt.isoformat(timespec="minutes"),
        "predicted_count": predicted_count,
        "method": "日均人数线性回归 × 历史时段均值",
        "predicted_daily_average": _round(predicted_daily, 2),
        "predicted_daily_average_raw": _round(predicted_daily_raw, 2),
        "historical_daily_average": _round(historical_daily_average, 2),
        "scale_factor": _round(scale, 4),
        "historical_slot_average": _round(slot_average, 2),
        "slot_time": (
            f"{nearest_minute // 60:02d}:{nearest_minute % 60:02d}"
            if nearest_minute is not None
            else None
        ),
        "slot_method": slot_method,
        "regression": {
            "intercept": _round(intercept, 4),
            "slope_per_day": _round(slope, 5),
            "origin_date": origin.isoformat(),
            "points": len(points),
        },
        "training": {
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            "observed_dates": len(daily_means),
            "samples": len(valid),
            "missing_samples": len(subset) - len(valid),
        },
    }
