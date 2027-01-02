from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from database.models import AuditShareLink, Conversation, EmailEvent, Message, WebsiteAudit

_DEFAULT_STATUS: dict[str, Any] = {
    "report_opened": False,
    "report_view_count": 0,
    "report_viewed_at": None,
    "has_replied": False,
    "viewed_no_reply": False,
}


def load_report_read_status_map(db: Session, lead_ids: set[UUID]) -> dict[UUID, dict[str, Any]]:
    """
    Batch-compute shared audit report read-receipt status for a set of leads
    (2 SQL queries total; zero schema migration, works retroactively).
    """
    if not lead_ids:
        return {}

    result: dict[UUID, dict[str, Any]] = {lid: dict(_DEFAULT_STATUS) for lid in lead_ids}

    # 1) Total share-link views and latest view timestamp per lead
    view_rows = db.execute(
        select(
            WebsiteAudit.lead_id,
            func.coalesce(func.sum(AuditShareLink.view_count), 0),
            func.max(AuditShareLink.last_viewed_at),
        )
        .join(AuditShareLink, AuditShareLink.audit_id == WebsiteAudit.id)
        .where(
            WebsiteAudit.lead_id.in_(lead_ids),
            AuditShareLink.view_count > 0,
        )
        .group_by(WebsiteAudit.lead_id)
    ).all()
    for lead_id, total_views, last_viewed in view_rows:
        entry = result.get(lead_id)
        if entry is None:
            continue
        views = int(total_views or 0)
        entry["report_opened"] = views > 0
        entry["report_view_count"] = views
        entry["report_viewed_at"] = last_viewed.isoformat() if last_viewed else None

    # 2) Which leads have actually sent at least one inbound reply
    replied_ids = set(
        db.scalars(
            select(Conversation.lead_id)
            .join(Message, Message.conversation_id == Conversation.id)
            .where(
                Conversation.lead_id.in_(lead_ids),
                Message.direction == "inbound",
            )
            .distinct()
        ).all()
    )
    for lid, entry in result.items():
        has_replied = lid in replied_ids
        entry["has_replied"] = has_replied
        entry["viewed_no_reply"] = bool(entry["report_opened"] and not has_replied)

    return result


def load_message_report_opened_map(db: Session, message_ids: list[UUID]) -> dict[UUID, str]:
    """Return latest report_opened timestamp ISO string per outbound message ID."""
    if not message_ids:
        return {}
    rows = db.execute(
        select(EmailEvent.message_id, func.max(EmailEvent.created_at))
        .where(
            EmailEvent.message_id.in_(message_ids),
            EmailEvent.event_type == "report_opened",
        )
        .group_by(EmailEvent.message_id)
    ).all()
    return {mid: ts.isoformat() for mid, ts in rows if ts is not None}
