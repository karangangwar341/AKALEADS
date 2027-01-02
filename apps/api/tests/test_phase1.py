from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

# Point API tests to a dedicated temporary SQLite DB before importing app modules
_tmp_api = tempfile.NamedTemporaryFile(suffix="_phase1_api.db", delete=False)
_tmp_api.close()
os.environ.setdefault("DATABASE_URL", f"sqlite:///{_tmp_api.name}")
os.environ.setdefault("AUTO_SEED", "true")

from ai.graphs.prospect_pipeline import run_prospect_pipeline  # noqa: E402
from config import get_settings  # noqa: E402
from core.enums import ApprovalStatus, LeadStatus  # noqa: E402
from database import models  # noqa: E402, F401
from database.models import (  # noqa: E402
    Activity,
    AgentRun,
    AgentStep,
    Approval,
    ApprovalEvent,
    AuditFinding,
    Campaign,
    DomainEventOutbox,
    Lead,
    ResearchFinding,
    ResearchRun,
    SuppressionEntry,
    SystemEvent,
    WebsiteAudit,
)
from database.session import Base  # noqa: E402
from events.outbox import emit_event, publish_unpublished_events  # noqa: E402
from integrations.crawling.auditor import AuditFindingData, WebsiteAuditResult  # noqa: E402
from main import app  # noqa: E402
from security.auth import compute_content_hash  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture()
def isolated_db(tmp_path: Path):
    db_file = tmp_path / "phase1_unit.db"
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False}, future=True)
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)
    session = TestingSession()
    try:
        yield session, TestingSession
    finally:
        session.close()
        engine.dispose()


def _make_lead(db: Session, **overrides) -> Lead:
    defaults = {
        "business_name": f"Clinic {uuid4().hex[:6]}",
        "normalized_name": f"clinic {uuid4().hex[:6]}",
        "business_type": "clinic",
        "specialty": "dermatology",
        "city": "Lucknow",
        "state": "Uttar Pradesh",
        "email": f"desk-{uuid4().hex[:6]}@clinic.example",
        "phone": "9839012345",
        "website_url": "",
        "status": LeadStatus.DISCOVERED.value,
        "source": "manual",
        "verified": True,
    }
    defaults.update(overrides)
    lead = Lead(**defaults)
    db.add(lead)
    db.commit()
    db.refresh(lead)
    return lead


def _auth_headers(client: TestClient) -> dict[str, str]:
    settings = get_settings()
    resp = client.post(
        "/api/v1/auth/login",
        json={"email": settings.seed_admin_email, "password": settings.seed_admin_password},
    )
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['data']['access_token']}"}


# ── 1. Alembic Migration Round-Trip ──────────────────────────────────────────

def test_alembic_upgrade_downgrade_roundtrip(tmp_path: Path):
    db_file = tmp_path / "alembic_roundtrip.db"
    env = os.environ.copy()
    env["DATABASE_URL"] = f"sqlite:///{db_file.as_posix()}"
    alembic_exe = str(Path(sys.executable).parent / ("alembic.exe" if os.name == "nt" else "alembic"))

    expected_tables = set(Base.metadata.tables.keys())

    # Upgrade head
    up1 = subprocess.run([alembic_exe, "upgrade", "head"], cwd=REPO_ROOT, env=env, capture_output=True, text=True)
    assert up1.returncode == 0, f"alembic upgrade failed:\n{up1.stderr}"

    con = sqlite3.connect(db_file)
    tables_after_up = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    con.close()
    assert expected_tables.issubset(tables_after_up), f"Missing tables: {expected_tables - tables_after_up}"
    assert "alembic_version" in tables_after_up

    # Check current revision
    cur = subprocess.run([alembic_exe, "current"], cwd=REPO_ROOT, env=env, capture_output=True, text=True)
    assert cur.returncode == 0, cur.stderr
    assert "0003_unified_crm_analytics (head)" in cur.stdout

    # Downgrade base
    down = subprocess.run([alembic_exe, "downgrade", "base"], cwd=REPO_ROOT, env=env, capture_output=True, text=True)
    assert down.returncode == 0, f"alembic downgrade failed:\n{down.stderr}"

    con = sqlite3.connect(db_file)
    tables_after_down = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    con.close()
    assert expected_tables.isdisjoint(tables_after_down), f"Tables left after downgrade: {expected_tables & tables_after_down}"

    # Re-upgrade head to confirm idempotent schema recreation
    up2 = subprocess.run([alembic_exe, "upgrade", "head"], cwd=REPO_ROOT, env=env, capture_output=True, text=True)
    assert up2.returncode == 0, f"alembic re-upgrade failed:\n{up2.stderr}"


