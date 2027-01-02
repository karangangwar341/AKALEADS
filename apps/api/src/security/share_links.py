from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from config import get_settings

# Lowercase alphanumeric alphabet: email-client safe, case-insensitive, zero punctuation glitches
_KEY_ALPHABET = "abcdefghijklmnopqrstuvwxyz0123456789"
_KEY_LENGTH = 14  # 36^14 ≈ 2^72.4 bits of CSPRNG entropy
_MAX_ACTIVE_LINKS_PER_AUDIT = 10
_SHORT_TOKEN_RE = re.compile(r"^[a-z0-9][a-z0-9-]{11,64}$")
_SHORT_KEY_RE = re.compile(r"^[a-z0-9]{12,24}$")


def slugify_business_name(business_name: str, max_len: int = 28) -> str:
    """Create a short, readable, URL-safe slug from a business name (display only; never used for auth)."""
    raw = re.sub(r"\s+", " ", (business_name or "").strip())
    if "," in raw:
        head, tail = raw.rsplit(",", 1)
        if tail.strip() and tail.strip().lower() in head.lower():
            raw = head.strip()
    slug = re.sub(r"[^a-z0-9]+", "-", raw.lower()).strip("-")
    if len(slug) > max_len:
        slug = slug[:max_len].rstrip("-")
    return slug or "report"


def _hash_key(secret_key: str) -> str:
    """SHA-256 digest of the CSPRNG key (never secret-key dependent so GH Actions / Render / local share one DB)."""
    return hashlib.sha256(secret_key.lower().encode("utf-8")).hexdigest()


def _public_base_url() -> str:
    settings = get_settings()
    base = (getattr(settings, "public_app_url", "") or "").strip().rstrip("/")
    if not base:
        non_local = [o for o in settings.cors_origin_list if "localhost" not in o and "127.0.0.1" not in o]
        base = non_local[0].rstrip("/") if non_local else "https://admin.akainnovations.com"
    return base


def create_short_audit_share_link(
    db: Session,
    *,
    audit_id: UUID,
    business_name: str = "report",
    ttl_days: int = 60,
    created_by: str = "system",
) -> tuple[str, datetime]:
    """
    Create a short, readable, cryptographically secure, DB-backed share link:
      <slug>-<14-char-csprng-key>
    Only the SHA-256 hash of the key is stored in the database.
    Caps active links per audit to avoid unbounded table growth.
    """
    from database.models import AuditShareLink

    capped_days = max(1, min(int(ttl_days), 90))
    now = datetime.now(timezone.utc)
    exp = now + timedelta(days=capped_days)
    slug = slugify_business_name(business_name)

    # Cap active links per audit (revoke oldest beyond limit)
    active_links = list(
        db.scalars(
            select(AuditShareLink)
            .where(
                AuditShareLink.audit_id == audit_id,
                AuditShareLink.revoked_at.is_(None),
                AuditShareLink.expires_at > now,
            )
            .order_by(AuditShareLink.created_at.desc())
        ).all()
    )
    for stale in active_links[_MAX_ACTIVE_LINKS_PER_AUDIT - 1 :]:
        stale.revoked_at = now

    secret_part = "".join(secrets.choice(_KEY_ALPHABET) for _ in range(_KEY_LENGTH))
    token_hash = _hash_key(secret_part)
    # Guarantee uniqueness even in astronomically unlikely collision
    while db.scalar(select(AuditShareLink.id).where(AuditShareLink.token_hash == token_hash)):
        secret_part = "".join(secrets.choice(_KEY_ALPHABET) for _ in range(_KEY_LENGTH))
        token_hash = _hash_key(secret_part)

    db.add(
        AuditShareLink(
            audit_id=audit_id,
            slug=slug,
            token_hash=token_hash,
            expires_at=exp,
            created_by=created_by[:255],
        )
    )
    db.flush()
    return f"{slug}-{secret_part}", exp


def revoke_audit_share_links(db: Session, *, audit_id: UUID) -> int:
    """Immediately revoke all active share links for an audit."""
    from database.models import AuditShareLink

    now = datetime.now(timezone.utc)
    active_links = list(
        db.scalars(
            select(AuditShareLink).where(
                AuditShareLink.audit_id == audit_id,
                AuditShareLink.revoked_at.is_(None),
            )
        ).all()
    )
    for link in active_links:
        link.revoked_at = now
    db.flush()
    return len(active_links)


def resolve_audit_share_token(db: Session, token: str, *, record_view: bool = False) -> UUID:
    """
    Resolve a short DB-backed share token (constant-time digest compare, uniform 404 on failure).
    Falls back strictly to legacy prod-HMAC tokens ONLY for long tokens already sent earlier.
    """
    from core.exceptions import NotFoundError
    from database.models import AuditShareLink

    cleaned = (token or "").strip()
    if not cleaned or len(cleaned) > 220:
        raise NotFoundError("AuditReport", "unavailable")

    lower = cleaned.lower()
    if _SHORT_TOKEN_RE.match(lower):
        key_part = lower.rsplit("-", 1)[-1] if "-" in lower else lower
        if not _SHORT_KEY_RE.match(key_part):
            raise NotFoundError("AuditReport", "unavailable")
        digest = _hash_key(key_part)
        row = db.scalar(select(AuditShareLink).where(AuditShareLink.token_hash == digest))
        now = datetime.now(timezone.utc)
        if not row or not hmac.compare_digest(row.token_hash, digest):
            raise NotFoundError("AuditReport", "unavailable")
        if row.revoked_at is not None:
            raise NotFoundError("AuditReport", "unavailable")
        exp = row.expires_at
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=timezone.utc)
        if exp <= now:
            raise NotFoundError("AuditReport", "unavailable")
        if record_view:
            row.view_count = int(row.view_count or 0) + 1
            row.last_viewed_at = now
        return row.audit_id

    # Strictly read-only fallback for legacy long HMAC links previously sent in prod emails
    try:
        return verify_audit_share_token(cleaned)
    except Exception:
        raise NotFoundError("AuditReport", "unavailable")


def build_audit_share_url(
    audit_id: UUID,
    *,
    db: Session | None = None,
    business_name: str = "report",
    ttl_days: int = 60,
    created_by: str = "system",
) -> str:
    """Build a short DB-backed public share URL (requires db session for opaque hashed token)."""
    base = _public_base_url()
    if db is not None:
        token, _ = create_short_audit_share_link(
            db,
            audit_id=audit_id,
            business_name=business_name,
            ttl_days=ttl_days,
            created_by=created_by,
        )
        return f"{base}/r/{token}"
    # Fallback only when called without DB context (legacy callers/tests)
    token, _ = sign_audit_share_token(audit_id, ttl_days=ttl_days)
    return f"{base}/r/{token}"


# ── Legacy HMAC helpers (kept strictly for verifying older sent links) ────────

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
