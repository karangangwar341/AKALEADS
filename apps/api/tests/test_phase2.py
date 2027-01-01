from __future__ import annotations

import json
import os
import tempfile
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

_tmp = tempfile.NamedTemporaryFile(suffix="_phase2.db", delete=False)
_tmp.close()
os.environ.setdefault("DATABASE_URL", f"sqlite:///{_tmp.name}")
os.environ.setdefault("AUTO_SEED", "true")

from ai.model_gateway.gateway import ModelGateway  # noqa: E402
from ai.model_gateway.pricing import estimate_cost_inr  # noqa: E402
from config import get_settings  # noqa: E402
from integrations.crawling.auditor import (  # noqa: E402
    _fetch_html_safe,
    run_website_audit,
    select_priority_internal_links,
)
from integrations.crawling.pagespeed import fetch_pagespeed_metrics, parse_pagespeed_response  # noqa: E402
from integrations.crawling.report import render_audit_html_report  # noqa: E402
from integrations.crawling.ssrf import UnsafeURLError  # noqa: E402
from main import app  # noqa: E402


def _auth_headers(client: TestClient) -> dict[str, str]:
    s = get_settings()
    r = client.post("/api/v1/auth/login", json={"email": s.seed_admin_email, "password": s.seed_admin_password})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['data']['access_token']}"}


def test_select_priority_internal_links_filters_and_ranks():
    html = """
    <html><body>
      <a href="/privacy">Privacy</a>
      <a href="/treatments/laser#top">Laser Treatments</a>
      <a href="/treatments/laser">Laser Dup</a>
      <a href="/book-appointment">Book Appointment</a>
      <a href="https://external.example/services">External</a>
      <a href="/brochure.pdf">PDF</a>
      <a href="mailto:test@example.com">Mail</a>
    </body></html>
    """
    links = select_priority_internal_links("https://clinic.example/", html, max_extra=2)
    assert len(links) == 2
    assert "https://clinic.example/book-appointment" in links
    assert "https://clinic.example/treatments/laser" in links
    assert all("external.example" not in lnk and not lnk.endswith(".pdf") for lnk in links)


async def test_fetch_html_safe_blocks_ssrf_redirect():
    fake_resp = MagicMock()
    fake_resp.is_redirect = True
    fake_resp.headers = {"location": "http://127.0.0.1:8000/internal"}
    fake_resp.url = "https://clinic.example/"

    client = MagicMock()
    client.get = AsyncMock(return_value=fake_resp)

    with patch("integrations.crawling.auditor.validate_safe_url") as mock_val:
        def _check(u: str) -> str:
            if "127.0.0.1" in u:
                raise UnsafeURLError("Blocked loopback")
            return u
        mock_val.side_effect = _check
        with pytest.raises(UnsafeURLError):
            await _fetch_html_safe(client, "https://clinic.example/", 100_000)


async def test_multi_page_audit_with_pagespeed_mock():
    home_html = (
        "<html><head><title>Clinic Home Page</title><meta name='viewport' content='width=device-width'></head>"
        "<body><h1>Care Clinic</h1><a href='/services'>Our Services</a></body></html>"
    )
    svc_html = (
        "<html><head><title>Services</title></head>"
        "<body><p>Treatments listed here</p></body></html>"
    )

    async def _fake_fetch(client, raw_url, max_bytes):
        if raw_url.endswith("/services"):
            return "https://clinic.example/services", 200, svc_html
        return "https://clinic.example/", 200, home_html

    fake_psi = parse_pagespeed_response({
        "lighthouseResult": {
            "categories": {"performance": {"score": 0.62}, "seo": {"score": 0.85}, "accessibility": {"score": 0.9}},
            "audits": {
                "largest-contentful-paint": {"numericValue": 4300},
                "cumulative-layout-shift": {"numericValue": 0.08},
                "interaction-to-next-paint": {"numericValue": 180},
            },
        }
    })

    with (
        patch("integrations.crawling.auditor.validate_safe_url", side_effect=lambda u: u),
        patch("integrations.crawling.auditor._fetch_html_safe", side_effect=_fake_fetch),
        patch("integrations.crawling.auditor.fetch_pagespeed_metrics", new=AsyncMock(return_value=fake_psi)),
    ):
        result = await run_website_audit(
            "https://clinic.example/",
            max_pages=3,
            pagespeed_api_key="test-key",
            use_browser_fallback=False,
        )

    assert result.status == "completed"
    assert result.pages_crawled == 2
    assert result.category_scores["performance"] == 62.0
    assert result.page_metadata["pagespeed"]["lcp_ms"] == 4300
    assert any(f.category == "performance" and f.severity == "high" for f in result.findings)


