from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from database.models import Campaign, Conversation, Message, SuppressionEntry

IST = timezone(timedelta(hours=5, minutes=30))


def is_recipient_suppressed(db: Session, email: str) -> SuppressionEntry | None:
    """Check suppression list by exact email OR exact domain match."""
    norm = (email or "").lower().strip()
    if not norm:
        return None
    domain = norm.split("@", 1)[1] if "@" in norm else ""
    conditions = [func.lower(SuppressionEntry.email) == norm]
    if domain:
        conditions.append(func.lower(SuppressionEntry.email) == f"*@{domain}")
        conditions.append((func.lower(SuppressionEntry.domain) == domain) & (SuppressionEntry.reason == "domain_block"))
    return db.scalar(select(SuppressionEntry).where(or_(*conditions)))


def is_within_quiet_hours(now_utc: datetime | None = None, start_hour_ist: int = 9, end_hour_ist: int = 20) -> bool:
    """Returns True when current IST hour is allowed for business outreach (start <= hour < end)."""
    current = (now_utc or datetime.now(timezone.utc)).astimezone(IST)
    return start_hour_ist <= current.hour < end_hour_ist


def count_campaign_sent_today(db: Session, campaign_id: UUID) -> int:
    start_of_day_ist = datetime.now(IST).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
    conv_ids = [
        cid for cid in db.scalars(select(Conversation.id).where(Conversation.campaign_id == campaign_id)).all()
    ]
    if not conv_ids:
        return 0
    return int(
        db.scalar(
            select(func.count(Message.id)).where(
                Message.conversation_id.in_(conv_ids),
                Message.direction == "outbound",
                Message.status.in_(["sent", "delivered"]),
                Message.sent_at >= start_of_day_ist,
            )
        )
        or 0
    )


def check_campaign_send_limit(db: Session, campaign_id: UUID | None) -> tuple[bool, str]:
    if not campaign_id:
        return True, ""
    camp = db.get(Campaign, campaign_id)
    if not camp:
        return True, ""
    if camp.status in {"paused", "terminated", "completed"}:
        return False, f"Campaign '{camp.name}' is currently '{camp.status}'"
    sent_today = count_campaign_sent_today(db, camp.id)
    if sent_today >= camp.daily_limit:
        return False, f"Campaign '{camp.name}' reached daily send limit ({sent_today}/{camp.daily_limit})"
    return True, ""
