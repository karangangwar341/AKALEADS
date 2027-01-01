from __future__ import annotations

from fastapi.testclient import TestClient

from ai.services.company_profile import match_best_offering, save_company_profile
from ai.services.personalization import generate_outreach_draft
from config import get_settings
from database.models import Approval, Lead, WebsiteAudit, AuditFinding
from database.session import SessionLocal
from main import app


def _login(client: TestClient) -> dict[str, str]:
    s = get_settings()
    r = client.post("/api/v1/auth/login", json={"email": s.seed_admin_email, "password": s.seed_admin_password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['data']['access_token']}"}


def test_offering_matcher_selects_skoolconnect_for_schools_and_website_for_clinics():
    profile = {
        "company_name": "AKA Innovations",
        "website_url": "https://www.akainnovations.com",
        "offerings": [
            {
                "name": "SkoolConnect School ERP",
                "category": "product",
                "url": "https://www.akainnovations.com/skoolconnect",
                "target_audience": "K-12 schools, preschools, academies",
                "summary": "All-in-one school ERP for admissions, fees, attendance, and parent communication.",
                "key_features": ["Online fee payment", "Automated attendance alerts", "Parent mobile portal"],
                "benefits": ["Cuts manual fee tracking work", "Improves parent transparency"],
                "ideal_pain_points": ["manual registers", "scattered parent updates"],
            },
            {
                "name": "High-Speed Website & Booking Redesign",
                "category": "service",
                "url": "https://www.akainnovations.com/services",
                "target_audience": "Clinics, doctors, healthcare practices",
                "summary": "Fast mobile-first websites with direct appointment booking and WhatsApp CTA.",
                "key_features": ["Core Web Vitals optimization", "WhatsApp booking CTA"],
                "benefits": ["Faster mobile load times", "More direct patient enquiries"],
                "ideal_pain_points": ["slow mobile LCP", "missing appointment CTA"],
            },
        ],
    }

    school_match = match_best_offering(profile, business_name="City Public School", specialty="school")
    assert school_match is not None and "SkoolConnect" in school_match["name"]

    clinic_match = match_best_offering(
        profile,
        business_name="Skin Care Clinic",
        specialty="dermatology",
        audit_findings=[{"category": "performance", "title": "Slow mobile LCP", "description": "12.9s"}],
    )
    assert clinic_match is not None and "Website" in clinic_match["name"]

    # Cross-industry guard: NEVER pitch SkoolConnect/School ERP to a pharmacy
    pharmacy_match = match_best_offering(
        {
            "offerings": [
                {
                    "name": "Agentic School ERP",
                    "target_audience": "School Administrators, Principals",
                    "summary": "School ERP with portal and workflows",
                }
            ]
        },
        business_name="Verlex Pharmacy",
        specialty="public_medicine_catalog",
        campaign_service_offering="Public Medicine Catalog, Price Transparency & Pharmacist Profile Website",
    )
    assert pharmacy_match is None

    draft = generate_outreach_draft(
        business_name="City Public School",
        specialty="school",
        city="Lucknow",
        service_offering="School ERP",
        company_profile=profile,
        matched_offering=school_match,
        audit_metrics={"overall_score": 48.0, "lcp_ms": 8200, "performance_score": 41.0},
        audit_findings=[{"title": "No online admission form", "evidence": {"observed": "Contact page only lists a phone number"}}],
        booking_url="https://cal.com/aka/demo",
    )
    assert "SkoolConnect" in draft["email_body"]
    assert "8.2s" in draft["email_body"]
    assert "No online admission form" in draft["email_body"]
    assert "https://cal.com/aka/demo" in draft["email_body"]
    assert "unsubscribe" in draft["email_body"].lower()


def test_company_profile_api_and_approval_redraft_uses_profile_and_findings():
    with TestClient(app) as c:
        h = _login(c)
        profile_payload = {
            "company_name": "DemoTech Labs",
            "website_url": "https://demotech.example",
            "tagline": "Smart software for schools and SMBs",
            "overview": "We build custom web platforms and school ERP suites.",
            "industries_served": ["Education", "Retail"],
            "differentiators": ["Fast onboarding"],
            "proof_points": [],
            "offerings": [
                {
                    "name": "CampusOS ERP",
                    "category": "product",
                    "url": "https://demotech.example/campusos",
                    "target_audience": "Schools and colleges",
                    "summary": "Unified fee, attendance, and parent app suite.",
                    "key_features": ["Online fee collection", "Parent mobile app"],
                    "benefits": ["Reduces admin overhead"],
                    "ideal_pain_points": ["manual spreadsheets"],
                }
            ],
        }
        put_r = c.put("/api/v1/settings/company-profile", headers=h, json=profile_payload)
        assert put_r.status_code == 200, put_r.text
        get_r = c.get("/api/v1/settings/company-profile", headers=h)
        assert get_r.status_code == 200
        assert get_r.json()["data"]["company_name"] == "DemoTech Labs"

        with SessionLocal() as db:
            save_company_profile(db, profile_payload, actor_email="test")
            lead = Lead(
                business_name="Sunrise Academy",
                normalized_name="sunrise academy",
                specialty="school",
                city="Lucknow",
                email="principal@sunrise-academy.example",
                website_url="https://sunrise-academy.example",
                status="ready_for_review",
            )
            db.add(lead)
            db.flush()
            audit = WebsiteAudit(
                lead_id=lead.id,
                target_url="https://sunrise-academy.example",
                status="completed",
                overall_score=52.0,
                has_ssl=False,
                page_metadata={"pagespeed": {"performance_score": 44.0, "lcp_ms": 7600}},
                recommended_service="School Website & ERP",
                summary="Slow site without HTTPS",
            )
            db.add(audit)
            db.flush()
            db.add(AuditFinding(
                audit_id=audit.id,
                category="technical",
                severity="high",
                title="Missing HTTPS/SSL certificate",
                description="Visitors see Not Secure warning.",
                page_url="https://sunrise-academy.example",
                evidence={"observed": "HTTP only"},
            ))
            appr = Approval(
                lead_id=lead.id,
                recipient_email=lead.email,
                subject="Generic old subject",
                body="Generic old body with unsubscribe",
                content_hash="oldhash",
                status="pending",
            )
            db.add(appr)
            db.commit()
            appr_id = str(appr.id)

        rd = c.post(f"/api/v1/approvals/{appr_id}/redraft", headers=h)
        assert rd.status_code == 200, rd.text
        data = rd.json()["data"]
        assert "CampusOS" in data["body"] or "CampusOS" in data["matched_offering"]
        assert "/r/" in data["body"]
        assert "[Your Name]" not in data["body"]
        assert "[Your Position]" not in data["body"]
        assert "[Recipient" not in data["body"]
        assert "DemoTech Labs" in data["body"]
        assert "unsubscribe" in data["body"].lower()
        assert data["content_hash"] != "oldhash"


def test_sanitize_outreach_body_strips_all_placeholders_and_keeps_company_only():
    from ai.services.personalization import sanitize_outreach_body

    dirty = (
        "Dear [Recipient's Name],\n\n"
        "I hope this message finds you well. We reviewed your site.\n\n"
        "Best regards,\n\n"
        "[Your Name]\n"
        "[Your Position]\n"
        "AKA Innovations\n"
        "[Your Contact Information]\n"
    )
    cleaned = sanitize_outreach_body(
        dirty,
        business_name="Dr Asma Skin Clinic",
        company_name="AKA Innovations",
        company_url="https://www.akainnovations.com",
        audit_report_url="https://admin.akainnovations.com/r/sampletoken123",
    )
    assert cleaned.startswith("Hello Team Dr Asma Skin Clinic,")
    assert "[" not in cleaned and "]" not in cleaned
    assert "hope this message finds you well" not in cleaned.lower()
    assert "https://admin.akainnovations.com/r/sampletoken123" in cleaned
    assert "Best regards,\nAKA Innovations\nhttps://www.akainnovations.com" in cleaned
    assert "unsubscribe" in cleaned.lower()
