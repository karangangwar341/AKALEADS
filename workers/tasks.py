from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from uuid import UUID

from workers.celery_app import celery_app


def _task(name: str):
    if celery_app is not None:
        return celery_app.task(name=name, bind=True, max_retries=3, default_retry_delay=15)
    def decorator(fn):
        return fn
    return decorator


@_task("workers.tasks.run_prospect_pipeline_task")
def run_prospect_pipeline_task(self_or_lead_id, lead_id: str | None = None, campaign_id: str | None = None):
    """Background task executing the stateful multi-node prospect intelligence pipeline."""
    target_id = lead_id if lead_id is not None else str(self_or_lead_id)
    from ai.graphs.prospect_pipeline import run_prospect_pipeline
    from database.session import SessionLocal

    with SessionLocal() as db:
        return asyncio.run(
            run_prospect_pipeline(
                db,
                lead_id=UUID(target_id),
                campaign_id=UUID(campaign_id) if campaign_id else None,
            )
        )


@_task("workers.tasks.publish_pending_outbox_events")
def publish_pending_outbox_events(self=None):
    """Publishes unpublished transactional outbox records safely."""
    from database.session import SessionLocal
    from events.outbox import publish_unpublished_events

    with SessionLocal() as db:
        count = publish_unpublished_events(db)
        return {"published": count, "checked_at": datetime.now(timezone.utc).isoformat()}


@_task("workers.tasks.queue_followups_task")
def queue_followups_task(self=None):
    """Queues eligible follow-ups into the Approval Center (never auto-sends)."""
    from database.session import SessionLocal
    from workers.followup_scheduler import queue_eligible_followups

    with SessionLocal() as db:
        return queue_eligible_followups(db, enforce_quiet_hours=True)
