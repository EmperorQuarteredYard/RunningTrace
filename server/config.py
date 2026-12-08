"""从 .env 读取运行配置。所有路径都相对项目根目录解析。"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")


def _env_path(name: str, default: str) -> Path:
    raw = (os.getenv(name) or default).strip() or default
    path = Path(raw)
    return path if path.is_absolute() else PROJECT_ROOT / path


def _env_int(name: str, default: int) -> int:
    raw = (os.getenv(name) or "").strip()
    try:
        return int(raw) if raw else default
    except ValueError:
        return default


def _env_origins() -> tuple[str, ...]:
    raw = (os.getenv("CORS_ORIGINS") or "").strip()
    if not raw:
        return ("http://localhost:5173", "http://127.0.0.1:5173")
    return tuple(part.strip() for part in raw.split(",") if part.strip())


@dataclass(frozen=True)
class Settings:
    project_root: Path = PROJECT_ROOT
    # 唯一数据源，只读
    data_file: Path = field(default_factory=lambda: _env_path("DATA_FILE", "datas/观测数据集.xlsx"))
    # 构建后的前端目录
    client_dist: Path = field(default_factory=lambda: _env_path("CLIENT_DIST", "client/dist"))

    deepseek_api_key: str = field(default_factory=lambda: (os.getenv("DEEPSEEK_API_KEY") or "").strip())
    deepseek_base_url: str = field(
        default_factory=lambda: (os.getenv("DEEPSEEK_BASE_URL") or "https://api.deepseek.com").strip()
    )
    deepseek_model: str = field(
        default_factory=lambda: (os.getenv("DEEPSEEK_MODEL") or "deepseek-chat").strip()
    )
    deepseek_temperature: float = 0.1
    agent_max_rounds: int = field(default_factory=lambda: _env_int("AGENT_MAX_ROUNDS", 6))

    host: str = field(default_factory=lambda: (os.getenv("HOST") or "127.0.0.1").strip())
    port: int = field(default_factory=lambda: _env_int("PORT", 8000))
    cors_origins: tuple[str, ...] = field(default_factory=_env_origins)


settings = Settings()
