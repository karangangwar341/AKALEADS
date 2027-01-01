from __future__ import annotations

import base64
import hashlib
import hmac
import json
import sys
import time
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "apps" / "api" / "src"))

from ai.model_gateway.gateway import ModelGateway
from config import get_settings
from database.models import (
    Campaign,
    CampaignLead,
    Conversation,
    EmailEvent,
    Lead,
    Message,
    SuppressionEntry,
)
from database.session import SessionLocal
from integrations.crawling.auditor import extract_contact_emails
from main import app
from security.auth import verify_svix_signature


def _login_token(client: TestClient) -> str:
    r = client.post(
        "/api/v1/auth/login",
        json={"email": "admin@akainnovations.in", "password": "AdminChangeMe123!"},
    )
    assert r.status_code == 200, r.text
    return r.json()["data"]["access_token"]


def _sign_hmac(raw: bytes, secret: str) -> str:
    return hmac.new(secret.encode("utf-8"), raw, hashlib.sha256).hexdigest()


def _sign_svix(raw: bytes, msg_id: str, ts: str, whsec_secret: str) -> str:
    key = base64.b64decode(whsec_secret[len("whsec_"):])
    signed = f"{msg_id}.{ts}.".encode("utf-8") + raw
    sig = base64.b64encode(hmac.new(key, signed, hashlib.sha256).digest()).decode("utf-8")
    return f"v1,{sig}"


def test_svix_signature_verification():
    secret = "whsec_" + base64.b64encode(b"0123456789abcdef0123456789abcdef").decode("utf-8")
    raw = b'{"type":"email.delivered","data":{"email_id":"em_123"}}'
    now_ts = str(int(time.time()))
    sig = _sign_svix(raw, "msg_1", now_ts, secret)

    assert verify_svix_signature(raw, "msg_1", now_ts, sig, secret) is True
    assert verify_svix_signature(raw, "msg_1", now_ts, "v1,bad", secret) is False
    assert verify_svix_signature(raw, "msg_2", now_ts, sig, secret) is False

    old_ts = str(int(time.time()) - 600)
    old_sig = _sign_svix(raw, "msg_1", old_ts, secret)
    assert verify_svix_signature(raw, "msg_1", old_ts, old_sig, secret) is False


def test_extract_contact_emails_filters_and_ranks():
    html = """
    <html><body>
      <img src="banner@2x.png" />
      <p>Ignore noreply@clinic.in and test@example.com and err@sentry.io</p>
      <p>General: office@brightcare.in</p>
      <a href="mailto:Appointments@BrightCare.in?subject=Visit">Book</a>
      <a href="mailto:info@brightcare.in">Info</a>
    </body></html>
    """
    emails = extract_contact_emails(html)
    assert emails[0] == "appointments@brightcare.in"
    assert "info@brightcare.in" in emails
    assert "office@brightcare.in" in emails
    assert not any("noreply" in e or "example.com" in e or "sentry.io" in e or e.endswith(".png") for e in emails)


def test_webhook_inbound_reply_attaches_to_conversation_and_advances_lead():
    with TestClient(app) as client:
        with SessionLocal() as db:
            lead = Lead(
                business_name="Webhook Reply Clinic",
                normalized_name="webhook reply clinic",
                specialty="dermatology",
                city="Lucknow",
                email="replyclinic@aka-test.in",
                status="contacted",
            )
            db.add(lead)
            db.flush()
            conv = Conversation(lead_id=lead.id, subject="Website note for clinic", status="open")
            db.add(conv)
            db.commit()
            lead_id, conv_id = lead.id, conv.id

        payload = {
            "event_id": f"wh-reply-{int(time.time() * 1000)}",
            "event_type": "inbound_reply",
            "sender_email": "replyclinic@aka-test.in",
            "subject": "Re: Website note for clinic",
            "body": "Sounds good, we are interested! Let's talk this week.",
        }
        raw = json.dumps(payload).encode("utf-8")
        sig = _sign_hmac(raw, get_settings().email_webhook_secret)
        r = client.post(
            "/api/v1/webhooks/email/console",
            content=raw,
            headers={"Content-Type": "application/json", "x-webhook-signature": sig},
        )
        assert r.status_code == 200, r.text
        data = r.json()["data"]
        assert data["classification"] == "interested"
        assert data["conversation_id"] == str(conv_id)

        # Duplicate replay ignored idempotently
        r_dup = client.post(
            "/api/v1/webhooks/email/console",
            content=raw,
            headers={"Content-Type": "application/json", "x-webhook-signature": sig},
        )
        assert r_dup.status_code == 200
        assert r_dup.json()["data"]["status"] == "duplicate_ignored"

        with SessionLocal() as db:
            updated_lead = db.get(Lead, lead_id)
            updated_conv = db.get(Conversation, conv_id)
            assert updated_lead.status == "engaged"
            assert updated_conv.last_reply_category == "interested"
            assert updated_conv.suggested_reply != ""
            msgs = db.query(Message).filter(Message.conversation_id == conv_id).all()
            assert len(msgs) == 1
            assert msgs[0].direction == "inbound"


