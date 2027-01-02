from __future__ import annotations

from types import SimpleNamespace
from uuid import uuid4

from fastapi.testclient import TestClient

from config import get_settings
from database.models import Approval, AuditLog, Lead, Message, SuppressionEntry
from database.session import Base, SessionLocal, engine
from integrations.email.auto_send import evaluate_auto_send_checklist, try_auto_send_approval
from main import app
from security.auth import compute_content_hash


def _headers(client: TestClient) -> dict[str, str]:
    s = get_settings()
    r = client.post(
        "/api/v1/auth/login",
        json={"email": s.seed_admin_email, "password": s.seed_admin_password},
        headers={"X-Forwarded-For": f"10.66.{uuid4().int % 250}.{uuid4().int % 250}"},
    )
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['data']['access_token']}"}


def _fake_settings(prod: bool = False):
    return SimpleNamespace(
        email_provider="console",
        resend_api_key="",
        email_from_address="outreach@mail.akainnovations.com",
        is_production=prod,
        outbound_enforce_quiet_hours=False,
        outbound_start_hour_ist=9,
        outbound_end_hour_ist=20,
    )


def _seed_lead_and_approval(db, *, email: str, body: str, subject: str = "Proposal for Clinic", opp: float = 88.0):
    lead = Lead(
        business_name="AutoSend Test Clinic",
        normalized_name=f"autosend test clinic {uuid4().hex[:6]}",
        specialty="clinic",
        city="Lucknow",
        email=email,
        opportunity_score=opp,
        status="ready_for_review",
    )
    db.add(lead)
    db.flush()
    appr = Approval(
        lead_id=lead.id,
        recipient_email=email,
        subject=subject,
        body=body,
        content_hash=compute_content_hash(email, subject, body),
        status="pending",
    )
    db.add(appr)
    db.commit()
    return lead, appr


GOOD_BODY = (
    "Hello Team Test Clinic,\n\n"
    "We reviewed your website and prepared a concise proposal showing how AKA Innovations can help.\n\n"
    "Best regards,\nAKA Innovations\n\n"
    "If you prefer not to receive future emails from us, simply reply 'unsubscribe'."
)


def test_auto_send_is_fail_closed_across_every_checklist_item():
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        lead, appr = _seed_lead_and_approval(db, email=f"ok-{uuid4().hex[:5]}@clinic.example", body=GOOD_BODY)
        base_cfg = {"auto_send_enabled": True, "auto_send_min_score": 75, "auto_send_daily_cap": 10}

        # 1) Disabled toggle -> BLOCKED
        ok, checks = evaluate_auto_send_checklist(
            db, lead=lead, recipient=lead.email, subject=appr.subject, body=GOOD_BODY,
            opportunity_score=90.0, campaign_id=None, ws_cfg={**base_cfg, "auto_send_enabled": False}, settings=_fake_settings(),
        )
        assert not ok and checks["auto_send_enabled"] is False

        # 2) WhatsApp channel -> NEVER auto-sent
        ok, checks = evaluate_auto_send_checklist(
            db, lead=lead, recipient="whatsapp:919999999999", subject=appr.subject, body=GOOD_BODY,
            opportunity_score=90.0, campaign_id=None, ws_cfg=base_cfg, settings=_fake_settings(),
        )
        assert not ok and checks["email_channel_only"] is False

        # 3) Missing unsubscribe -> BLOCKED
        ok, checks = evaluate_auto_send_checklist(
            db, lead=lead, recipient=lead.email, subject=appr.subject, body="Hello there, this proposal has enough length but no opt out text.",
            opportunity_score=90.0, campaign_id=None, ws_cfg=base_cfg, settings=_fake_settings(),
        )
        assert not ok and checks["has_opt_out_notice"] is False

        # 4) Placeholder or markdown -> BLOCKED
        ok, checks = evaluate_auto_send_checklist(
            db, lead=lead, recipient=lead.email, subject=appr.subject, body=GOOD_BODY + "\n[Your Name]",
            opportunity_score=90.0, campaign_id=None, ws_cfg=base_cfg, settings=_fake_settings(),
        )
        assert not ok and checks["zero_placeholders"] is False

        ok, checks = evaluate_auto_send_checklist(
            db, lead=lead, recipient=lead.email, subject=appr.subject, body=GOOD_BODY.replace("Hello", "**Hello**"),
            opportunity_score=90.0, campaign_id=None, ws_cfg=base_cfg, settings=_fake_settings(),
        )
        assert not ok and checks["no_markdown_artifacts"] is False

        # 5) Score below threshold -> BLOCKED
        ok, checks = evaluate_auto_send_checklist(
            db, lead=lead, recipient=lead.email, subject=appr.subject, body=GOOD_BODY,
            opportunity_score=60.0, campaign_id=None, ws_cfg=base_cfg, settings=_fake_settings(),
        )
        assert not ok and checks["score_meets_threshold"] is False

        # 6) Suppressed email -> BLOCKED
        db.add(SuppressionEntry(email=lead.email.lower(), reason="test"))
        db.commit()
        ok, checks = evaluate_auto_send_checklist(
            db, lead=lead, recipient=lead.email, subject=appr.subject, body=GOOD_BODY,
            opportunity_score=90.0, campaign_id=None, ws_cfg=base_cfg, settings=_fake_settings(),
        )
        assert not ok and checks["suppression_clear"] is False

        # 7) Production with console email provider -> fail-closed!
        lead2, appr2 = _seed_lead_and_approval(db, email=f"prod-{uuid4().hex[:5]}@clinic.example", body=GOOD_BODY)
        ok, checks = evaluate_auto_send_checklist(
            db, lead=lead2, recipient=lead2.email, subject=appr2.subject, body=GOOD_BODY,
            opportunity_score=90.0, campaign_id=None, ws_cfg=base_cfg, settings=_fake_settings(prod=True),
        )
        assert not ok and checks["provider_configured"] is False


