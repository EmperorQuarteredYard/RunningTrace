"""工具包（项目根目录 tools/）。

新增工具只需在本目录放一个模块，用 @register_tool 注册即可；
load_tools() 通过 pkgutil 动态发现并导入，无需改动本文件。
"""

from __future__ import annotations

import importlib
import pkgutil
from threading import Lock

from langchain_core.tools import BaseTool

from .registry import get_tool_map, get_tools, register_tool

_loaded = False
_load_lock = Lock()


def load_tools() -> list[BaseTool]:
    """导入全部工具模块并返回已注册工具（进程内只扫描一次）。"""
    global _loaded
    with _load_lock:
        if not _loaded:
            for module in pkgutil.iter_modules(__path__):
                if module.name == "registry" or module.name.startswith("_"):
                    continue
                importlib.import_module(f"{__name__}.{module.name}")
            _loaded = True
    return get_tools()


__all__ = ["load_tools", "get_tools", "get_tool_map", "register_tool"]
