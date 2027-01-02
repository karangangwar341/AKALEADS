from __future__ import annotations

import asyncio

from ai.services.personalization import generate_outreach_draft, sanitize_outreach_body
from integrations.crawling.auditor import run_website_audit
from integrations.crawling.campaign_checks import (
    build_campaign_checklist,
    compute_campaign_fit_score,
    evaluate_campaign_checklist,
    extract_searchable_text_and_hrefs,
    is_social_or_directory_url,
)


PHARMACY_CAMPAIGN = {
    "name": "Lucknow Medical Stores — Medicine Catalog & Pharmacist Portal",
    "service_offering": "Public Medicine Catalog, Price Transparency & Pharmacist Profile Website",
    "description": "Outreach to independent medical stores, pharmacies, and chemists in Lucknow offering a public website displaying available medicines, buying/selling price transparency, and pharmacist credentials.",
    "target_industry": "healthcare",
    "specialties": ["pharmacy"],
    "qualification_criteria": {"min_opportunity_score": 50},
}


def test_pharmacy_checklist_detects_missing_and_found_items():
    checklist = build_campaign_checklist(PHARMACY_CAMPAIGN)
    keys = [c["key"] for c in checklist]
    assert "medicine_catalog" in keys
    assert "price_transparency" in keys
    assert "pharmacist_credentials" in keys
    assert "drug_license_compliance" in keys

    generic_html = "<html><body><h1>Welcome to City Store</h1><p>Best service in Lucknow.</p></body></html>"
    text, hrefs = extract_searchable_text_and_hrefs(generic_html)
    checks, missing = evaluate_campaign_checklist(
        checklist, combined_text=text, combined_hrefs=hrefs, homepage_url="https://example.test", pages_checked=1
    )
    assert compute_campaign_fit_score(checks) == 0.0
    assert len(missing) == len(checklist)
    assert all(f["category"] == "campaign_fit" for f in missing)
    assert all("verify exact official guidelines" in f["description"].lower() for f in missing)

    rich_html = """
    <html><body>
      <h1>Jan Aushadhi Style Medical Store</h1>
      <p>Search our Medicine Catalog of tablets, syrups, and OTC products with MRP and Rate List (₹).</p>
      <p>Registered Pharmacist: Ramesh Verma, B.Pharm (Reg. No. UP-12345)</p>
      <p>Drug License No: DL-20-UP-9988 | GSTIN: 09AAAAA0000A1Z5</p>
      <a href="https://wa.me/919999999999">Upload Prescription on WhatsApp</a>
    </body></html>
    """
    r_text, r_hrefs = extract_searchable_text_and_hrefs(rich_html)
    r_checks, r_missing = evaluate_campaign_checklist(
        checklist, combined_text=r_text, combined_hrefs=r_hrefs, homepage_url="https://example.test", pages_checked=1
    )
    assert compute_campaign_fit_score(r_checks) == 100.0
    assert r_missing == []


def test_pharmacy_checklist_avoids_substring_false_positives():
    """'orders.', 'and pharmacy', and 'from pharmeasy' must NEVER trigger rs. / d pharm / m pharm."""
    checklist = build_campaign_checklist(PHARMACY_CAMPAIGN)
    tricky_html = (
        "<html><body>"
        "<h1>Trusted Doctors. Fast Orders. Years.</h1>"
        "<p>Quality medicines and pharmacy services from pharmeasy partners. Compliance assured.</p>"
        "</body></html>"
    )
    text, hrefs = extract_searchable_text_and_hrefs(tricky_html)
    checks, missing = evaluate_campaign_checklist(
        checklist, combined_text=text, combined_hrefs=hrefs, homepage_url="https://example.test", pages_checked=1
    )
    by_key = {c["key"]: c["status"] for c in checks}
    assert by_key["price_transparency"] == "missing"
    assert by_key["pharmacist_credentials"] == "missing"
    assert by_key["drug_license_compliance"] == "missing"
    assert by_key["medicine_catalog"] == "missing"
    assert len(missing) == len(checklist)


