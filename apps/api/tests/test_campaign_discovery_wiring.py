from __future__ import annotations

import os
import tempfile
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

_tmp_db = tempfile.NamedTemporaryFile(suffix="_campaign_wiring.db", delete=False)
_tmp_db.close()
os.environ.setdefault("DATABASE_URL", f"sqlite:///{_tmp_db.name}")
os.environ.setdefault("AUTO_SEED", "true")

from ai.model_gateway.gateway import ModelGateway  # noqa: E402
from ai.services.market_researcher import run_market_research_agent  # noqa: E402
from ai.services.personalization import generate_outreach_draft  # noqa: E402
from ai.services.scoring import calculate_opportunity_score  # noqa: E402
from config import get_settings  # noqa: E402
from database.models import Campaign, CampaignLead, Lead  # noqa: E402
from database.session import Base  # noqa: E402
from integrations.business_data.base import BusinessRecord  # noqa: E402
from main import app  # noqa: E402
from workers.tasks import _build_campaign_discovery_prompt, discover_for_campaign  # noqa: E402


def _auth_headers(client: TestClient) -> dict[str, str]:
    s = get_settings()
    r = client.post(
        "/api/v1/auth/login",
        json={"email": s.seed_admin_email, "password": s.seed_admin_password},
        headers={"X-Forwarded-For": f"10.99.{uuid4().int % 250}.{uuid4().int % 250}"},
    )
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['data']['access_token']}"}


def test_industry_agnostic_market_researcher_and_prompts():
    gw = ModelGateway(default_provider="local", api_keys={})

    school_res = run_market_research_agent("Find private CBSE schools in Lucknow", gateway=gw)
    assert "school" in school_res["plan"]["specialties"]
    assert any("school" in q.lower() for q in school_res["plan"]["search_queries"])
    assert "clinic" not in " ".join(school_res["plan"]["search_queries"]).lower()

    rest_res = run_market_research_agent("Find restaurants and cafes in Dehradun", gateway=gw)
    assert "restaurant" in rest_res["plan"]["specialties"]
    assert "Dehradun" in rest_res["plan"]["cities"]
    assert "clinic" not in " ".join(rest_res["plan"]["search_queries"]).lower()

    pharm_camp = Campaign(
        name="Lucknow Pharmacies",
        target_industry="healthcare",
        target_cities=["Lucknow"],
        specialties=["pharmacy"],
        service_offering="Medicine Catalog Website",
    )
    p_prompt, p_city, p_spec = _build_campaign_discovery_prompt(pharm_camp)
    assert "pharmacies and medical stores" in p_prompt.lower()
    assert "clinic" not in p_prompt.lower()
    assert p_city == "Lucknow"
    assert p_spec == "pharmacy"

    school_camp = Campaign(
        name="Lucknow Schools",
        target_industry="education",
        target_cities=["Lucknow"],
        specialties=["school"],
        service_offering="School ERP & Website",
    )
    s_prompt, _, _ = _build_campaign_discovery_prompt(school_camp)
    assert "school" in s_prompt.lower()
    assert "clinic" not in s_prompt.lower()

    draft = generate_outreach_draft(
        business_name="Sunrise Public School",
        specialty="school",
        city="Lucknow",
        service_offering="School Website & Fee Portal",
        has_website=False,
    )
    assert "patient" not in draft["email_body"].lower()
    assert "clinic" not in draft["email_body"].lower()
    assert "unsubscribe" in draft["email_body"].lower()

    score, breakdown = calculate_opportunity_score(specialty="school", city="Lucknow", website_url="", has_email=True, has_phone=True)
    assert score > 80
    assert "industry_relevance" in breakdown["factors"]


