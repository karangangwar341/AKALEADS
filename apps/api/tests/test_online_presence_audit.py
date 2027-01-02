from __future__ import annotations

from unittest.mock import patch

from ai.services.personalization import generate_outreach_draft
from integrations.crawling.online_presence import (
    extract_google_maps_signal,
    extract_social_links_from_html,
    run_online_presence_audit,
    summarize_online_presence_for_prompt,
)


def test_extract_social_links_skips_share_buttons():
    html = """
    <html><body>
      <a href="https://www.facebook.com/sharer/sharer.php?u=https://x.com">Share</a>
      <a href="https://twitter.com/intent/tweet?text=hi">Tweet</a>
      <a href="https://www.instagram.com/sadgurumedicals/">Instagram</a>
      <a href="https://www.facebook.com/sadgurumedicals">Facebook</a>
      <a href="https://www.linkedin.com/company/sadguru-medicals">LinkedIn</a>
    </body></html>
    """
    links = extract_social_links_from_html(html)
    platforms = [l["platform"] for l in links]
    assert platforms == ["Instagram", "Facebook", "LinkedIn"]


def test_extract_google_maps_signal_never_fabricates():
    assert extract_google_maps_signal([])["status"] == "not_available"
    assert extract_google_maps_signal([{"provider": "openstreetmap", "raw_reference": {}}])["status"] == "not_available"

    gbp = extract_google_maps_signal([
        {"provider": "apify", "source_url": "https://maps.google.com/?cid=1", "raw_reference": {"rating": 3.7, "reviews_count": 12}}
    ])
    assert gbp["status"] == "available"
    assert gbp["rating"] == 3.7
    assert gbp["reviews_count"] == 12


def test_online_presence_audit_detects_full_digital_gaps_without_leaking_pii():
    fake_search = [
        {"title": "Shakun Medical Store Lucknow - Justdial", "url": "https://www.justdial.com/lucknow/shakun-medical", "snippet": "..."},
        {"title": "Shakun Medical Store on Practo", "url": "https://www.practo.com/lucknow/shakun-medical", "snippet": "..."},
    ]
    with patch("integrations.crawling.online_presence.search_web", return_value=fake_search):
        op, findings = run_online_presence_audit(
            business_name="Shakun Medical Store",
            city="Lucknow",
            specialty="pharmacy",
            website_url="https://shakunsales.com",
            website_html="<html><body><h1>Shakun Medical</h1></body></html>",
            business_email="private-owner@gmail.com",
            lead_sources=[{"provider": "apify", "raw_reference": {"rating": 3.6, "reviews_count": 9}}],
            enable_web_search=True,
            enable_dns_check=False,
        )

    assert op["score"] is not None and op["score"] < 70
    assert op["search_visibility"]["official_site_rank"] is None
    assert op["search_visibility"]["directory_outranks_site"] is True
    assert op["email_domain_trust"]["uses_free_webmail"] is True
    assert [d["platform"] for d in op["directory_listings"]] == ["Justdial", "Practo"]
    assert op["google_business"]["rating"] == 3.6

    # Ensure raw PII email is NEVER leaked into public findings or metadata
    joined = str(op) + str(findings)
    assert "private-owner@gmail.com" not in joined

    titles = [f["title"] for f in findings]
    assert any("missing from top brand search" in t.lower() for t in titles)
    assert any("free webmail" in t.lower() for t in titles)
    assert any("no official social media" in t.lower() for t in titles)
    assert any("google maps" in t.lower() for t in titles)

    prompt_txt = summarize_online_presence_for_prompt(op)
    assert "Justdial" in prompt_txt
    assert "3.6" in prompt_txt
    assert "private-owner@gmail.com" not in prompt_txt


def test_outreach_draft_prioritizes_online_presence_and_campaign_gaps():
    findings = [
        {"category": "online_presence", "severity": "high", "title": "Official website missing from top brand search results", "description": "Directories outrank site"},
        {"category": "online_presence", "severity": "medium", "title": "Uses free webmail account instead of a branded business email", "description": "Uses Gmail"},
        {"category": "seo", "severity": "low", "title": "Incomplete Open Graph social preview tags", "description": "Minor nit"},
    ]
    draft = generate_outreach_draft(
        business_name="Shakun Medical Store",
        specialty="pharmacy",
        city="Lucknow",
        service_offering="Public Medicine Catalog & Compliance Website",
        audit_findings=findings,
        campaign_checks=[
            {"key": "drug_license_compliance", "label": "Drug license / regulatory disclosure", "status": "missing", "severity": "high", "recommendation": "Add a drug license disclosure section."}
        ],
        online_presence={"score": 38.5},
        audit_metrics={"overall_score": 55.0},
        audit_report_url="https://admin.akainnovations.com/r/shakun-medical-store-abc123def45678",
    )
    body = draft["email_body"]
    assert "website and online presence" in body.lower()
    assert "drug license" in body.lower()
    assert "missing from top brand search" in body.lower()
    assert "open graph" not in body.lower()
    assert "https://admin.akainnovations.com/r/shakun-medical-store-abc123def45678" in body