def test_resend_svix_delivery_bounce_and_complaint_lifecycle():
    whsec = "whsec_" + base64.b64encode(b"abcdef0123456789abcdef0123456789").decode("utf-8")
    with TestClient(app) as client:
        with SessionLocal() as db:
            lead = Lead(
                business_name="Bounce Test Clinic",
                normalized_name="bounce test clinic",
                specialty="dental",
                city="Lucknow",
                email="bounceclinic@aka-test.in",
                status="contacted",
            )
            db.add(lead)
            db.flush()
            conv = Conversation(lead_id=lead.id, subject="Audit summary", status="open")
            db.add(conv)
            db.flush()
            msg = Message(
                conversation_id=conv.id,
                direction="outbound",
                sender="outreach@akainnovations.example",
                recipient="bounceclinic@aka-test.in",
                subject="Audit summary",
                body="Hello",
                status="sent",
                provider_message_id="resend_em_999",
            )
            db.add(msg)
            db.commit()
            msg_id, lead_id = msg.id, lead.id

        with patch.object(get_settings(), "resend_webhook_secret", whsec):
            # 1) Delivered event
            delivered_raw = json.dumps({"type": "email.delivered", "data": {"email_id": "resend_em_999", "to": ["bounceclinic@aka-test.in"]}}).encode()
            ts = str(int(time.time()))
            r1 = client.post(
                "/api/v1/webhooks/email/resend",
                content=delivered_raw,
                headers={
                    "Content-Type": "application/json",
                    "svix-id": f"svix-del-{ts}",
                    "svix-timestamp": ts,
                    "svix-signature": _sign_svix(delivered_raw, f"svix-del-{ts}", ts, whsec),
                },
            )
            assert r1.status_code == 200, r1.text
            assert r1.json()["data"]["matched_message"] is True

            # 2) Hard bounce event -> suppresses recipient
            bounce_raw = json.dumps({
                "type": "email.bounced",
                "data": {"email_id": "resend_em_999", "to": ["bounceclinic@aka-test.in"], "bounce": {"type": "hard"}},
            }).encode()
            r2 = client.post(
                "/api/v1/webhooks/email/resend",
                content=bounce_raw,
                headers={
                    "Content-Type": "application/json",
                    "svix-id": f"svix-bnc-{ts}",
                    "svix-timestamp": ts,
                    "svix-signature": _sign_svix(bounce_raw, f"svix-bnc-{ts}", ts, whsec),
                },
            )
            assert r2.status_code == 200, r2.text

        with SessionLocal() as db:
            m = db.get(Message, msg_id)
            assert m.status == "bounced"
            assert db.query(EmailEvent).filter(EmailEvent.message_id == msg_id).count() == 2
            assert db.query(SuppressionEntry).filter(SuppressionEntry.email == "bounceclinic@aka-test.in").first() is not None
            assert db.get(Lead, lead_id).status == "suppressed"


