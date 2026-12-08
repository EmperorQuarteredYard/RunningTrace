"""FastAPI 应用：LLM 查询接口 + 人数数据接口 + 构建好的前端。"""

from __future__ import annotations

import datetime as dt
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import __version__
from .agent import AgentConfigError, AgentError, ask, poll_headcount
from .analytics import AnalyticsError
from .config import settings
from .data_source import DataSourceError, dataset_meta
from .mcp_api import create_mcp_http_app, get_tool_spec, invoke_tool, tool_specs


class ChatTurn(BaseModel):
    role: str = Field(description="user 或 assistant")
    content: str = Field(max_length=4000)


class AskRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000, description="用户问题")
    history: list[ChatTurn] = Field(default_factory=list, description="之前的对话轮次")


class ToolCallRequest(BaseModel):
    arguments: dict[str, Any] = Field(default_factory=dict, description="工具参数")


def _default_training_range() -> tuple[str, str]:
    meta = dataset_meta()
    return meta["first_date"], meta["last_date"]


def create_app() -> FastAPI:
    mcp_app = create_mcp_http_app()

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        # Mount 的子应用不会自动执行 lifespan，这里手动启动 MCP 会话管理器
        async with mcp_app.router.lifespan_context(mcp_app):
            yield

    app = FastAPI(
        title="RunningTrace API",
        version=__version__,
        description="校园操场跑步人数查询 / 线性回归预测 / MCP 工具接口",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.cors_origins),
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def normalize_mcp_path(request, call_next):
        # Starlette 的 Mount 只匹配带尾斜杠的子路径；让 /mcp 与 /mcp/ 等价
        if request.scope.get("path") == "/mcp":
            request.scope["path"] = "/mcp/"
        return await call_next(request)

    @app.get("/api/health")
    def health() -> dict:
        data_ok = True
        data_error = None
        try:
            dataset_meta()
        except DataSourceError as exc:
            data_ok = False
            data_error = str(exc)
        return {
            "status": "ok" if data_ok else "degraded",
            "version": __version__,
            "data_source_ok": data_ok,
            "data_source_error": data_error,
            "llm_configured": bool(settings.deepseek_api_key),
            "model": settings.deepseek_model,
        }

    @app.get("/api/meta")
    def meta() -> dict:
        try:
            return dataset_meta()
        except DataSourceError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    # ---- MCP 工具接口（REST 镜像；标准 MCP 在 /mcp） ----

    @app.get("/api/mcp/tools")
    @app.get("/mcp/tools")
    def mcp_tools() -> dict:
        """可用工具列表。"""
        return {"tools": tool_specs()}

    @app.get("/api/mcp/tools/{name}")
    @app.get("/mcp/tools/{name}")
    def mcp_tool_detail(name: str) -> dict:
        """工具详情：说明与参数 JSON Schema。"""
        spec = get_tool_spec(name)
        if spec is None:
            raise HTTPException(status_code=404, detail=f"未知工具：{name}")
        return spec

    @app.post("/api/mcp/tools/{name}/call")
    @app.post("/mcp/tools/{name}/call")
    def mcp_tool_call(name: str, payload: ToolCallRequest) -> dict:
        """调用工具，返回统一结构 {name, is_error, content, result}。"""
        if get_tool_spec(name) is None:
            raise HTTPException(status_code=404, detail=f"未知工具：{name}")
        return invoke_tool(name, payload.arguments)

    @app.get("/api/headcount")
    def headcount(
        at: str | None = Query(None, description="目标时间点 YYYY-MM-DDTHH:MM，默认当前时间"),
        start: str | None = Query(None, description="训练开始日期，默认数据源最早日期"),
        end: str | None = Query(None, description="训练结束日期，默认数据源最晚日期"),
    ) -> dict:
        """前端轮询接口：由模型调用预测工具并返回格式化 JSON。

        外部永远拿不到工具函数本身，只能通过这个接口得到模型输出。
        """
        target = at or dt.datetime.now().replace(second=0, microsecond=0).isoformat(timespec="minutes")
        try:
            default_start, default_end = _default_training_range()
            result = poll_headcount(target, start or default_start, end or default_end)
        except AgentConfigError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except AgentError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        except AnalyticsError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except DataSourceError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        result["data_source"] = settings.data_file.name
        result["generated_at"] = dt.datetime.now().isoformat(timespec="seconds")
        return result

    @app.post("/api/ask")
    def ask_endpoint(payload: AskRequest) -> dict:
        try:
            return ask(payload.message, [turn.model_dump() for turn in payload.history])
        except AgentConfigError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except AgentError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    # 标准 MCP Streamable HTTP：POST/GET /mcp
    app.mount("/mcp", mcp_app)

    dist = settings.client_dist
    if (dist / "index.html").exists():
        app.mount("/", StaticFiles(directory=dist, html=True), name="web")
    else:
        @app.get("/", response_class=HTMLResponse)
        def not_built() -> str:
            return (
                "<!doctype html><html lang='zh-CN'><meta charset='utf-8'>"
                "<title>RunningTrace</title>"
                "<body style='font-family:system-ui;padding:3rem;line-height:1.7'>"
                "<h1>前端尚未构建</h1>"
                f"<p>没有找到 <code>{dist / 'index.html'}</code>。</p>"
                "<p>在 <code>client/</code> 目录执行 <code>npm install</code> 和 "
                "<code>npm run build</code> 后重启服务即可。</p>"
                "<p>接口文档：<a href='/docs'>/docs</a></p>"
                "</body></html>"
            )

    return app


app = create_app()