# ── 2. Transactional Outbox Tests ────────────────────────────────────────────

def test_outbox_emit_is_atomic_with_rollback(isolated_db):
    db, _ = isolated_db
    agg_id = str(uuid4())
    emit_event(db, "lead.discovered", agg_id, {"city": "Lucknow"})
    db.flush()
    db.rollback()

    rows = db.scalars(select(DomainEventOutbox).where(DomainEventOutbox.aggregate_id == agg_id)).all()
    assert len(rows) == 0


def test_outbox_publish_respects_limit_and_order(isolated_db):
    db, _ = isolated_db
    base_time = datetime(2027, 1, 1, 10, 0, tzinfo=timezone.utc)
    ids = [str(uuid4()) for _ in range(3)]
    for i, agg_id in enumerate(ids):
        evt = emit_event(db, f"test.event.{i}", agg_id, {"seq": i})
        evt.occurred_at = base_time + timedelta(minutes=i)
    db.commit()

    first_batch = publish_unpublished_events(db, limit=2)
    assert first_batch == 2

    rows = {
        r.aggregate_id: r.published
        for r in db.scalars(select(DomainEventOutbox).where(DomainEventOutbox.aggregate_id.in_(ids))).all()
    }
    assert rows[ids[0]] is True
    assert rows[ids[1]] is True
    assert rows[ids[2]] is False

    second_batch = publish_unpublished_events(db, limit=2)
    assert second_batch == 1
    db.expire_all()
    last = db.scalar(select(DomainEventOutbox).where(DomainEventOutbox.aggregate_id == ids[2]))
    assert last is not None and last.published is True


def test_outbox_publish_idempotent_when_empty(isolated_db):
    db, _ = isolated_db
    emit_event(db, "lead.researched", str(uuid4()), {})
    db.commit()
    assert publish_unpublished_events(db) == 1
    events_count_before = len(db.scalars(select(SystemEvent)).all())

    assert publish_unpublished_events(db) == 0
    events_count_after = len(db.scalars(select(SystemEvent)).all())
    assert events_count_after == events_count_before


# ── 3. Celery Worker & Task Tests ────────────────────────────────────────────

def test_worker_modules_import_without_redis():
    import workers.celery_app as ca
    import workers.tasks as wt

    assert hasattr(wt, "run_prospect_pipeline_task")
    assert hasattr(wt, "publish_pending_outbox_events")
    # Either Celery is installed with beat schedule configured, or graceful None fallback
    if ca.celery_app is not None:
        assert "publish-domain-outbox-every-30s" in ca.celery_app.conf.beat_schedule


def test_publish_pending_outbox_events_task_runs_directly(isolated_db):
    db, TestingSession = isolated_db
    emit_event(db, "lead.discovered", str(uuid4()), {"via": "task"})
    db.commit()

    import workers.tasks as wt
    with patch("database.session.SessionLocal", TestingSession):
        result = wt.publish_pending_outbox_events()
    assert result["published"] == 1
    assert "checked_at" in result


def test_run_prospect_pipeline_task_runs_directly(isolated_db):
    db, TestingSession = isolated_db
    lead = _make_lead(db, website_url="")

    import workers.tasks as wt
    with patch("database.session.SessionLocal", TestingSession):
        result = wt.run_prospect_pipeline_task(str(lead.id))
    assert result["status"] == "waiting_approval"
    assert result["approval_id"] is not None


# ── 4. Multi-Node Prospect Intelligence Pipeline Tests ───────────────────────