def test_auto_send_blocks_junk_scraped_emails_and_generic_names():
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        base_cfg = {"auto_send_enabled": True, "auto_send_min_score": 70, "auto_send_daily_cap": 10}
        # Blocked provider domain (exa.ai) & press@ prefix
        lead, appr = _seed_lead_and_approval(db, email="press@exa.ai", body=GOOD_BODY)
        ok, checks = evaluate_auto_send_checklist(
            db, lead=lead, recipient="press@exa.ai", subject=appr.subject, body=GOOD_BODY,
            opportunity_score=95.0, campaign_id=None, ws_cfg=base_cfg, settings=_fake_settings(),
        )
        assert not ok and checks["recipient_not_blocked_or_junk"] is False

        # Blocked aggregator/chain email
        ok2, checks2 = evaluate_auto_send_checklist(
            db, lead=lead, recipient="brandlisting@apollopharmacy.org", subject=appr.subject, body=GOOD_BODY,
            opportunity_score=95.0, campaign_id=None, ws_cfg=base_cfg, settings=_fake_settings(),
        )
        assert not ok2 and checks2["recipient_not_blocked_or_junk"] is False

        # Generic placeholder business name
        generic_lead = Lead(
            business_name="pharmacies",
            normalized_name=f"pharmacies {uuid4().hex[:6]}",
            specialty="pharmacy",
            city="Lucknow",
            email="hello@localshop.in",
            opportunity_score=90.0,
            status="ready_for_review",
        )
        db.add(generic_lead)
        db.commit()
        ok3, checks3 = evaluate_auto_send_checklist(
            db, lead=generic_lead, recipient="hello@localshop.in", subject=appr.subject, body=GOOD_BODY,
            opportunity_score=90.0, campaign_id=None, ws_cfg=base_cfg, settings=_fake_settings(),
        )
        assert not ok3 and checks3["valid_business_name"] is False


def test_auto_send_quiet_hours_check_does_not_crash():
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        lead, appr = _seed_lead_and_approval(db, email=f"qh-{uuid4().hex[:5]}@clinic.example", body=GOOD_BODY)
        qh_settings = _fake_settings()
        qh_settings.outbound_enforce_quiet_hours = True
        qh_settings.outbound_start_hour_ist = 0
        qh_settings.outbound_end_hour_ist = 24
        ok, checks = evaluate_auto_send_checklist(
            db, lead=lead, recipient=lead.email, subject=appr.subject, body=GOOD_BODY,
            opportunity_score=90.0, campaign_id=None,
            ws_cfg={"auto_send_enabled": True, "auto_send_min_score": 70, "auto_send_daily_cap": 10},
            settings=qh_settings,
        )
        assert ok is True and checks["quiet_hours_ok"] is True


def test_auto_send_dispatches_and_respects_daily_cap():
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        cfg = {"auto_send_enabled": True, "auto_send_min_score": 75, "auto_send_daily_cap": 1}
        lead1, appr1 = _seed_lead_and_approval(db, email=f"go-{uuid4().hex[:5]}@clinic.example", body=GOOD_BODY)
        res1 = try_auto_send_approval(db, approval=appr1, lead=lead1, opportunity_score=85.0, ws_cfg=cfg, settings=_fake_settings())
        db.commit()
        assert res1["auto_sent"] is True
        assert appr1.status == "approved"
        assert lead1.status == "contacted"
        assert db.query(Message).filter(Message.approval_id == appr1.id, Message.status == "sent").count() == 1
        assert db.query(AuditLog).filter(AuditLog.action == "approval.auto_sent", AuditLog.resource_id == str(appr1.id)).count() == 1

        # Second email hits daily cap = 1 and stays safely pending!
        lead2, appr2 = _seed_lead_and_approval(db, email=f"cap-{uuid4().hex[:5]}@clinic.example", body=GOOD_BODY)
        res2 = try_auto_send_approval(db, approval=appr2, lead=lead2, opportunity_score=92.0, ws_cfg=cfg, settings=_fake_settings())
        assert res2["auto_sent"] is False
        assert "global_daily_cap_ok" in res2["failed_checks"]
        assert appr2.status == "pending"


def test_workspace_settings_persists_auto_send_toggle():
    with TestClient(app) as client:
        headers = _headers(client)
        r = client.put(
            "/api/v1/settings/workspace",
            headers=headers,
            json={
                "auto_send_enabled": True,
                "auto_send_min_score": 82,
                "auto_send_daily_cap": 12,
                "default_daily_limit": 20,
            },
        )
        assert r.status_code == 200, r.text
        d = r.json()["data"]
        assert d["auto_send_enabled"] is True
        assert d["auto_send_min_score"] == 82
        assert d["auto_send_daily_cap"] == 12
        assert "auto_sent_today" in d

        # Restore safe default OFF
        r2 = client.put("/api/v1/settings/workspace", headers=headers, json={"auto_send_enabled": False})
        assert r2.status_code == 200
        assert r2.json()["data"]["auto_send_enabled"] is False