def test_campaign_batch_respects_daily_limit_and_skips_suppressed():
    with TestClient(app) as client:
        token = _login_token(client)
        headers = {"Authorization": f"Bearer {token}"}
        with SessionLocal() as db:
            camp = Campaign(
                name="Batch Limit Test Campaign",
                target_cities=["Lucknow"],
                specialties=["dermatology"],
                daily_limit=1,
                status="active",
                require_approval=True,
            )
            l1 = Lead(business_name="Batch Clinic One", normalized_name="batch clinic one", specialty="dermatology", city="Lucknow", email="b1@aka-test.in", status="discovered")
            l2 = Lead(business_name="Batch Clinic Two", normalized_name="batch clinic two", specialty="dermatology", city="Lucknow", email="b2@aka-test.in", status="discovered")
            l3 = Lead(business_name="Batch Suppressed", normalized_name="batch suppressed", specialty="dermatology", city="Lucknow", email="b3@aka-test.in", status="suppressed")
            db.add_all([camp, l1, l2, l3])
            db.flush()
            db.add_all([
                CampaignLead(campaign_id=camp.id, lead_id=l3.id),
                CampaignLead(campaign_id=camp.id, lead_id=l1.id),
                CampaignLead(campaign_id=camp.id, lead_id=l2.id),
            ])
            db.commit()
            camp_id = str(camp.id)

        r = client.post(
            f"/api/v1/campaigns/{camp_id}/run-batch?max_leads=5&skip_live_crawl=true",
            headers=headers,
        )
        assert r.status_code == 200, r.text
        data = r.json()["data"]
        assert data["processed"] == 1
        assert data["skipped"] >= 1
        assert data["remaining_quota"] == 0

        # Second call immediately hits daily limit
        r2 = client.post(
            f"/api/v1/campaigns/{camp_id}/run-batch?max_leads=5&skip_live_crawl=true",
            headers=headers,
        )
        assert r2.status_code == 200
        assert r2.json()["data"]["status"] == "daily_limit_reached"
        assert r2.json()["data"]["processed"] == 0


def test_model_gateway_optout_priority_and_unsubscribe_footer():
    gw = ModelGateway(default_provider="openai", api_keys={"openai": "fake-key-for-unit-test"})

    # Deterministic opt-out NEVER calls the LLM
    with patch.object(gw, "_invoke_provider") as mock_llm:
        cls, meta = gw.classify_reply_with_llm("Please unsubscribe me immediately.")
        assert cls.category == "unsubscribe"
        assert meta["provider"] == "deterministic"
        mock_llm.assert_not_called()

    # LLM outreach draft auto-appends unsubscribe footer if omitted
    fake_json = json.dumps({
        "value_proposition": "Clearer clinic website",
        "personalization_points": ["Mobile viewport"],
        "email_subject": "Website idea for Care Clinic",
        "email_body": "Hello Team Care Clinic, we noticed your clinic website is missing a mobile viewport tag and could be easier to navigate on phones.",
    })
    with patch.object(gw, "_invoke_provider", return_value=(fake_json, 80, 50, "gpt-4o-mini")):
        res = gw.draft_outreach(
            business_name="Care Clinic",
            specialty="dental",
            city="Lucknow",
            service_offering="Clinic Website Development",
            audit_findings=[{"title": "Missing viewport"}],
        )
        assert res.fallback_used is False
        assert "unsubscribe" in res.structured["email_body"].lower()


def test_httponly_cookie_auth_login_and_logout():
    with TestClient(app) as client:
        r = client.post(
            "/api/v1/auth/login",
            json={"email": "admin@akainnovations.in", "password": "AdminChangeMe123!"},
        )
        assert r.status_code == 200
        cookie_header = r.headers.get("set-cookie", "").lower()
        assert "aka_access_token=" in cookie_header
        assert "httponly" in cookie_header

        # Authenticate using ONLY the httpOnly cookie (no Authorization header)
        me = client.get("/api/v1/users/me")
        assert me.status_code == 200, me.text
        assert me.json()["data"]["email"] == "admin@akainnovations.in"

        # Logout revokes session and clears cookie
        lo = client.post("/api/v1/auth/logout")
        assert lo.status_code == 200
        assert lo.json()["data"]["session_revoked"] is True

        # Using the revoked Bearer token afterwards fails closed
        old_token = r.json()["data"]["access_token"]
        me_after = client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {old_token}"})
        assert me_after.status_code == 401
