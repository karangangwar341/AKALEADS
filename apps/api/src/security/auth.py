from __future__ import annotations

import hashlib
import hmac
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

import bcrypt
import jwt

from config import get_settings


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    try:
        return bcrypt.checkpw(plain_password.encode("utf-8"), hashed_password.encode("utf-8"))
    except ValueError:
        return False


def create_access_token(subject: str, role: str, email: str, jti: str | None = None) -> tuple[str, str, datetime]:
    settings = get_settings()
    now = datetime.now(timezone.utc)
    expire = now + timedelta(minutes=settings.access_token_expire_minutes)
    token_jti = jti or uuid4().hex
    payload: dict[str, Any] = {
        "sub": subject,
        "role": role,
        "email": email,
        "jti": token_jti,
        "exp": expire,
        "iat": now,
    }
    encoded = jwt.encode(payload, settings.secret_key, algorithm="HS256")
    return encoded, token_jti, expire


def decode_access_token(token: str) -> dict[str, Any]:
    settings = get_settings()
    return jwt.decode(token, settings.secret_key, algorithms=["HS256"])


def compute_content_hash(recipient_email: str, subject: str, body: str) -> str:
    canonical = f"{recipient_email.strip().lower()}\n---\n{subject.strip()}\n---\n{body.strip()}"
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def verify_webhook_signature(raw_body: bytes, signature: str, secret: str) -> bool:
    if not signature or not secret:
        return False
    expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature.strip())