async def test_pipeline_no_website_queues_approval_with_exact_hash(isolated_db):
    db, _ = isolated_db
    lead = _make_lead(db, business_name="Aesthetic Care Lucknow", website_url="")

    with patch("ai.graphs.prospect_pipeline.find_official_website", return_value=None):
        result = await run_prospect_pipeline(db, lead_id=lead.id, skip_live_crawl=False)
    assert result["status"] == "waiting_approval"
    assert result["approval_id"] is not None

    db.refresh(lead)
    assert lead.status == LeadStatus.READY_FOR_REVIEW.value
    assert lead.opportunity_score is not None and lead.opportunity_score > 0

    run = db.get(AgentRun, result["run_id"] if isinstance(result["run_id"], type(lead.id)) else __import__("uuid").UUID(result["run_id"]))
    assert run is not None and run.status == "waiting_approval"
    steps = {s.node_name: s.status for s in db.scalars(select(AgentStep).where(AgentStep.run_id == run.id)).all()}
    assert steps == {
        "validate_url_ssrf": "skipped",
        "reuse_existing_audit": "skipped",
        "calculate_opportunity_score": "completed",
        "summarize_research": "completed",
        "draft_evidence_outreach": "completed",
        "check_approval_eligibility": "completed",
        "create_approval_record": "completed",
    }

    appr = db.get(Approval, __import__("uuid").UUID(result["approval_id"]))
    assert appr is not None and appr.status == ApprovalStatus.PENDING.value
    expected_hash = compute_content_hash(appr.recipient_email, appr.subject, appr.body)
    assert appr.content_hash == expected_hash
    assert appr.compliance_checks["has_opt_out_notice"] is True
    assert len(db.scalars(select(ApprovalEvent).where(ApprovalEvent.approval_id == appr.id)).all()) == 1
    assert len(db.scalars(select(ResearchRun).where(ResearchRun.lead_id == lead.id)).all()) == 1
    assert len(db.scalars(select(ResearchFinding).where(ResearchFinding.lead_id == lead.id)).all()) == 1
    assert len(db.scalars(select(Activity).where(Activity.lead_id == lead.id)).all()) == 1

    outbox_types = {e.event_type for e in db.scalars(select(DomainEventOutbox)).all()}
    assert {"lead.researched", "approval.requested"}.issubset(outbox_types)


async def test_pipeline_with_safe_website_persists_audit_and_findings(isolated_db):
    db, _ = isolated_db
    lead = _make_lead(db, website_url="https://example.com")

    fake_audit = WebsiteAuditResult(
        target_url="https://example.com",
        final_url="https://example.com",
        status="completed",
        http_status=200,
        has_ssl=True,
        overall_score=54.0,
        category_scores={"technical": 90.0, "conversion": 35.0},
        page_metadata={"title": "Example Clinic"},
        pages_crawled=1,
        recommended_service="Healthcare Website Redesign & Appointment Flow",
        summary="Missing appointment CTA.",
        findings=[
            AuditFindingData(
                category="conversion",
                severity="high",
                title="Appointment journey is difficult to locate",
                description="No booking button found.",
                page_url="https://example.com",
                evidence={"observed": "No appointment link"},
                confidence=0.95,
            )
        ],
    )

    with (
        patch("ai.graphs.prospect_pipeline.validate_safe_url", return_value="https://example.com"),
        patch("ai.graphs.prospect_pipeline.run_website_audit", new=AsyncMock(return_value=fake_audit)),
    ):
        result = await run_prospect_pipeline(db, lead_id=lead.id)

    db.refresh(lead)
    assert lead.audit_score == 54.0
    audits = db.scalars(select(WebsiteAudit).where(WebsiteAudit.lead_id == lead.id)).all()
    assert len(audits) == 1
    findings = db.scalars(select(AuditFinding).where(AuditFinding.audit_id == audits[0].id)).all()
    assert len(findings) == 1
    appr = db.get(Approval, __import__("uuid").UUID(result["approval_id"]))
    assert any("Appointment journey" in item["finding"] for item in appr.evidence_summary)
    assert "unsubscribe" in appr.body.lower()
    assert len(appr.body.strip()) >= 40
    outbox_types = {e.event_type for e in db.scalars(select(DomainEventOutbox)).all()}
    assert "website.audit.completed" in outbox_types


async def test_pipeline_ssrf_url_fails_safely_without_fetching(isolated_db):
    db, _ = isolated_db
    lead = _make_lead(db, website_url="http://169.254.169.254/latest/meta-data/")

    with patch("ai.graphs.prospect_pipeline.run_website_audit", new=AsyncMock()) as mock_audit:
        result = await run_prospect_pipeline(db, lead_id=lead.id)
        mock_audit.assert_not_awaited()

    run = db.get(AgentRun, __import__("uuid").UUID(result["run_id"]))
    steps = {s.node_name: s for s in db.scalars(select(AgentStep).where(AgentStep.run_id == run.id)).all()}
    assert steps["validate_url_ssrf"].status == "failed"
    assert steps["reuse_existing_audit"].status == "skipped"


async def test_pipeline_suppressed_email_skips_approval(isolated_db):
    db, _ = isolated_db
    lead = _make_lead(db, email="blocked@clinic.example")
    db.add(SuppressionEntry(email="blocked@clinic.example", domain="clinic.example", reason="unsubscribe", source="test"))
    db.commit()

    result = await run_prospect_pipeline(db, lead_id=lead.id, skip_live_crawl=True)
    assert result["status"] == "completed"
    assert result["approval_id"] is None
    assert db.scalars(select(Approval).where(Approval.lead_id == lead.id)).all() == []


