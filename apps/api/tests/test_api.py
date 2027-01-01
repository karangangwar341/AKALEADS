from __future__ import annotations

import hashlib
import hmac
import json
import os
import tempfile

# Isolate tests on a temporary SQLite database before importing app
_tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
_tmp.close()
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp.name}"
os.environ["AUTO_SEED"] = "true"

from fastapi.testclient import TestClient  # noqa: E402

from ai.services.reply_intelligence import classify_reply  # noqa: E402
from ai.services.scoring import calculate_opportunity_score  # noqa: E402
from config import get_settings  # noqa: E402
from integrations.crawling.auditor import analyze_html_document  # noqa: E402
from integrations.crawling.ssrf import UnsafeURLError, validate_safe_url  # noqa: E402
from main import app  # noqa: E402

client = TestClient(app)


def _auth_headers() -> dict[str, str]:
    settings = get_settings()
    resp = client.post(
        "/api/v1/auth/login",
        json={"email": settings.seed_admin_email, "password": settings.seed_admin_password},
    )
    assert resp.status_code == 200, resp.text
    token = resp.json()["data"]["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_health_and_auth():
    with TestClient(app) as c:
        assert c.get("/api/v1/health/live").status_code == 200
        assert c.get("/api/v1/health/ready").status_code == 200
        # Unauthenticated request must fail
        assert c.get("/api/v1/leads").status_code == 401
        headers = _auth_headers()
        me = c.get("/api/v1/users/me", headers=headers)
        assert me.status_code == 200
        assert me.json()["data"]["role"] == "owner"


def test_lead_crud_and_deduplication():
    with TestClient(app) as c:
        headers = _auth_headers()
        payload = {
            "business_name": "Sunrise Skin Clinic",
            "specialty": "dermatology",
            "city": "Lucknow",
            "website_url": "https://sunriseskin-test.example",
            "email": "hello@sunriseskin-test.example",
            "phone": "9839000111",
        }
        r1 = c.post("/api/v1/leads", json=payload, headers=headers)
        assert r1.status_code == 201, r1.text
        lead_id = r1.json()["data"]["id"]

        # Duplicate domain must be rejected with 409
        r2 = c.post("/api/v1/leads", json=payload, headers=headers)
        assert r2.status_code == 409

        # Invalid status transition must be rejected
        bad = c.patch(f"/api/v1/leads/{lead_id}", json={"status": "won"}, headers=headers)
        assert bad.status_code == 400

        # Valid status transition works
        ok = c.patch(f"/api/v1/leads/{lead_id}", json={"status": "qualified"}, headers=headers)
        assert ok.status_code == 200
        assert ok.json()["data"]["status"] == "qualified"


def test_ssrf_protection_blocks_internal_targets():
    for bad_url in [
        "http://127.0.0.1:8000/admin",
        "http://localhost/secret",
        "http://169.254.169.254/latest/meta-data/",
        "file:///etc/passwd",
    ]:
        try:
            validate_safe_url(bad_url)
            assert False, f"Expected UnsafeURLError for {bad_url}"
        except UnsafeURLError:
            pass


def test_deterministic_website_audit():
    html = "<html><head><title>Hi</title></head><body><p>Welcome clinic</p><img src='a.jpg'></body></html>"
    res = analyze_html_document("http://clinic.example/", html, http_status=200, has_ssl=False)
    assert res.status == "completed"
    assert res.overall_score < 70
    categories = {f.category for f in res.findings}
    assert "technical" in categories  # missing SSL
    assert "mobile" in categories     # missing viewport
    assert "conversion" in categories # missing appointment journey
    assert "accessibility" in categories


def test_scoring_and_reply_intelligence():
    score, brk = calculate_opportunity_score(
        specialty="dermatology",
        city="Lucknow",
        website_url="https://example.com",
        audit_score=55.0,
        has_email=True,
        has_phone=True,
        verified=True,
    )
    assert 0 <= score <= 100
    assert "factors" in brk and "explanations" in brk

    unsub = classify_reply("Please unsubscribe me and do not contact again.")
    assert unsub.category == "unsubscribe"
    assert unsub.deterministic_trigger is True

    price = classify_reply("How much does a clinic website cost?")
    assert price.category == "pricing_question"
    assert price.requires_human_review is True


def test_approval_send_and_duplicate_prevention():
    with TestClient(app) as c:
        headers = _auth_headers()
        approvals = c.get("/api/v1/approvals?status=pending", headers=headers).json()["data"]
        assert len(approvals) >= 1
        appr = approvals[0]

        # Approve with exact content hash
        approved = c.post(
            f"/api/v1/approvals/{appr['id']}/approve",
            json={"expected_content_hash": appr["content_hash"], "note": "Looks factual and polite"},
            headers=headers,
        )
        assert approved.status_code == 200, approved.text
        msg_id = approved.json()["data"]["message_id"]

        # Sending once succeeds
        s1 = c.post(f"/api/v1/messages/{msg_id}/send", headers=headers)
        assert s1.status_code == 200, s1.text
        assert s1.json()["data"]["status"] == "sent"

        # Sending a second time is blocked (duplicate delivery prevention)
        s2 = c.post(f"/api/v1/messages/{msg_id}/send", headers=headers)
        assert s2.status_code == 409


def test_webhook_signature_and_idempotency():
    with TestClient(app) as c:
        settings = get_settings()
        body = json.dumps({
            "event_id": "evt-unsub-001",
            "event_type": "inbound_reply",
            "sender_email": "optout-test@example.in",
            "subject": "Re: clinic site",
            "body": "Please remove me from your list.",
        }).encode("utf-8")

        # Missing/bad signature rejected
        bad = c.post("/api/v1/webhooks/email/postmark", content=body, headers={"X-Webhook-Signature": "bad"})
        assert bad.status_code == 401

        sig = hmac.new(settings.email_webhook_secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
        r1 = c.post("/api/v1/webhooks/email/postmark", content=body, headers={"X-Webhook-Signature": sig})
        assert r1.status_code == 200
        assert r1.json()["data"]["status"] == "processed"
        assert r1.json()["data"]["classification"] == "unsubscribe"

        # Replayed webhook is ignored idempotently
        r2 = c.post("/api/v1/webhooks/email/postmark", content=body, headers={"X-Webhook-Signature": sig})
        assert r2.status_code == 200
        assert r2.json()["data"]["status"] == "duplicate_ignored"


def test_full_prospect_pipeline_and_outbox():
    from database.session import SessionLocal
    from events.outbox import publish_unpublished_events

    with TestClient(app) as c:
        headers = _auth_headers()
        lead_resp = c.post(
            "/api/v1/leads",
            json={
                "business_name": "Metro Dental Pipeline Test",
                "specialty": "dental",
                "city": "Lucknow",
                "email": "pipeline-test@metrodental.example",
                "phone": "9839099887",
            },
            headers=headers,
        )
        assert lead_resp.status_code == 201
        lead_id = lead_resp.json()["data"]["id"]

        run_resp = c.post(
            f"/api/v1/leads/{lead_id}/run-pipeline",
            json={"skip_live_crawl": True},
            headers=headers,
        )
        assert run_resp.status_code == 200, run_resp.text
        data = run_resp.json()["data"]
        assert data["status"] == "waiting_approval"
        assert data["approval_id"] is not None

        # Verify AgentRun & steps persisted
        runs = c.get("/api/v1/agents/runs", headers=headers).json()["data"]
        matching = [r for r in runs if r["id"] == data["run_id"]]
        assert len(matching) == 1
        assert len(matching[0]["steps"]) == 7

        # Verify outbox events publish cleanly
        with SessionLocal() as db:
            published_count = publish_unpublished_events(db)
            assert published_count >= 1
