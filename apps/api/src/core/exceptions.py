from __future__ import annotations

from typing import Any


class AppError(Exception):
    def __init__(self, code: str, message: str, status_code: int = 400, details: list[Any] | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details or []


class NotFoundError(AppError):
    def __init__(self, resource: str, identifier: str = ""):
        msg = f"{resource} not found" + (f": {identifier}" if identifier else "")
        super().__init__("NOT_FOUND", msg, status_code=404)


class ConflictError(AppError):
    def __init__(self, message: str):
        super().__init__("CONFLICT", message, status_code=409)


class PolicyViolationError(AppError):
    def __init__(self, message: str, details: list[Any] | None = None):
        super().__init__("POLICY_VIOLATION", message, status_code=403, details=details)


class UnauthorizedError(AppError):
    def __init__(self, message: str = "Authentication required"):
        super().__init__("UNAUTHORIZED", message, status_code=401)
