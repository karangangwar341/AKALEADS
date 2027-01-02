from __future__ import annotations

from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

from ai.services.personalization import generate_whatsapp_proposal, normalize_whatsapp_digits
from ai.services.scoring import calculate_opportunity_score
from config import get_settings
from database.models import Approval, Lead, Message
from database.session import SessionLocal
from integrations.crawling.auditor import run_no_website_online_presence_audit, select_priority_internal_links
from main import app
from security.auth import compute_content_hash


def _headers(client: TestClient) -> dict[str, str]:
    s = get_settings()
    r = client.post(
        "/api/v1/auth/login",
        json={"email": s.seed_admin_email, "password": s.seed_admin_password},
        headers={"X-Forwarded-For": f"10.99.{uuid4().int % 250}.{uuid4().int % 250}"},
    )
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['data']['access_token']}"}


def test_select_priority_internal_links_uses_sitemap_and_campaign_keywords():
    home_html = '<a href="/contact">Contact</a><a href="/about">About</a>'
    sitemap = [
        "https://store.example/pharmacist-credentials",
        "https://store.example/drug-license-disclosure",
        "https://store.example/medicines-catalog",
        "https://store.example/random-page",
    ]
    links = select_priority_internal_links(
        "https://store.example",
        home_html,
        max_extra=11,
        sitemap_urls=sitemap,
        extra_keywords=["pharmacist", "drug license", "medicine"],
    )
    assert len(links) >= 5
    # Campaign-relevant sitemap pages must bubble to the very top
    assert "https://store.example/pharmacist-credentials" in links[:4]
    assert "https://store.example/drug-license-disclosure" in links[:4]
    assert "https://store.example/medicines-catalog" in links[:4]


def test_no_website_scores_higher_than_decent_website():
    no_web, b1 = calculate_opportunity_score(specialty="pharmacy", city="Lucknow", website_url="", has_phone=True, business_name="Local Chemist")
    with_web, b2 = calculate_opportunity_score(specialty="pharmacy", city="Lucknow", website_url="https://x.in", audit_score=80.0, has_phone=True, business_name="Local Chemist")
    assert b1["factors"]["digital_gap"] == 98.0
    assert b1["factors"]["service_fit"] == 96.0
    assert no_web > with_web


def test_scorer_v2_penalizes_large_chains_and_rewards_campaign_gaps():
    local_score, local_b = calculate_opportunity_score(
        business_name="Shakun Medical Store",
        specialty="pharmacy",
        city="Lucknow",
        website_url="https://shakunsales.com",
        audit_score=60.0,
        campaign_fit_score=40.0,
        online_presence_score=43.5,
        google_reviews=42,
        has_email=True,
    )
    chain_score, chain_b = calculate_opportunity_score(
        business_name="Apollo Pharmacy INDRA NAGAR LUCKNOW",
        specialty="pharmacy",
        city="Lucknow",
        website_url="https://www.apollopharmacy.in",
        audit_score=87.0,
        campaign_fit_score=80.0,
        online_presence_score=85.0,
        has_email=True,
    )
    assert local_b["is_large_chain"] is False
    assert chain_b["is_large_chain"] is True
    assert chain_b["chain_penalty"] == 22.0
    assert local_score >= 75.0
    assert chain_score < 50.0
    assert local_score > chain_score + 25.0