async def test_pipeline_missing_email_skips_approval(isolated_db):
    db, _ = isolated_db
    lead = _make_lead(db, email="", phone="")

    result = await run_prospect_pipeline(db, lead_id=lead.id, skip_live_crawl=True)
    assert result["status"] == "completed"
    assert result["approval_id"] is None
    assert db.scalars(select(Approval).where(Approval.lead_id == lead.id)).all() == []


async def test_pipeline_suppressed_lead_status_does_not_queue_approval(isolated_db):
    db, _ = isolated_db
    lead = _make_lead(db, status=LeadStatus.SUPPRESSED.value)

    result = await run_prospect_pipeline(db, lead_id=lead.id, skip_live_crawl=True)
    assert result["status"] == "completed"
    assert result["approval_id"] is None
    db.refresh(lead)
    assert lead.status == LeadStatus.SUPPRESSED.value


async def test_pipeline_campaign_context_propagates(isolated_db):
    db, _ = isolated_db
    camp = Campaign(
        name="Dehradun Dental Test",
        target_cities=["Dehradun"],
        specialties=["dental"],
        service_offering="Custom Dental Booking Portal",
        status="active",
    )
    db.add(camp)
    db.commit()
    db.refresh(camp)
    lead = _make_lead(db, specialty="dental", city="Dehradun")

    result = await run_prospect_pipeline(db, lead_id=lead.id, campaign_id=camp.id, skip_live_crawl=True)
    run = db.get(AgentRun, __import__("uuid").UUID(result["run_id"]))
    appr = db.get(Approval, __import__("uuid").UUID(result["approval_id"]))
    assert run.campaign_id == camp.id
    assert appr.campaign_id == camp.id
    assert "custom dental booking portal" in appr.body.lower()


async def test_pipeline_exception_marks_run_failed(isolated_db):
    db, _ = isolated_db
    lead = _make_lead(db)
    with patch("ai.graphs.prospect_pipeline.calculate_opportunity_score", side_effect=RuntimeError("boom")):
        with pytest.raises(RuntimeError, match="boom"):
            await run_prospect_pipeline(db, lead_id=lead.id, skip_live_crawl=True)

    run = db.scalar(select(AgentRun).where(AgentRun.lead_id == lead.id))
    assert run is not None
    assert run.status == "failed"
    assert "boom" in (run.error_message or "")


async def test_pipeline_missing_lead_raises(isolated_db):
    db, _ = isolated_db
    with pytest.raises(ValueError, match="Lead not found"):
        await run_prospect_pipeline(db, lead_id=uuid4(), skip_live_crawl=True)


# ── 5. End-to-End API Integration Tests ──────────────────────────────────────

def test_pipeline_api_auth_404_and_approval_send():
    with TestClient(app) as c:
        # Unauthenticated rejected
        assert c.post(f"/api/v1/leads/{uuid4()}/run-pipeline", json={}).status_code == 401
        headers = _auth_headers(c)
        # Missing lead returns 404
        assert c.post(f"/api/v1/leads/{uuid4()}/run-pipeline", json={}, headers=headers).status_code == 404

        # Create -> Run Pipeline -> Approve -> Send -> Duplicate Blocked
        lead = c.post(
            "/api/v1/leads",
            json={
                "business_name": "Gomti Phase1 E2E Clinic",
                "specialty": "dermatology",
                "city": "Lucknow",
                "email": f"e2e-{uuid4().hex[:6]}@gomti.example",
                "phone": "9839000999",
            },
            headers=headers,
        )
        assert lead.status_code == 201, lead.text
        lead_id = lead.json()["data"]["id"]

        run = c.post(f"/api/v1/leads/{lead_id}/run-pipeline", json={"skip_live_crawl": True}, headers=headers)
        assert run.status_code == 200, run.text
        appr_id = run.json()["data"]["approval_id"]
        assert appr_id

        appr = c.get(f"/api/v1/approvals/{appr_id}", headers=headers).json()["data"]
        approved = c.post(
            f"/api/v1/approvals/{appr_id}/approve",
            json={"expected_content_hash": appr["content_hash"]},
            headers=headers,
        )
        assert approved.status_code == 200, approved.text
        msg_id = approved.json()["data"]["message_id"]

        assert c.post(f"/api/v1/messages/{msg_id}/send", headers=headers).status_code == 200
        assert c.post(f"/api/v1/messages/{msg_id}/send", headers=headers).status_code == 409
