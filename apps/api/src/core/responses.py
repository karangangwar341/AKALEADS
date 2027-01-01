from __future__ import annotations

from typing import Any
from uuid import uuid4


def success_response(data: Any, meta: dict[str, Any] | None = None, request_id: str | None = None) -> dict[str, Any]:
    return {
        "success": True,
        "data": data,
        "meta": {
            "request_id": request_id or str(uuid4()),
            **(meta or {}),
        },
    }


def error_response(code: str, message: str, details: list[Any] | None = None, request_id: str | None = None) -> dict[str, Any]:
    return {
        "success": False,
        "error": {
            "code": code,
            "message": message,
            "details": details or [],
            "request_id": request_id or str(uuid4()),
        },
    }