def test_no_website_online_presence_audit_and_whatsapp_proposal():
    with patch("integrations.crawling.online_presence.search_web", return_value=[
        {"title": "Basyl Pharmacy Lucknow - Justdial", "url": "https://www.justdial.com/lucknow/basyl", "snippet": "..."}
    ]):
        res = run_no_website_online_presence_audit(
            lead_context={"business_name": "Basyl Pharmacy", "city": "Lucknow", "specialty": "pharmacy", "enable_web_search": True},
            campaign_context={
                "name": "Lucknow Medical Stores",
                "service_offering": "Public Medicine Catalog, Price Transparency & Pharmacist Profile Website",
                "specialties": ["pharmacy"],
            },
        )
    assert res.status == "completed"
    assert res.page_metadata["is_no_website"] is True
    assert res.page_metadata["online_presence"]["directory_listings"][0]["platform"] == "Justdial"
    assert len(res.page_metadata["campaign_checks"]) == 5

    wa = generate_whatsapp_proposal(
        business_name="Basyl Pharmacy",
        specialty="pharmacy",
        city="Lucknow",
        service_offering="Public Medicine Catalog & Pharmacist Website",
        campaign_checks=res.page_metadata["campaign_checks"],
        has_website=False,
        audit_report_url="https://admin.akainnovations.com/r/basyl-pharmacy-abc123def45678",
    )
    assert wa["channel"] == "whatsapp"
    assert "great opportunity" in wa["email_body"].lower()
    assert "stop" in wa["email_body"].lower()
    assert "https://admin.akainnovations.com/r/basyl-pharmacy-abc123def45678" in wa["email_body"]
    assert normalize_whatsapp_digits("+91 91258-06001") == "919125806001"
    assert normalize_whatsapp_digits("9125806001") == "919125806001"


def test_approving_whatsapp_proposal_never_queues_email_message():
    with TestClient(app) as client:
        headers = _headers(client)
        with SessionLocal() as db:
            lead = Lead(
                business_name="Basyl Test Pharmacy",
                normalized_name=f"basyl test pharmacy {uuid4().hex[:4]}",
                specialty="pharmacy",
                city="Lucknow",
                phone="+919125806001",
                email="",
                website_url="",
            )
            db.add(lead)
            db.flush()
            body = "Hi Team Basyl, great opportunity to launch online. Reply STOP to opt out."
            appr = Approval(
                lead_id=lead.id,
                recipient_email="whatsapp:919125806001",
                subject="WhatsApp Proposal: Basyl Test Pharmacy",
                body=body,
                content_hash=compute_content_hash("whatsapp:919125806001", "WhatsApp Proposal: Basyl Test Pharmacy", body),
                compliance_checks={"channel": "whatsapp", "manual_whatsapp_only": True, "suppression_clear": True, "has_opt_out_notice": True},
                status="pending",
            )
            db.add(appr)
            db.commit()
            appr_id = str(appr.id)

        r = client.post(f"/api/v1/approvals/{appr_id}/approve", headers=headers, json={"note": "Looks good"})
        assert r.status_code == 200, r.text
        data = r.json()["data"]
        assert data["channel"] == "whatsapp"
        assert data["whatsapp_url"].startswith("https://wa.me/919125806001?text=")
        assert data["message_id"] is None

        with SessionLocal() as db:
            from uuid import UUID
            assert db.query(Message).filter(Message.approval_id == UUID(appr_id)).count() == 0


def test_whatsapp_and_campaign_sanitize_custom_prompt_and_reference_links():
    from modules.campaigns_router import _sanitize_qualification_criteria

    cleaned = _sanitize_qualification_criteria({
        "messaging_prompt": "Mention we help stores stay aligned with official guidelines.",
        "reference_links": [
            "https://cdsco.gov.in/opencms/opencms/en/Home/",
            "javascript:alert(1)",
            "http://example.org/notice",
            "https://cdsco.gov.in/opencms/opencms/en/Home/",
        ],
    })
    assert cleaned["reference_links"] == [
        "https://cdsco.gov.in/opencms/opencms/en/Home/",
        "http://example.org/notice",
    ]
    wa = generate_whatsapp_proposal(
        business_name="Basyl Pharmacy",
        specialty="pharmacy",
        city="Lucknow",
        service_offering="Medicine Catalog & Pharmacist Portal",
        has_website=False,
        messaging_prompt=cleaned["messaging_prompt"],
        reference_links=cleaned["reference_links"],
        audit_report_url="https://admin.akainnovations.com/r/basyl-pharmacy-abc123def45678",
    )
    assert "official guidelines" in wa["email_body"].lower()
    assert "https://cdsco.gov.in/opencms/opencms/en/Home/" in wa["email_body"]
    assert "javascript:" not in wa["email_body"]
