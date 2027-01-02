from __future__ import annotations

import os
import tempfile
from datetime import datetime, timedelta, timezone

_tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
_tmp.close()
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp.name}"
os.environ["AUTO_SEED"] = "true"

from fastapi.testclient import TestClient  # noqa: E402

from config import get_settings  # noqa: E402
from database.models import (  # noqa: E402
    AgentRun,
    AgentStep,
    Approval,
    AuditFinding,
    Conversation,
    Lead,
    WebsiteAudit,
)
from database.session import SessionLocal  # noqa: E402
from main import app  # noqa: E402


def _auth_headers(client: TestClient) -> dict[str, str]:
    settings = get_settings()
    resp = client.post(
        "/api/v1/auth/login",
        json={"email": settings.seed_admin_email, "password": settings.seed_admin_password},
    )
    assert resp.status_code == 200, resp.text
    token = resp.json()["data"]["access_token"]
    return {"Authorization": f"Bearer {token}"}


def _seed_time_spread_records() -> dict[str, list[str]]:
    now = datetime.now(timezone.utc)
    old = now - timedelta(days=45)
    db = SessionLocal()
    try:
        lead_ids: list[str] = []
        audit_ids: list[str] = []
        approval_ids: list[str] = []
        conv_ids: list[str] = []
        run_ids: list[str] = []

        for i in range(4):
            ts = now - timedelta(hours=i + 1) if i < 2 else old - timedelta(days=i)
            lead = Lead(
                business_name=f"Pagination Clinic {i}",
                normalized_name=f"pagination clinic {i}",
                city="Lucknow",
                specialty="dermatology",
                email=f"page{i}@example.test",
                status="discovered",
                opportunity_score=80 - i,
                created_at=ts,
            )
            db.add(lead)
            db.flush()
            lead_ids.append(str(lead.id))

            audit = WebsiteAudit(
                lead_id=lead.id,
                target_url=f"https://page{i}.example.test",
                status="completed",
                overall_score=70 + i,
                created_at=ts,
            )
            db.add(audit)
            db.flush()
            audit_ids.append(str(audit.id))
            db.add(
                AuditFinding(
                    audit_id=audit.id,
                    category="seo",
                    severity="medium",
                    title=f"Finding {i}",
                    description="Sample evidence",
                    page_url=f"https://page{i}.example.test",
                    evidence="missing meta",
                )
            )

            appr = Approval(
                lead_id=lead.id,
                recipient_email=(f"whatsapp:+91990000000{i}" if i == 0 else f"page{i}@example.test"),
                subject=f"Proposal {i}",
                body=f"Hello {i}",
                content_hash=f"{i:064d}",
                status="pending",
                created_at=ts,
            )
            db.add(appr)
            db.flush()
            approval_ids.append(str(appr.id))

            conv = Conversation(
                lead_id=lead.id,
                subject=f"Thread {i}",
                status="open" if i < 2 else "closed",
                last_message_at=None if i == 1 else ts,
                created_at=ts,
            )
            db.add(conv)
            db.flush()
            conv_ids.append(str(conv.id))

            run = AgentRun(
                workflow_name="prospect_pipeline",
                lead_id=lead.id,
                status="completed" if i < 2 else "failed",
                model_used="test-model",
                total_tokens=100 + i,
                created_at=ts,
            )
            db.add(run)
            db.flush()
            run_ids.append(str(run.id))
            db.add(
                AgentStep(
                    run_id=run.id,
                    node_name="audit_website",
                    status="completed",
                    execution_time_ms=120 + i,
                    started_at=ts,
                )
            )

        db.commit()
        return {
            "leads": lead_ids,
            "audits": audit_ids,
            "approvals": approval_ids,
            "conversations": conv_ids,
            "runs": run_ids,
        }
    finally:
        db.close()


def test_pagination_meta_and_non_overlapping_pages():
    with TestClient(app) as client:
        _seed_time_spread_records()
        headers = _auth_headers(client)

        endpoints = [
            "/api/v1/leads",
            "/api/v1/audits",
            "/api/v1/approvals",
            "/api/v1/conversations",
            "/api/v1/agents/runs",
        ]
        for ep in endpoints:
            p1 = client.get(f"{ep}?limit=2&offset=0", headers=headers)
            assert p1.status_code == 200, f"{ep}: {p1.text}"
            j1 = p1.json()
            assert isinstance(j1["data"], list), f"{ep} data must stay a list"
            assert len(j1["data"]) == 2
            meta1 = j1["meta"]
            assert meta1["limit"] == 2
            assert meta1["offset"] == 0
            assert meta1["total"] >= 4
            assert meta1["has_more"] is True

            p2 = client.get(f"{ep}?limit=2&offset=2", headers=headers)
            assert p2.status_code == 200, f"{ep}: {p2.text}"
            j2 = p2.json()
            assert isinstance(j2["data"], list)
            assert len(j2["data"]) == 2
            ids1 = {x["id"] for x in j1["data"]}
            ids2 = {x["id"] for x in j2["data"]}
            assert ids1.isdisjoint(ids2), f"{ep} pages overlapped!"

            if ep == "/api/v1/audits":
                for row in j1["data"]:
                    assert "business_name" in row
                    assert "finding_count" in row
            if ep == "/api/v1/agents/runs":
                for row in j1["data"]:
                    assert "steps" in row and isinstance(row["steps"], list)


def test_time_filters_and_channel_filter():
    with TestClient(app) as client:
        headers = _auth_headers(client)
        now = datetime.now(timezone.utc)
        cutoff = (now - timedelta(days=3)).isoformat()

        # days=1 should exclude the 45-day-old records while keeping recent ones
        for ep in (
            "/api/v1/leads?search=Pagination%20Clinic&days=1",
            "/api/v1/audits?days=1",
            "/api/v1/approvals?days=1",
            "/api/v1/conversations?days=1",
            "/api/v1/agents/runs?days=1",
        ):
            r = client.get(ep, headers=headers)
            assert r.status_code == 200, r.text
            j = r.json()
            assert j["meta"]["days"] == 1
            assert j["meta"]["total"] >= 2

        # Conversations with NULL last_message_at must still match days=1 via created_at coalesce
        conv_recent = client.get("/api/v1/conversations?days=1&limit=50", headers=headers).json()["data"]
        subjects = {c["subject"] for c in conv_recent}
        assert "Thread 0" in subjects
        assert "Thread 1" in subjects  # had last_message_at=None
        assert "Thread 2" not in subjects  # 45+ days old
        assert "Thread 3" not in subjects

        # Explicit since/until bounds
        r_since = client.get(f"/api/v1/leads?search=Pagination%20Clinic&since={cutoff}", headers=headers)
        assert r_since.status_code == 200
        assert r_since.json()["meta"]["total"] == 2

        # Approvals channel filter
        wa = client.get("/api/v1/approvals?channel=whatsapp&limit=50", headers=headers).json()
        assert all(a["recipient_email"].lower().startswith("whatsapp:") for a in wa["data"])
        assert len(wa["data"]) >= 1

        em = client.get("/api/v1/approvals?channel=email&limit=50", headers=headers).json()
        assert all(not a["recipient_email"].lower().startswith("whatsapp:") for a in em["data"])

        # Runs status filter
        failed_runs = client.get("/api/v1/agents/runs?status=failed&limit=50", headers=headers).json()
        assert failed_runs["meta"]["total"] >= 2
        assert all(x["status"] == "failed" for x in failed_runs["data"])
