from __future__ import annotations

import base64
import hashlib
import hmac
import time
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


def verify_svix_signature(
    raw_body: bytes,
    svix_id: str,
    svix_timestamp: str,
    svix_signature: str,
    secret: str,
    tolerance_seconds: int = 300,
) -> bool:
    """Verify Resend / Svix webhook signatures (svix-id, svix-timestamp, svix-signature)."""
    if not (svix_id and svix_timestamp and svix_signature and secret):
        return False
    try:
        ts = int(svix_timestamp.strip())
    except ValueError:
        return False
    if abs(int(time.time()) - ts) > tolerance_seconds:
        return False

    secret_val = secret.strip()
    if secret_val.startswith("whsec_"):
        try:
            key = base64.b64decode(secret_val[len("whsec_"):])
        except Exception:
            return False
    else:
        key = secret_val.encode("utf-8")

    signed_content = f"{svix_id.strip()}.{svix_timestamp.strip()}.".encode("utf-8") + raw_body
    expected_b64 = base64.b64encode(hmac.new(key, signed_content, hashlib.sha256).digest()).decode("utf-8")

    for part in svix_signature.split(" "):
        part = part.strip()
        if not part:
            continue
        if "," not in part:
            continue
        version, sig = part.split(",", 1)
        if version == "v1" and hmac.compare_digest(expected_b64, sig.strip()):
            return True
    return False
