"""Safe, machine-readable operational events.

Do not include request bodies, query strings, cookies, credentials, chat text,
or share tokens in these records. The functions here are deliberately small so
they can later be redirected to OpenTelemetry or a hosted log collector.
"""

from __future__ import annotations

import json
import logging

logger = logging.getLogger("city_travel_assistant.http")


def safe_request_path(path: str) -> str:
    """Remove bearer tokens and record identifiers before emitting a log."""
    parts = path.split("/")
    if len(parts) >= 3 and parts[1] == "share" and parts[2]:
        return "/share/:token"
    if len(parts) >= 4 and parts[1:3] == ["api", "shares"] and parts[3]:
        return "/api/shares/:token" + ("/export" if len(parts) > 4 and parts[4] == "export" else "")
    if len(parts) >= 6 and parts[1:3] == ["api", "trips"] and parts[4] == "shares" and parts[5]:
        return "/api/trips/:trip_id/shares/:token"
    if len(parts) >= 4 and parts[1:3] == ["api", "trips"] and parts[3]:
        return "/api/trips/:trip_id" + ("/export" if len(parts) > 4 and parts[4] == "export" else "")
    return path


def log_http_request(*, request_id: str, method: str, path: str, status_code: int, duration_ms: float) -> None:
    logger.info(json.dumps({
        "event": "http_request",
        "request_id": request_id,
        "method": method,
        "path": safe_request_path(path),
        "status_code": status_code,
        "duration_ms": round(duration_ms, 2),
    }, ensure_ascii=False, separators=(",", ":")))
