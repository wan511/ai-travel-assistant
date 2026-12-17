"""Minimal stdio MCP server exposing the AMap tool service.

Run with: python -m backend.mcp_server
"""

from __future__ import annotations

import asyncio
import json
import sys
from typing import Any

from backend.app.amap import AmapService, AmapServiceError
from backend.app.amap_tools import AmapToolService
from backend.app.config import get_settings

PROTOCOL_VERSION = "2025-03-26"


def _response(request_id: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def _error(request_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


async def handle_mcp_request(request: dict[str, Any], tools: AmapToolService) -> dict[str, Any] | None:
    request_id = request.get("id")
    method = request.get("method")
    if not isinstance(method, str):
        return _error(request_id, -32600, "无效的 MCP 请求。")
    if method == "notifications/initialized":
        return None
    if method == "initialize":
        return _response(request_id, {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "amap-tools", "version": "0.1.0"},
        })
    if method == "tools/list":
        return _response(request_id, {"tools": tools.definitions()})
    if method == "tools/call":
        params = request.get("params")
        if not isinstance(params, dict) or not isinstance(params.get("name"), str):
            return _error(request_id, -32602, "地图工具调用参数无效。")
        arguments = params.get("arguments")
        if not isinstance(arguments, dict):
            arguments = {}
        try:
            data = await tools.call(params["name"], arguments)
            return _response(request_id, {
                "content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False)}],
                "structuredContent": data,
            })
        except AmapServiceError as exc:
            safe_error = {"code": exc.code, "message": exc.message}
            return _response(request_id, {
                "content": [{"type": "text", "text": json.dumps(safe_error, ensure_ascii=False)}],
                "isError": True,
            })
    return _error(request_id, -32601, "不支持的 MCP 方法。")


async def serve_stdio() -> None:
    tools = AmapToolService(AmapService(get_settings()))
    for raw in sys.stdin:
        try:
            request = json.loads(raw)
            if not isinstance(request, dict):
                response = _error(None, -32600, "无效的 MCP 请求。")
            else:
                response = await handle_mcp_request(request, tools)
        except json.JSONDecodeError:
            response = _error(None, -32700, "无法解析 MCP 请求。")
        except Exception:
            response = _error(None, -32603, "地图工具服务发生内部错误。")
        if response is not None:
            print(json.dumps(response, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    asyncio.run(serve_stdio())