def test_school_and_custom_checklists_are_industry_agnostic():
    school_checks = build_campaign_checklist({
        "name": "Lucknow CBSE Schools",
        "service_offering": "School Website & Parent ERP",
        "description": "Outreach to schools needing admissions and mandatory public disclosure.",
        "specialties": ["school"],
    })
    school_keys = [c["key"] for c in school_checks]
    assert "mandatory_disclosure" in school_keys
    assert "fee_structure" in school_keys
    assert "online_admissions" in school_keys

    custom_checks = build_campaign_checklist({
        "name": "Custom Solar Campaign",
        "service_offering": "Solar Subsidy Portal",
        "qualification_criteria": {
            "audit_checklist": [
                {"label": "PM Surya Ghar subsidy calculator", "keywords": ["surya ghar", "subsidy calculator"], "severity": "high"}
            ]
        },
    })
    assert len(custom_checks) == 1
    assert custom_checks[0]["label"] == "PM Surya Ghar subsidy calculator"


def test_social_url_audit_flags_missing_standalone_site():
    assert is_social_or_directory_url("http://www.facebook.com/VerlexPharmacy") == "Facebook page"
    assert is_social_or_directory_url("https://www.instagram.com/someclinic") == "Instagram profile"
    assert is_social_or_directory_url("https://apollopharmacy.in") is None

    res = asyncio.run(
        run_website_audit("https://www.facebook.com/VerlexPharmacy", campaign_context=PHARMACY_CAMPAIGN)
    )
    assert res.status == "completed"
    assert res.page_metadata.get("is_social_only") is True
    assert res.page_metadata.get("social_platform") == "Facebook page"
    assert res.page_metadata.get("campaign_fit_score") == 0.0
    assert res.recommended_service == PHARMACY_CAMPAIGN["service_offering"]
    assert any("Facebook page" in f.title for f in res.findings)


def test_sanitize_strips_markdown_and_cleans_duplicate_city_greeting():
    dirty = (
        "Hello Team Apollo Pharmacy INDRA NAGAR LUCKNOW, Lucknow,\n\n"
        "**KEY FINDINGS OBSERVED:**\n"
        "- **Missing Medicine Catalog** not detected.\n\n"
        "Best regards,\n[Your Name]\nAKA Innovations"
    )
    clean = sanitize_outreach_body(
        dirty,
        business_name="Apollo Pharmacy INDRA NAGAR LUCKNOW, Lucknow",
        company_name="AKA Innovations",
        company_url="https://www.akainnovations.com",
        audit_report_url="https://admin.akainnovations.com/r/demo-token",
    )
    assert "**" not in clean
    assert "[Your Name]" not in clean
    assert "Hello Team Apollo Pharmacy INDRA NAGAR LUCKNOW," in clean
    assert "https://admin.akainnovations.com/r/demo-token" in clean
    assert "unsubscribe" in clean.lower()


def test_draft_prioritizes_campaign_fit_gaps_above_seo_nits():
    checks = [
        {"key": "medicine_catalog", "label": "Public medicine catalog / available stock list", "status": "missing", "severity": "high", "recommendation": "Publish a searchable medicine catalog."},
        {"key": "price_transparency", "label": "Medicine price / MRP transparency", "status": "missing", "severity": "high", "recommendation": "Display transparent MRP and price lists."},
        {"key": "pharmacist_credentials", "label": "Registered pharmacist name & credentials displayed", "status": "missing", "severity": "high", "recommendation": "Display registered pharmacist details."},
    ]
    seo_nits = [
        {"category": "seo", "severity": "low", "title": "Canonical link tag not present", "description": "Minor SEO nit"},
        {"category": "seo", "severity": "low", "title": "Incomplete Open Graph social preview tags", "description": "Minor OG nit"},
    ]
    draft = generate_outreach_draft(
        business_name="Apollo Pharmacy INDRA NAGAR LUCKNOW, Lucknow",
        specialty="pharmacy",
        city="Lucknow",
        service_offering=PHARMACY_CAMPAIGN["service_offering"],
        audit_findings=seo_nits,
        campaign_checks=checks,
        audit_metrics={"overall_score": 52.0, "has_ssl": True},
        company_profile={"company_name": "AKA Innovations", "website_url": "https://www.akainnovations.com"},
        audit_report_url="https://admin.akainnovations.com/r/demo-token",
    )
    body = draft["email_body"]
    assert "Hello Team Apollo Pharmacy INDRA NAGAR LUCKNOW," in body
    assert "**" not in body
    assert "medicine catalog" in body.lower()
    assert "price" in body.lower()
    assert "pharmacist" in body.lower()
    assert "canonical link" not in body.lower()
    assert "https://admin.akainnovations.com/r/demo-token" in body
    assert "unsubscribe" in body.lower()