def test_discovery_assigns_new_and_duplicate_leads_to_campaign():
    fake_records = [
        BusinessRecord(
            provider="openstreetmap",
            external_id="osm-school-1",
            business_name="City Montessori Test School",
            business_type="school",
            specialty="school",
            city="Lucknow",
            website_url="https://cmstestschool.example.org",
            phone="+91-9839000991",
        ),
        BusinessRecord(
            provider="openstreetmap",
            external_id="osm-school-2",
            business_name="Greenfield Academy Test",
            business_type="school",
            specialty="school",
            city="Lucknow",
            phone="+91-9839000992",
        ),
    ]

    with TestClient(app) as client:
        headers = _auth_headers(client)

        c1 = client.post(
            "/api/v1/campaigns",
            headers=headers,
            json={
                "name": "Lucknow Schools Campaign A",
                "target_industry": "education",
                "target_cities": ["Lucknow"],
                "specialties": ["school"],
                "service_offering": "School Website & ERP",
                "daily_limit": 10,
                "budget_inr": 0,
            },
        )
        assert c1.status_code == 201, c1.text
        c1_id = c1.json()["data"]["id"]

        c2 = client.post(
            "/api/v1/campaigns",
            headers=headers,
            json={
                "name": "Lucknow Schools Campaign B",
                "target_industry": "education",
                "target_cities": ["Lucknow"],
                "specialties": ["school"],
                "service_offering": "Admission Portal",
                "daily_limit": 10,
                "budget_inr": 0,
            },
        )
        assert c2.status_code == 201, c2.text
        c2_id = c2.json()["data"]["id"]

        with patch("modules.leads_router.OpenStreetMapProvider.search", new=AsyncMock(return_value=fake_records)):
            # First discovery creates and assigns both leads to Campaign A
            d1 = client.post(
                "/api/v1/discovery/search",
                headers=headers,
                json={
                    "provider": "openstreetmap",
                    "query": "schools",
                    "location": "Lucknow",
                    "specialty": "school",
                    "limit": 5,
                    "campaign_id": c1_id,
                },
            )
            assert d1.status_code == 200, d1.text
            assert d1.json()["data"]["created_count"] == 2
            assert d1.json()["data"]["assigned_to_campaign"] == 2

            # Second discovery finds duplicates but still links them to Campaign B
            d2 = client.post(
                "/api/v1/discovery/search",
                headers=headers,
                json={
                    "provider": "openstreetmap",
                    "query": "schools",
                    "location": "Lucknow",
                    "specialty": "school",
                    "limit": 5,
                    "campaign_id": c2_id,
                },
            )
            assert d2.status_code == 200, d2.text
            assert d2.json()["data"]["created_count"] == 0
            assert d2.json()["data"]["duplicate_count"] == 2
            assert d2.json()["data"]["assigned_to_campaign"] == 2

        # Filter leads by campaign_id and verify campaign badges returned
        leads_c1 = client.get(f"/api/v1/leads?campaign_id={c1_id}", headers=headers)
        assert leads_c1.status_code == 200
        items = leads_c1.json()["data"]
        assert len(items) == 2
        lead_id = items[0]["id"]
        camp_ids = {c["id"] for c in items[0]["campaigns"]}
        assert {c1_id, c2_id}.issubset(camp_ids)

        # Remove lead from Campaign B and verify
        rm = client.delete(f"/api/v1/campaigns/{c2_id}/leads/{lead_id}", headers=headers)
        assert rm.status_code == 200, rm.text
        leads_c2 = client.get(f"/api/v1/leads?campaign_id={c2_id}", headers=headers)
        assert len(leads_c2.json()["data"]) == 1

        # Re-add lead manually to Campaign B
        re_add = client.post(f"/api/v1/campaigns/{c2_id}/leads", headers=headers, json={"lead_ids": [lead_id]})
        assert re_add.status_code == 200, re_add.text
        assert re_add.json()["data"]["assigned"] == 1
        assert len(client.get(f"/api/v1/leads?campaign_id={c2_id}", headers=headers).json()["data"]) == 2


def test_discover_for_campaign_helper_links_leads(tmp_path):
    db_file = tmp_path / "disc_camp.db"
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False}, future=True)
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    fake_orch = {
        "providers_used": ["openstreetmap"],
        "raw_count": 1,
        "records": [
            {
                "provider": "openstreetmap",
                "external_id": "test-rest-1",
                "business_name": "Awadh Spice Restaurant",
                "business_type": "restaurant",
                "specialty": "restaurant",
                "city": "Lucknow",
                "phone": "+91-9839000777",
                "website_url": "",
            }
        ],
    }

    with SessionLocal() as db:
        camp = Campaign(
            name="Lucknow Restaurants",
            target_industry="hospitality",
            target_cities=["Lucknow"],
            specialties=["restaurant"],
            service_offering="Restaurant Ordering Website",
            status="active",
        )
        db.add(camp)
        db.commit()
        db.refresh(camp)

        with patch("ai.graphs.discovery_graph.run_discovery_orchestrator", return_value=fake_orch):
            res = discover_for_campaign(db, camp.id, max_discovery=5)

        assert res["discovered_added"] == 1
        assert res["assigned_to_campaign"] == 1
        assert "restaurant" in res["prompt"].lower()
        assert "clinic" not in res["prompt"].lower()
        links = db.scalars(select(CampaignLead).where(CampaignLead.campaign_id == camp.id)).all()
        assert len(links) == 1
        lead = db.get(Lead, links[0].lead_id)
        assert lead is not None and lead.business_type == "restaurant"
    engine.dispose()
