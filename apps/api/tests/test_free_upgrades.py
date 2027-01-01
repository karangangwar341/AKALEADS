from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "apps" / "api" / "src"))

from ai.graphs.discovery_graph import get_discovery_graph_topology, run_discovery_orchestrator
from database.models import Lead
from database.session import SessionLocal
from integrations.business_data.apify import ApifyGoogleMapsProvider
from integrations.business_data.base import BusinessRecord
from integrations.business_data.exa import ExaSearchProvider
from integrations.business_data.openstreetmap import _parse_overpass_elements
from integrations.crawling.auditor import _looks_like_js_shell, run_website_audit
from integrations.crawling.crawl4ai_crawler import BrowserCrawlResult, crawl_with_crawl4ai
from integrations.crawling.ssrf import UnsafeURLError
from integrations.search.duckduckgo import find_official_website
from main import app


def _login_headers(client: TestClient) -> dict[str, str]:
    r = client.post(
        "/api/v1/auth/login",
        json={"email": "admin@akainnovations.in", "password": "AdminChangeMe123!"},
    )
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['data']['access_token']}"}


def test_looks_like_js_shell_detection():
    spa_html = '<html><body><div id="root"></div><script src="/bundle.js"></script></body></html>'
    assert _looks_like_js_shell(spa_html) is True

    rich_html = "<html><body><h1>Best Dermatology Clinic in Lucknow</h1><p>" + ("Experienced skin care doctors offering consultations and appointments. " * 10) + "</p></body></html>"
    assert _looks_like_js_shell(rich_html) is False


def test_crawl4ai_blocks_ssrf_before_browser_launch():
    with pytest.raises(UnsafeURLError):
        asyncio.run(crawl_with_crawl4ai("http://169.254.169.254/latest/meta-data/"))
    with pytest.raises(UnsafeURLError):
        asyncio.run(crawl_with_crawl4ai("http://127.0.0.1:8000/api/v1/health/live"))


def test_run_website_audit_falls_back_to_crawl4ai_for_js_shell():
    spa_html = '<html><body><div id="__next"></div></body></html>'
    rendered_html = (
        '<html><head><title>Glow Skin Clinic Lucknow</title>'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<meta name="description" content="Dermatology clinic in Lucknow"></head>'
        '<body><h1>Glow Skin Clinic</h1><a href="/book">Book Appointment</a>'
        '<a href="mailto:care@glowskin.in">Email</a>'
        '<p>MBBS MD Dermatology 12 years experience in Lucknow.</p></body></html>'
    )
    fake_render = BrowserCrawlResult(
        final_url="https://glowskin.in/",
        http_status=200,
        html=rendered_html,
        markdown_excerpt="Glow Skin Clinic Lucknow Book Appointment MBBS MD",
    )
    with patch("integrations.crawling.auditor.validate_safe_url", side_effect=lambda u: u), \
         patch("integrations.crawling.auditor._fetch_html_safe", new=AsyncMock(return_value=("https://glowskin.in/", 200, spa_html))), \
         patch("integrations.crawling.auditor.crawl_with_crawl4ai", new=AsyncMock(return_value=fake_render)) as mock_b, \
         patch("integrations.crawling.auditor.fetch_pagespeed_metrics", new=AsyncMock(return_value=type("PSI", (), {"status": "skipped", "error_message": "no key"})())):
        res = asyncio.run(run_website_audit("https://glowskin.in", max_pages=1, use_browser_fallback=True))
        mock_b.assert_awaited_once()
        assert res.page_metadata["crawler_engine"] == "crawl4ai"
        assert "care@glowskin.in" in res.page_metadata["extracted_emails"]
        assert "Glow Skin Clinic" in res.page_metadata["markdown_excerpt"]


def test_duckduckgo_filters_aggregators():
    fake_results = [
        {"title": "Practo Profile", "url": "https://www.practo.com/lucknow/clinic/glow", "snippet": "..."},
        {"title": "Justdial Listing", "url": "https://www.justdial.com/Lucknow/Glow", "snippet": "..."},
        {"title": "Glow Skin Clinic Official", "url": "https://glowskinlucknow.in/about", "snippet": "..."},
    ]
    with patch("integrations.search.duckduckgo.search_web", return_value=fake_results):
        site = find_official_website("Glow Skin Clinic", "Lucknow", "dermatology")
        assert site == "https://glowskinlucknow.in"


def test_overpass_parser_sorts_and_normalizes():
    elements = [
        {"type": "node", "id": 101, "tags": {"name": "City Clinic", "amenity": "clinic"}},
        {
            "type": "node",
            "id": 102,
            "tags": {
                "name": "Apex Dermatology Clinic",
                "amenity": "clinic",
                "healthcare:speciality": "dermatology",
                "website": "https://apexderm.in",
                "phone": "+91 9839000001",
                "addr:city": "Lucknow",
            },
        },
    ]
    recs = _parse_overpass_elements(elements, "Lucknow", "dermatology", limit=10)
    assert len(recs) == 2
    assert recs[0].business_name == "Apex Dermatology Clinic"
    assert recs[0].website_url == "https://apexderm.in"
    assert recs[0].raw_reference["source_api"] == "overpass"


