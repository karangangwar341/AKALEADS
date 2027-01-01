from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from database.models import DomainEventOutbox, SystemEvent

logger = logging.getLogger("aka.outbox")


def emit_event(db: Session, event_type: str, aggregate_id: str, payload: dict[str, Any] | None = None) -> DomainEventOutbox:
    """Record a domain event inside the caller's database transaction (transactional outbox pattern)."""
    evt = DomainEventOutbox(
        event_type=event_type,
        aggregate_id=str(aggregate_id),
        version=1,
        payload=payload or {},
        published=False,
    )
    db.add(evt)
    return evt


def publish_unpublished_events(db: Session, limit: int = 50) -> int:
    """Marks queued outbox events published after recording delivery."""
    rows = db.scalars(
        select(DomainEventOutbox)
        .where(DomainEventOutbox.published.is_(False))
        .order_by(DomainEventOutbox.occurred_at.asc())
        .limit(limit)
    ).all()
    if not rows:
        return 0
    for row in rows:
        logger.info("outbox.published type=%s aggregate=%s", row.event_type, row.aggregate_id)
        row.published = True
    db.add(
        SystemEvent(
            level="info",
            component="outbox",
            message=f"Published {len(rows)} pending domain event(s).",
        )
    )
    db.commit()
    return len(rows)
