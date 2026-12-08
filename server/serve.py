"""运行 Web 服务器：同时提供 API 与构建好的前端页面。

用法：
    python -m server              # 默认 127.0.0.1:8000
    python -m server --port 9000 --reload
"""

from __future__ import annotations

import argparse
from pathlib import Path

import uvicorn

from .config import settings


def main() -> None:
    parser = argparse.ArgumentParser(description="RunningTrace server")
    parser.add_argument("--host", default=settings.host)
    parser.add_argument("--port", type=int, default=settings.port)
    parser.add_argument("--reload", action="store_true", help="代码变更自动重启（开发用）")
    args = parser.parse_args()

    index = settings.client_dist / "index.html"
    if not index.exists():
        print(f"[RunningTrace] 警告：未找到 {index}，首页会提示先构建前端。")

    uvicorn.run(
        "server.app:app",
        host=args.host,
        port=args.port,
        reload=args.reload,
    )


if __name__ == "__main__":
    main()