def test_exa_and_apify_adapters_normalize_records():
    exa_payload = {
        "results": [
            {"id": "1", "title": "Practo Listing", "url": "https://practo.com/x"},
            {"id": "2", "title": "Radiant Dental Care | Lucknow", "url": "https://radiantdental.in/home", "score": 0.91, "text": "Dental implants"},
        ]
    }
    apify_payload = [
        {
            "placeId": "ChIJ_123",
            "title": "Lucknow Ortho Centre",
            "categoryName": "Orthopedic clinic",
            "city": "Lucknow",
            "phoneUnformatted": "+919839111222",
            "emails": ["info@lucknowortho.in"],
            "website": "https://lucknowortho.in",
            "totalScore": 4.7,
            "reviewsCount": 140,
        }
    ]

    class _FakeResp:
        def __init__(self, data):
            self._data = data
        def raise_for_status(self):
            return None
        def json(self):
            return self._data

    class _FakeClient:
        def __init__(self, data):
            self._data = data
        async def __aenter__(self):
            return self
        async def __aexit__(self, *args):
            return None
        async def post(self, *args, **kwargs):
            return _FakeResp(self._data)

    with patch("integrations.business_data.exa.httpx.AsyncClient", return_value=_FakeClient(exa_payload)):
        exa_recs = asyncio.run(ExaSearchProvider("test-key").search("dental clinic", "Lucknow", "dental", limit=5))
        assert len(exa_recs) == 1
        assert exa_recs[0].website_url == "https://radiantdental.in"

    with patch("integrations.business_data.apify.httpx.AsyncClient", return_value=_FakeClient(apify_payload)):
        apify_recs = asyncio.run(ApifyGoogleMapsProvider("test-key").search("ortho clinic", "Lucknow", "orthopedics", limit=5))
        assert len(apify_recs) == 1
        assert apify_recs[0].email == "info@lucknowortho.in"
        assert apify_recs[0].raw_reference["reviews_count"] == 140


def test_discovery_graph_triggers_ddgs_fallback_and_dedupes():
    topo = get_discovery_graph_topology()
    assert topo["engine"] == "langgraph"
    assert "fallback_ddgs_search" in topo["nodes"]

    def _fake_exec(pname, query, city, specialty, limit):
        if pname == "openstreetmap":
            return [BusinessRecord(provider="openstreetmap", external_id="1", business_name="Single Clinic", specialty=specialty, city=city, website_url="https://single.in")]
        if pname == "duckduckgo":
            return [
                BusinessRecord(provider="duckduckgo", external_id="d1", business_name="Single Clinic", specialty=specialty, city=city, website_url="https://single.in"),
                BusinessRecord(provider="duckduckgo", external_id="d2", business_name="Web Clinic Two", specialty=specialty, city=city, website_url="https://webclinic2.in"),
            ]
        return []

    with patch("ai.graphs.discovery_graph._execute_provider_search", side_effect=_fake_exec), \
         patch("ai.graphs.discovery_graph._select_active_providers", return_value=["openstreetmap"]), \
         patch("ai.graphs.discovery_graph.is_ddgs_available", return_value=True):
        out = run_discovery_orchestrator("Find dermatology clinics in Lucknow", requested_provider="auto", limit_per_query=6)
        assert out["fallback_triggered"] is True
        assert "duckduckgo" in out["providers_used"]
        names = [r["business_name"] for r in out["records"]]
        assert "Single Clinic" in names and "Web Clinic Two" in names
        assert names.count("Single Clinic") == 1


def test_leads_csv_export_neutralizes_formula_injection():
    with TestClient(app) as client:
        headers = _login_headers(client)
        with SessionLocal() as db:
            lead = Lead(
                business_name="=cmd|' /C calc'!A0 Clinic",
                normalized_name="cmd calc clinic",
                specialty="dental",
                city="Lucknow",
                email="safe@csvtest.in",
                status="discovered",
            )
            db.add(lead)
            db.commit()

        r = client.get("/api/v1/leads/export?city=Lucknow", headers=headers)
        assert r.status_code == 200, r.text
        assert "text/csv" in r.headers.get("content-type", "")
        text = r.text
        assert "'=cmd|" in text
        assert "safe@csvtest.in" in text


def test_agents_graph_exposes_both_langgraph_workflows():
    with TestClient(app) as client:
        headers = _login_headers(client)
        r = client.get("/api/v1/agents/graph", headers=headers)
        assert r.status_code == 200
        data = r.json()["data"]
        assert data["engine"] == "langgraph"
        sub_names = [s["graph_name"] for s in data.get("subgraphs", [])]
        assert "multi_provider_discovery_orchestrator" in sub_names
