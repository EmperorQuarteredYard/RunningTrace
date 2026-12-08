"""只读访问 datas/观测数据集.xlsx。

约定（见工作簿「说明」与「数据字典」）：
* 每行 = 一个场次的一个时刻（每 5 分钟一条）；
* 人数为整数，0 表示确实没人，空单元格表示缺测，二者不能混；
* 「合计」只在 A、B 两区都有效时才有值。

服务端不写回文件；数据可能在服务停止期间被人工修改，因此按文件
(mtime, size) 缓存，文件一变就整体重读。
"""

from __future__ import annotations

import datetime as dt
import threading
from dataclasses import dataclass
from pathlib import Path

from openpyxl import load_workbook

from .config import settings

SHEET_NAME = "观测数据"
HEADER_ROW = 3
FIRST_DATA_ROW = 4

REQUIRED_HEADERS = ("记录ID", "日期", "时刻", "A区人数", "B区人数", "合计")

_cache_lock = threading.Lock()
_cache_key: tuple[int, int] | None = None
_cache_value: tuple[Observation, ...] = ()


@dataclass(frozen=True, slots=True)
class Observation:
    record_id: str
    date: dt.date
    weekday: str
    session_id: str
    time: dt.time
    a: int | None
    b: int | None
    total: int | None
    status: str
    weather: str | None

    @property
    def valid(self) -> bool:
        """合计有效（缺测行除外；0 是有效观测）。"""
        return self.total is not None

    @property
    def clock(self) -> str:
        return self.time.strftime("%H:%M")


class DataSourceError(RuntimeError):
    """数据文件缺失或结构不符合约定。"""


def _to_int(value: object) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(round(value))
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            return int(round(float(text)))
        except ValueError:
            return None
    return None


def _to_date(value: object) -> dt.date:
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    if isinstance(value, str):
        return dt.date.fromisoformat(value.strip())
    raise DataSourceError(f"无法识别的日期单元格：{value!r}")


def _to_time(value: object) -> dt.time:
    if isinstance(value, dt.datetime):
        return value.time().replace(second=0, microsecond=0)
    if isinstance(value, dt.time):
        return value.replace(second=0, microsecond=0)
    if isinstance(value, str):
        text = value.strip()
        for fmt in ("%H:%M", "%H:%M:%S"):
            try:
                return dt.datetime.strptime(text, fmt).time()
            except ValueError:
                pass
        raise DataSourceError(f"无法识别的时间单元格：{value!r}")
    if isinstance(value, (int, float)):
        # Excel 以一天的比例存储时间
        minutes = int(round((float(value) % 1) * 24 * 60))
        return dt.time(hour=(minutes // 60) % 24, minute=minutes % 60)
    raise DataSourceError(f"无法识别的时间单元格：{value!r}")


def _text(value: object) -> str:
    return "" if value is None else str(value).strip()


def _read_workbook(path: Path) -> tuple[Observation, ...]:
    if not path.exists():
        raise DataSourceError(f"找不到数据文件：{path}")

    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        if SHEET_NAME not in workbook.sheetnames:
            raise DataSourceError(
                f"工作簿缺少「{SHEET_NAME}」工作表，现有：{workbook.sheetnames}"
            )
        sheet = workbook[SHEET_NAME]

        header_values = next(sheet.iter_rows(min_row=HEADER_ROW, max_row=HEADER_ROW, values_only=True))
        header = {str(name).strip(): idx for idx, name in enumerate(header_values) if name is not None}
        missing = [name for name in REQUIRED_HEADERS if name not in header]
        if missing:
            raise DataSourceError(f"「{SHEET_NAME}」缺少必要列：{'、'.join(missing)}")

        def cell(row: tuple[object, ...], name: str) -> object:
            idx = header[name]
            return row[idx] if idx < len(row) else None

        observations: list[Observation] = []
        for row in sheet.iter_rows(min_row=FIRST_DATA_ROW, values_only=True):
            if not row or row[0] is None or _text(row[0]) == "":
                continue
            try:
                record_date = _to_date(cell(row, "日期"))
                record_time = _to_time(cell(row, "时刻"))
            except DataSourceError:
                # 人工编辑产生的空行/说明行直接跳过，不让整份数据失效
                continue

            a = _to_int(cell(row, "A区人数"))
            b = _to_int(cell(row, "B区人数"))
            total = _to_int(cell(row, "合计"))
            if total is None and a is not None and b is not None:
                total = a + b

            weather = _text(cell(row, "天气")) or None
            weekday = _text(cell(row, "星期"))
            if not weekday:
                weekday = "周" + "一二三四五六日"[record_date.weekday()]

            observations.append(
                Observation(
                    record_id=_text(row[0]),
                    date=record_date,
                    weekday=weekday,
                    session_id=_text(cell(row, "场次ID")),
                    time=record_time,
                    a=a,
                    b=b,
                    total=total,
                    status=_text(cell(row, "有效状态")) or "有效",
                    weather=weather,
                )
            )
    finally:
        workbook.close()

    if not observations:
        raise DataSourceError(f"「{SHEET_NAME}」中没有可用的观测记录")
    observations.sort(key=lambda item: (item.date, item.time, item.record_id))
    return tuple(observations)


def load_observations() -> tuple[Observation, ...]:
    """返回按 (日期, 时刻) 排序的全部观测；文件更新后自动重读。"""
    global _cache_key, _cache_value
    path = settings.data_file
    try:
        stat = path.stat()
    except FileNotFoundError as exc:
        raise DataSourceError(f"找不到数据文件：{path}") from exc

    key = (stat.st_mtime_ns, stat.st_size)
    with _cache_lock:
        if _cache_key != key:
            _cache_value = _read_workbook(path)
            _cache_key = key
        return _cache_value


def dataset_meta() -> dict:
    """数据源概况，供 /api/meta 与提示词使用。"""
    observations = load_observations()
    dates = sorted({item.date for item in observations})
    valid = [item for item in observations if item.valid]
    stat = settings.data_file.stat()
    return {
        "data_file": settings.data_file.name,
        "updated_at": dt.datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds"),
        "rows": len(observations),
        "valid_rows": len(valid),
        "missing_rows": len(observations) - len(valid),
        "dates": len(dates),
        "first_date": dates[0].isoformat(),
        "last_date": dates[-1].isoformat(),
        "sessions": len({item.session_id for item in observations}),
        "time_windows": _time_windows(observations),
    }


def _time_windows(observations: tuple[Observation, ...]) -> list[dict]:
    by_session: dict[str, list[Observation]] = {}
    for item in observations:
        by_session.setdefault(item.session_id, []).append(item)
    windows = []
    for session_id, items in sorted(by_session.items(), key=lambda kv: (min(o.date for o in kv[1]), kv[0])):
        windows.append(
            {
                "session_id": session_id,
                "date": min(o.date for o in items).isoformat(),
                "start": min(o.clock for o in items),
                "end": max(o.clock for o in items),
                "samples": len(items),
            }
        )
    return windows
