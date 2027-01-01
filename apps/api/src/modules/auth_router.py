from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import InvalidTokenError
from pydantic import BaseModel, EmailStr
from sqlalchemy import select
from sqlalchemy.orm import Session

from core.exceptions import UnauthorizedError
from core.responses import success_response
from database.models import AuditLog, User, UserSession
from database.session import get_db
from dependencies import get_current_user, require_roles
from security.auth import create_access_token, decode_access_token, verify_password

router = APIRouter(tags=["auth"])
_opt_bearer = HTTPBearer(auto_error=False)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


@router.post("/auth/login")
def login(payload: LoginRequest, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == payload.email.lower().strip()))
    if not user or not user.is_active or not verify_password(payload.password, user.hashed_password):
        raise UnauthorizedError("Invalid email or password")
    token, jti, expires_at = create_access_token(subject=str(user.id), role=user.role, email=user.email)
    db.add(UserSession(user_id=user.id, jti=jti, expires_at=expires_at))
    db.add(AuditLog(actor_email=user.email, action="auth.login", resource_type="session", resource_id=jti))
    db.commit()
    return success_response({
        "access_token": token,
        "token_type": "bearer",
        "user": {
            "id": str(user.id),
            "email": user.email,
            "full_name": user.full_name,
            "role": user.role,
        },
    })


@router.post("/auth/logout")
def logout(
    credentials: HTTPAuthorizationCredentials | None = Depends(_opt_bearer),
    db: Session = Depends(get_db),
):
    revoked = False
    if credentials and credentials.credentials:
        try:
            payload = decode_access_token(credentials.credentials)
            jti = payload.get("jti")
            if jti:
                session_row = db.scalar(select(UserSession).where(UserSession.jti == jti))
                if session_row and not session_row.revoked:
                    session_row.revoked = True
                    session_row.revoked_at = datetime.now(timezone.utc)
                    db.commit()
                    revoked = True
        except InvalidTokenError:
            pass
    return success_response({"logged_out": True, "session_revoked": revoked})


@router.get("/users/me")
def get_me(user: User = Depends(get_current_user)):
    return success_response({
        "id": str(user.id),
        "email": user.email,
        "full_name": user.full_name,
        "role": user.role,
        "is_active": user.is_active,
    })


@router.get("/users/options")
def list_user_options(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    users = db.scalars(select(User).where(User.is_active.is_(True)).order_by(User.full_name.asc())).all()
    return success_response([
        {"id": str(u.id), "full_name": u.full_name, "email": u.email}
        for u in users
    ])


@router.get("/users")
def list_users(db: Session = Depends(get_db), _: User = Depends(require_roles("admin", "owner"))):
    users = db.scalars(select(User).order_by(User.created_at.desc())).all()
    return success_response([
        {"id": str(u.id), "email": u.email, "full_name": u.full_name, "role": u.role, "is_active": u.is_active}
        for u in users
    ])