async def test_pagespeed_skips_when_unconfigured():
    res = await fetch_pagespeed_metrics("https://clinic.example", api_key="")
    assert res.status == "skipped"


def test_model_gateway_gemini_and_groq_and_pricing():
    assert estimate_cost_inr("deterministic-v1", 1000, 500) == 0.0
    assert estimate_cost_inr("gemini-2.0-flash", 1000, 1000) > 0

    structured_json = json.dumps({
        "summary": "Gomti Clinic is a dermatology practice in Lucknow with clear website modernization needs.",
        "recommended_service": "Healthcare Website Redesign",
        "key_opportunities": ["Add appointment booking CTA", "Add mobile viewport meta tag"],
    })

    gw_openai = ModelGateway(default_provider="openai", api_keys={"openai": "fake-key"}, openai_model="gpt-4o-mini")
    with patch.object(gw_openai, "_call_openai_compat", return_value=(structured_json, 220, 90, "gpt-4o-mini")):
        out_oai = gw_openai.summarize_prospect("Gomti Clinic", "dermatology", "Lucknow", 58.0, ["Missing viewport"])
    assert out_oai.provider == "openai"
    assert out_oai.model == "gpt-4o-mini"
    assert out_oai.fallback_used is False
    assert out_oai.estimated_cost_inr > 0

    gw_gemini = ModelGateway(default_provider="gemini", api_keys={"gemini": "fake-key"})
    with patch.object(gw_gemini, "_call_gemini", return_value=(structured_json, 200, 80, "gemini-2.0-flash")):
        out = gw_gemini.summarize_prospect("Gomti Clinic", "dermatology", "Lucknow", 58.0, ["Missing viewport"])
    assert out.provider == "gemini"
    assert out.fallback_used is False
    assert out.estimated_cost_inr > 0
    assert out.structured["recommended_service"] == "Healthcare Website Redesign"

    gw_groq = ModelGateway(default_provider="groq", api_keys={"groq": "fake-key"})
    with patch.object(gw_groq, "_call_openai_compat", return_value=(structured_json, 180, 75, "llama-3.3-70b-versatile")):
        out2 = gw_groq.summarize_prospect("Gomti Clinic", "dermatology", "Lucknow", 58.0)
    assert out2.provider == "groq"
    assert out2.fallback_used is False

    # Invalid JSON falls back safely when allow_local_fallback=True
    with patch.object(gw_groq, "_call_openai_compat", return_value=("not json at all", 100, 10, "llama-3.3-70b-versatile")):
        fb = gw_groq.summarize_prospect("Gomti Clinic", "dermatology", "Lucknow", 58.0, allow_local_fallback=True)
    assert fb.provider == "local"
    assert fb.fallback_used is True

    # Missing key with fallback disabled raises explicitly
    gw_missing = ModelGateway(default_provider="openrouter", api_keys={})
    with pytest.raises(RuntimeError):
        gw_missing.summarize_prospect("Gomti Clinic", "dermatology", "Lucknow", 58.0, allow_local_fallback=False)


def test_audit_report_escapes_untrusted_html():
    html = render_audit_html_report({
        "business_name": "Evil <script>alert(1)</script> Clinic",
        "target_url": "https://clinic.example",
        "status": "completed",
        "overall_score": 55.0,
        "pages_crawled": 2,
        "has_ssl": True,
        "recommended_service": "Redesign",
        "summary": "<b>Injected</b>",
        "category_scores": {"seo": 50},
        "findings": [{
            "category": "seo",
            "severity": "high",
            "title": "<img src=x onerror=alert(1)>",
            "description": "Test desc",
            "page_url": "https://clinic.example/",
            "evidence": {"observed": "<script>xss()</script>"},
            "confidence": 0.9,
        }],
    })
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert "&lt;img src=x onerror=alert(1)&gt;" in html


def test_phase2_api_endpoints():
    with TestClient(app) as c:
        assert c.get("/api/v1/ai/providers").status_code == 401
        headers = _auth_headers(c)

        ai = c.get("/api/v1/ai/providers", headers=headers)
        assert ai.status_code == 200
        names = {p["provider"] for p in ai.json()["data"]["providers"]}
        assert {"local", "openai", "gemini", "groq", "openrouter"}.issubset(names)

        # Audit report endpoint (404 on unknown, 200 HTML on seeded audit)
        assert c.get(f"/api/v1/audits/{uuid4()}/report", headers=headers).status_code == 404
        audits = c.get("/api/v1/audits", headers=headers).json()["data"]
        assert len(audits) >= 1
        rep = c.get(f"/api/v1/audits/{audits[0]['id']}/report", headers=headers)
        assert rep.status_code == 200
        assert "text/html" in rep.headers["content-type"]
        assert "Website Audit Report" in rep.text
