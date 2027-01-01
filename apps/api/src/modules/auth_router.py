from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import InvalidTokenError
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from config import get_settings
from core.exceptions import PolicyViolationError, UnauthorizedError
from core.responses import success_response
from database.models import AuditLog, User, UserSession
from database.session import get_db
from dependencies import extract_auth_token, get_current_user, require_roles
from security.auth import create_access_token, decode_access_token, hash_password, verify_password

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
    cookie_domain = settings.auth_cookie_domain.strip() or None
    response.set_cookie(
        key=settings.auth_cookie_name,
        value=token,
        httponly=True,
        samesite="lax",
        secure=secure_cookie,
        domain=cookie_domain,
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
    response.delete_cookie(
        key=settings.auth_cookie_name,
        domain=settings.auth_cookie_domain.strip() or None,
        path="/",
    )
    return success_response({"logged_out": True, "session_revoked": revoked})


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str = Field(min_length=12, max_length=128)


@router.post("/auth/change-password")
def change_password(
    payload: ChangePasswordRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Rotate the authenticated user's password and revoke all active sessions (issues a fresh session cookie)."""
    if not verify_password(payload.current_password, user.hashed_password):
        raise UnauthorizedError("Current password is incorrect")
    if payload.new_password == payload.current_password:
        raise PolicyViolationError("New password must differ from your current password")
    if payload.new_password == "AdminChangeMe123!":
        raise PolicyViolationError("Choose a unique password — default seed password is not allowed")

    user.hashed_password = hash_password(payload.new_password)
    now = datetime.now(timezone.utc)
    active_sessions = db.scalars(
        select(UserSession).where(UserSession.user_id == user.id, UserSession.revoked.is_(False))
    ).all()
    for s in active_sessions:
        s.revoked = True
        s.revoked_at = now

    new_token, new_jti, expires_at = create_access_token(subject=str(user.id), role=user.role, email=user.email)
    db.add(UserSession(user_id=user.id, jti=new_jti, expires_at=expires_at))
    db.add(AuditLog(actor_email=user.email, action="auth.password_changed", resource_type="user", resource_id=str(user.id), details={"revoked_sessions": len(active_sessions)}))
    db.commit()

    settings = get_settings()
    secure_cookie = settings.auth_cookie_secure if settings.auth_cookie_secure is not None else settings.is_production
    response.set_cookie(
        key=settings.auth_cookie_name,
        value=new_token,
        httponly=True,
        samesite="lax",
        secure=secure_cookie,
        domain=settings.auth_cookie_domain.strip() or None,
        max_age=settings.access_token_expire_minutes * 60,
        path="/",
    )
    return success_response({"password_updated": True, "revoked_sessions": len(active_sessions)})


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


class UserCreateRequest(BaseModel):
    email: str = Field(min_length=4, max_length=255)
    full_name: str = Field(min_length=2, max_length=255)
    role: str = "sales"
    password: str = Field(min_length=12, max_length=200)


class UserUpdateRequest(BaseModel):
    role: str | None = None
    is_active: bool | None = None


_ALLOWED_ROLES = {"owner", "admin", "sales", "reviewer", "analyst", "operator"}


@router.get("/users")
def list_users(db: Session = Depends(get_db), _: User = Depends(require_roles("admin", "owner"))):
    users = db.scalars(select(User).order_by(User.created_at.desc())).all()
    return success_response([
        {"id": str(u.id), "email": u.email, "full_name": u.full_name, "role": u.role, "is_active": u.is_active}
        for u in users
    ])


@router.post("/users", status_code=201)
def invite_user(
    payload: UserCreateRequest,
    db: Session = Depends(get_db),
    actor: User = Depends(require_roles("admin", "owner")),
):
    from core.exceptions import AppError, ConflictError
    from security.auth import hash_password

    email = payload.email.strip().lower()
    role = payload.role.strip().lower()
    if role not in _ALLOWED_ROLES:
        raise AppError("INVALID_ROLE", f"Role must be one of: {', '.join(sorted(_ALLOWED_ROLES))}", 400)
    if db.scalar(select(User).where(User.email == email)):
        raise ConflictError(f"User with email '{email}' already exists")
    u = User(
        email=email,
        full_name=payload.full_name.strip(),
        role=role,
        hashed_password=hash_password(payload.password),
        is_active=True,
    )
    db.add(u)
    db.add(AuditLog(actor_email=actor.email, action="user.invited", resource_type="user", details={"email": email, "role": role}))
    db.commit()
    db.refresh(u)
    return success_response({"id": str(u.id), "email": u.email, "full_name": u.full_name, "role": u.role, "is_active": u.is_active})


@router.patch("/users/{user_id}")
def update_user(
    user_id: str,
    payload: UserUpdateRequest,
    db: Session = Depends(get_db),
    actor: User = Depends(require_roles("admin", "owner")),
):
    from uuid import UUID
    from core.exceptions import AppError, NotFoundError

    u = db.get(User, UUID(user_id))
    if not u:
        raise NotFoundError("User", user_id)
    if payload.role is not None:
        role = payload.role.strip().lower()
        if role not in _ALLOWED_ROLES:
            raise AppError("INVALID_ROLE", f"Invalid role: {role}", 400)
        u.role = role
    if payload.is_active is not None:
        if u.id == actor.id and not payload.is_active:
            raise AppError("INVALID_ACTION", "You cannot deactivate your own account", 400)
        u.is_active = payload.is_active
    db.add(AuditLog(actor_email=actor.email, action="user.updated", resource_type="user", resource_id=str(u.id)))
    db.commit()
    db.refresh(u)
    return success_response({"id": str(u.id), "email": u.email, "full_name": u.full_name, "role": u.role, "is_active": u.is_active})
