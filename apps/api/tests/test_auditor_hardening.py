from __future__ import annotations

from unittest.mock import AsyncMock, patch

from integrations.crawling.auditor import analyze_html_document, run_website_audit
from integrations.crawling.pagespeed import parse_pagespeed_response


def test_bot_challenge_returns_blocked_with_no_fake_seo_findings():
    html = (
        "<html><head><title>Just a moment...</title></head>"
        "<body><h1>Checking your browser before accessing</h1><p>cloudflare</p></body></html>"
    )
    res = analyze_html_document("https://eyeqindia.com/", html, 403, True)
    assert res.status == "blocked"
    assert res.overall_score == 0.0
    assert len(res.findings) == 1
    assert res.findings[0].severity == "info"
    assert "bot/waf" in res.findings[0].title.lower()


def test_placeholder_launching_soon_scores_low_as_new_website_lead():
    html = (
        "<html><head><meta name='viewport' content='width=device-width'><title>globemedicare.in</title>"
        "<meta name='generator' content='Starfield Technologies'></head>"
        "<body><h1>Launching Soon</h1><p>Stay tuned for our new site.</p></body></html>"
    )
    res = analyze_html_document("https://globemedicare.in/", html, 200, True)
    assert res.status == "completed"
    assert res.overall_score <= 25.0
    assert res.page_metadata.get("is_placeholder") is True
    assert "New Website" in res.recommended_service
    assert any("placeholder" in f.title.lower() for f in res.findings)


def test_whatsapp_cta_and_industry_agnostic_copy():
    html = (
        "<html><head><meta name='viewport' content='width=device-width'>"
        "<title>Sunrise Public School Lucknow</title>"
        "<meta name='description' content='CBSE affiliated senior secondary school in Lucknow.'>"
        "<link rel='canonical' href='https://sunrise.example/'>"
        "<meta property='og:title' content='Sunrise Public School'>"
        "<meta property='og:image' content='https://sunrise.example/og.jpg'>"
        "<script type='application/ld+json'>{\"@type\":\"School\"}</script>"
        "</head><body><h1>Sunrise Public School</h1>"
        "<a href='/admissions'>Admissions</a>"
        "<a href='https://wa.me/919839000111'>Chat on WhatsApp</a>"
        "<p>CBSE accredited school established since 2005.</p>"
        "</body></html>"
    )
    res = analyze_html_document("https://sunrise.example/", html, 200, True)
    assert res.status == "completed"
    assert res.page_metadata["has_whatsapp_cta"] is True
    assert res.category_scores["conversion"] == 100.0
    assert res.category_scores["trust"] == 100.0
    assert "patient" not in res.summary.lower()
    assert "clinic" not in res.recommended_service.lower()


async def test_lighthouse_seo_and_a11y_blended_and_subpage_scored():
    home_html = (
        "<html><head><meta name='viewport' content='width=device-width'>"
        "<title>Demo Business Official Site</title>"
        "<meta name='description' content='Demo description for testing SEO and accessibility blending.'>"
        "<link rel='canonical' href='https://demo.example/'>"
        "</head><body><h1>Demo Business</h1><a href='/services'>Services</a>"
        "<a href='https://wa.me/919839000111'>Enquire</a></body></html>"
    )
    sub_html = "<html><head><title>Sub</title></head><body><p>Missing desc and viewport and h1</p></body></html>"

    async def _fake_fetch(client, raw_url, max_bytes):
        if raw_url.endswith("/services"):
            return "https://demo.example/services", 200, sub_html
        return "https://demo.example/", 200, home_html

    fake_psi = parse_pagespeed_response({
        "lighthouseResult": {
            "categories": {"performance": {"score": 0.64}, "seo": {"score": 1.0}, "accessibility": {"score": 0.86}},
            "audits": {
                "largest-contentful-paint": {"numericValue": 15000},
                "cumulative-layout-shift": {"numericValue": 0.02},
                "interaction-to-next-paint": {"numericValue": 70},
            },
        }
    })

    with (
        patch("integrations.crawling.auditor.validate_safe_url", side_effect=lambda u: u),
        patch("integrations.crawling.auditor._fetch_html_safe", side_effect=_fake_fetch),
        patch("integrations.crawling.auditor.fetch_pagespeed_metrics", new=AsyncMock(return_value=fake_psi)),
    ):
        res = await run_website_audit("https://demo.example/", max_pages=2, pagespeed_api_key="k", use_browser_fallback=False)

    assert res.category_scores["performance"] == 64.0
    assert res.category_scores["accessibility"] < 100.0
    assert res.page_metadata["pagespeed"]["accessibility_score"] == 86.0
    assert res.page_metadata["pagespeed"]["seo_score"] == 100.0
    assert any("Low mobile Lighthouse Performance" in f.title for f in res.findings)
    assert any("Slow Largest Contentful Paint" in f.title for f in res.findings)
    assert any(f.evidence.get("scope") == "subpage HTML" for f in res.findings)
    assert res.recommended_service == "Performance & Mobile Speed Optimization"


def test_weighted_scoring_and_finding_grouping():
    from integrations.crawling.auditor import (
        AuditFindingData,
        _dedupe_findings,
        compute_weighted_overall_score,
        pick_recommended_service,
    )

    scores = {
        "technical": 90.0,
        "seo": 88.0,
        "mobile": 100.0,
        "conversion": 100.0,
        "content": 100.0,
        "accessibility": 93.0,
        "trust": 100.0,
        "performance": 54.0,
    }
    weighted = compute_weighted_overall_score(scores)
    # Must weigh performance meaningfully lower than naive equal average (90.6)
    assert weighted < 86.0
    assert pick_recommended_service(weighted, psi_performance_score=54.0, psi_lcp_ms=12976.0) == "Performance & Mobile Speed Optimization"

    grouped = _dedupe_findings([
        AuditFindingData("technical", "low", "Heavy page payload (200 KB HTML, 30 scripts)", "d", "https://a.example/", {"observed": "200 KB", "scope": "homepage HTML"}),
        AuditFindingData("technical", "medium", "Heavy page payload (400 KB HTML, 40 scripts)", "d", "https://a.example/services", {"observed": "400 KB", "scope": "subpage HTML"}),
        AuditFindingData("seo", "low", "Page title is long (72 chars)", "d", "https://a.example/", {"observed": "72", "scope": "homepage HTML"}),
        AuditFindingData("seo", "low", "Page title is long (76 chars)", "d", "https://a.example/about", {"observed": "76", "scope": "subpage HTML"}),
    ])
    assert len(grouped) == 2
    assert grouped[0].severity == "medium"
    assert "+1 other page(s)" in grouped[0].evidence["observed"]
    assert "+1 other page(s)" in grouped[1].evidence["observed"]


async def test_pagespeed_timeout_logs_clear_error():
    import httpx
    from integrations.crawling.pagespeed import fetch_pagespeed_metrics

    with patch("httpx.AsyncClient.get", new=AsyncMock(side_effect=httpx.ReadTimeout(""))):
        res = await fetch_pagespeed_metrics("https://slow.example/", api_key="k", timeout_seconds=1)
    assert res.status == "failed"
    assert "ReadTimeout" in (res.error_message or "")
