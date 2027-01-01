from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import InvalidTokenError
from sqlalchemy import select
from sqlalchemy.orm import Session

from config import get_settings
from core.exceptions import PolicyViolationError, UnauthorizedError
from database.models import User, UserSession
from database.session import get_db
from security.auth import decode_access_token

bearer_scheme = HTTPBearer(auto_error=False)


def extract_auth_token(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None,
) -> str | None:
    if credentials is not None and credentials.credentials:
        return credentials.credentials
    settings = get_settings()
    cookie_token = request.cookies.get(settings.auth_cookie_name)
    if cookie_token:
        return cookie_token.strip()
    return None


def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    token = extract_auth_token(request, credentials)
    if not token:
        raise UnauthorizedError("Missing authentication token")
    try:
        payload = decode_access_token(token)
        user_id = UUID(str(payload["sub"]))
        jti = str(payload.get("jti") or "").strip()
    except (InvalidTokenError, KeyError, ValueError) as exc:
        raise UnauthorizedError("Invalid or expired authentication token") from exc

    # Fail closed: require a present, active, non-revoked session record
    if not jti:
        raise UnauthorizedError("Authentication token is missing session identifier")
    session_row = db.scalar(select(UserSession).where(UserSession.jti == jti))
    if session_row is None or session_row.revoked or session_row.user_id != user_id:
        raise UnauthorizedError("Session is invalid or has been revoked; please sign in again")
    if session_row.expires_at is not None:
        exp = session_row.expires_at
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=timezone.utc)
        if exp <= datetime.now(timezone.utc):
            raise UnauthorizedError("Session has expired; please sign in again")

    user = db.get(User, user_id)
    if not user or not user.is_active:
        raise UnauthorizedError("User account is inactive or no longer exists")
    return user


def require_roles(*allowed_roles: str):
    def _checker(user: User = Depends(get_current_user)) -> User:
        if user.role not in allowed_roles and user.role != "owner":
            raise PolicyViolationError(
                f"Role '{user.role}' is not permitted to perform this action",
                details=[{"required_roles": list(allowed_roles)}],
            )
        return user

    return _checker
