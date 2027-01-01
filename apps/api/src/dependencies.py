from __future__ import annotations

from uuid import UUID

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import InvalidTokenError
from sqlalchemy import select
from sqlalchemy.orm import Session

from core.exceptions import PolicyViolationError, UnauthorizedError
from database.models import User, UserSession
from database.session import get_db
from security.auth import decode_access_token

bearer_scheme = HTTPBearer(auto_error=False)


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    if credentials is None or not credentials.credentials:
        raise UnauthorizedError("Missing bearer authentication token")
    try:
        payload = decode_access_token(credentials.credentials)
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
