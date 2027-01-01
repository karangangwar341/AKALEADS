from __future__ import annotations

import os

REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")

try:
    from celery import Celery

    celery_app = Celery(
        "aka_growth_engine",
        broker=REDIS_URL,
        backend=REDIS_URL,
        include=["workers.tasks"],
    )
    celery_app.conf.update(
        task_serializer="json",
        result_serializer="json",
        accept_content=["json"],
        timezone="Asia/Kolkata",
        enable_utc=True,
        task_acks_late=True,
        worker_prefetch_multiplier=1,
        beat_schedule={
            "publish-domain-outbox-every-30s": {
                "task": "workers.tasks.publish_pending_outbox_events",
                "schedule": 30.0,
            },
            "queue-eligible-followups-hourly": {
                "task": "workers.tasks.queue_followups_task",
                "schedule": 3600.0,
            },
            "process-active-campaigns-every-30m": {
                "task": "workers.tasks.process_active_campaigns_task",
                "schedule": 1800.0,
            },
            "autonomous-growth-cycle-every-2h": {
                "task": "workers.tasks.autonomous_growth_cycle_task",
                "schedule": 7200.0,
            },
        },
    )
except ImportError:
    celery_app = None
