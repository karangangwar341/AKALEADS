from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import InvalidTokenError
from pydantic import BaseModel, EmailStr
from sqlalchemy import select
from sqlalchemy.orm import Session

from config import get_settings
from core.exceptions import UnauthorizedError
from core.responses import success_response
from database.models import AuditLog, User, UserSession
from database.session import get_db
from dependencies import extract_auth_token, get_current_user, require_roles
from security.auth import create_access_token, decode_access_token, verify_password

router = APIRouter(tags=["auth"])
_opt_bearer = HTTPBearer(auto_error=False)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


@router.post("/auth/login")
def login(payload: LoginRequest, response: Response, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == payload.email.lower().strip()))
    if not user or not user.is_active or not verify_password(payload.password, user.hashed_password):
        raise UnauthorizedError("Invalid email or password")
    token, jti, expires_at = create_access_token(subject=str(user.id), role=user.role, email=user.email)
    db.add(UserSession(user_id=user.id, jti=jti, expires_at=expires_at))
    db.add(AuditLog(actor_email=user.email, action="auth.login", resource_type="session", resource_id=jti))
    db.commit()
    settings = get_settings()
    secure_cookie = settings.auth_cookie_secure if settings.auth_cookie_secure is not None else settings.is_production
    response.set_cookie(
        key=settings.auth_cookie_name,
        value=token,
        httponly=True,
        samesite="lax",
        secure=secure_cookie,
        max_age=settings.access_token_expire_minutes * 60,
        path="/",
    )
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
    request: Request,
    response: Response,
    credentials: HTTPAuthorizationCredentials | None = Depends(_opt_bearer),
    db: Session = Depends(get_db),
):
    revoked = False
    token = extract_auth_token(request, credentials)
    if token:
        try:
            payload = decode_access_token(token)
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
    settings = get_settings()
    response.delete_cookie(key=settings.auth_cookie_name, path="/")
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
