from __future__ import annotations

from uuid import uuid4

from fastapi.testclient import TestClient

from config import get_settings
from database.models import Approval, Lead, WebsiteAudit
from database.session import SessionLocal
from main import app
from security.auth import compute_content_hash


def _headers(client: TestClient) -> dict[str, str]:
    s = get_settings()
    r = client.post(
        "/api/v1/auth/login",
        json={"email": s.seed_admin_email, "password": s.seed_admin_password},
        headers={"X-Forwarded-For": f"10.77.{uuid4().int % 250}.{uuid4().int % 250}"},
    )
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['data']['access_token']}"}


def test_audit_share_link_view_tracking_and_bulk_approvals():
    with TestClient(app) as client:
        headers = _headers(client)

        lead_r = client.post(
            "/api/v1/leads",
            headers=headers,
            json={
                "business_name": f"Phase1 Test School {uuid4().hex[:5]}",
                "specialty": "school",
                "city": "Lucknow",
                "email": f"info-{uuid4().hex[:5]}@school.example.org",
                "phone": "+91-9839000123",
                "website_url": "https://school.example.org",
            },
        )
        assert lead_r.status_code == 201, lead_r.text
        lead_id = lead_r.json()["data"]["id"]

        with SessionLocal() as db:
            audit = WebsiteAudit(
                lead_id=__import__("uuid").UUID(lead_id),
                target_url="https://school.example.org",
                final_url="https://school.example.org",
                status="completed",
                http_status=200,
                has_ssl=True,
                overall_score=74.5,
                category_scores={"technical": 90.0, "performance": 60.0},
                page_metadata={"pagespeed": {"performance_score": 60.0, "lcp_ms": 4200.0}},
                pages_crawled=2,
                recommended_service="Performance & Mobile Speed Optimization",
                summary="Test summary.",
            )
            db.add(audit)
            db.flush()
            audit_id = str(audit.id)

            appr1 = Approval(
                lead_id=__import__("uuid").UUID(lead_id),
                recipient_email=f"a-{uuid4().hex[:4]}@school.example.org",
                subject="Note 1",
                body="Body 1 unsubscribe",
                content_hash=compute_content_hash("a@school.example.org", "Note 1", "Body 1 unsubscribe"),
                status="pending",
            )
            appr2 = Approval(
                lead_id=__import__("uuid").UUID(lead_id),
                recipient_email=f"b-{uuid4().hex[:4]}@school.example.org",
                subject="Note 2",
                body="Body 2 unsubscribe",
                content_hash=compute_content_hash("b@school.example.org", "Note 2", "Body 2 unsubscribe"),
                status="pending",
            )
            db.add_all([appr1, appr2])
            db.commit()
            a1_id, a2_id = str(appr1.id), str(appr2.id)

        # Share link creation + public unauthenticated read + view tracking
        sl = client.post(f"/api/v1/audits/{audit_id}/share-link", headers=headers)
        assert sl.status_code == 200, sl.text
        token = sl.json()["data"]["token"]

        pub = client.get(f"/api/v1/public/audits/{token}")
        assert pub.status_code == 200, pub.text
        assert pub.json()["data"]["overall_score"] == 74.5

        bad = client.get(f"/api/v1/public/audits/{token}tampered")
        assert bad.status_code == 404

        detail = client.get(f"/api/v1/audits/{audit_id}", headers=headers)
        assert detail.status_code == 200
        assert detail.json()["data"]["view_count"] >= 1

        # Bulk approve
        bulk = client.post(
            "/api/v1/approvals/bulk-action",
            headers=headers,
            json={"ids": [a1_id, a2_id], "action": "approve", "note": "Bulk check"},
        )
        assert bulk.status_code == 200, bulk.text
        assert bulk.json()["data"]["succeeded"] == 2
        assert len(bulk.json()["data"]["failed"]) == 0
