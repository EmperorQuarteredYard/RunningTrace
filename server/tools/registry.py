"""工具注册表：各工具模块在导入时通过 @register_tool 登记。"""

from __future__ import annotations

from threading import Lock

from langchain_core.tools import BaseTool, StructuredTool

_tools: dict[str, BaseTool] = {}
_lock = Lock()


def register_tool(*, name: str | None = None, description: str | None = None, args_schema=None):
    """把函数登记为 LangChain StructuredTool。"""

    def decorator(func):
        tool = StructuredTool.from_function(
            func=func,
            name=name or func.__name__,
            description=description or (func.__doc__ or "").strip(),
            args_schema=args_schema,
        )
        with _lock:
            if tool.name in _tools:
                raise RuntimeError(f"工具名重复：{tool.name}")
            _tools[tool.name] = tool
        return tool

    return decorator


def get_tools() -> list[BaseTool]:
    with _lock:
        return list(_tools.values())


def get_tool_map() -> dict[str, BaseTool]:
    with _lock:
        return dict(_tools)
