from __future__ import annotations

import base64
import hashlib
import hmac
from datetime import datetime, timedelta, timezone
from uuid import UUID

from config import get_settings


def _audit_share_key() -> bytes:
    settings = get_settings()
    return hmac.new(settings.secret_key.encode("utf-8"), b"audit-share-v1", hashlib.sha256).digest()


def sign_audit_share_token(audit_id: UUID, ttl_days: int = 30) -> tuple[str, datetime]:
    exp = datetime.now(timezone.utc) + timedelta(days=ttl_days)
    exp_ts = int(exp.timestamp())
    msg = f"{audit_id}.{exp_ts}".encode("utf-8")
    sig = hmac.new(_audit_share_key(), msg, hashlib.sha256).hexdigest()[:32]
    raw = f"{audit_id}.{exp_ts}.{sig}".encode("utf-8")
    token = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
    return token, exp


def verify_audit_share_token(token: str) -> UUID:
    from core.exceptions import UnauthorizedError

    try:
        padded = token + "=" * (-len(token) % 4)
        decoded = base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8")
        parts = decoded.split(".")
        if len(parts) != 3:
            raise ValueError("Invalid token shape")
        audit_id_str, exp_str, sig = parts
        exp_ts = int(exp_str)
        if datetime.now(timezone.utc).timestamp() > exp_ts:
            raise UnauthorizedError("Share link has expired")
        msg = f"{audit_id_str}.{exp_str}".encode("utf-8")
        expected = hmac.new(_audit_share_key(), msg, hashlib.sha256).hexdigest()[:32]
        if not hmac.compare_digest(expected, sig):
            raise UnauthorizedError("Invalid share link signature")
        return UUID(audit_id_str)
    except UnauthorizedError:
        raise
    except Exception as exc:
        raise UnauthorizedError("Invalid share link token") from exc


def build_audit_share_url(audit_id: UUID, ttl_days: int = 30) -> str:
    settings = get_settings()
    base = (getattr(settings, "public_app_url", "") or "").strip().rstrip("/")
    if not base:
        non_local = [o for o in settings.cors_origin_list if "localhost" not in o and "127.0.0.1" not in o]
        base = non_local[0].rstrip("/") if non_local else "https://admin.akainnovations.com"
    token, _ = sign_audit_share_token(audit_id, ttl_days=ttl_days)
    return f"{base}/r/{token}"
