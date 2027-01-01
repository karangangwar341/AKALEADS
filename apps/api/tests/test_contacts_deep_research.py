from __future__ import annotations

from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

from config import get_settings
from main import app


def _headers(client: TestClient) -> dict[str, str]:
    s = get_settings()
    r = client.post(
        "/api/v1/auth/login",
        json={"email": s.seed_admin_email, "password": s.seed_admin_password},
        headers={"X-Forwarded-For": f"10.88.{uuid4().int % 250}.{uuid4().int % 250}"},
    )
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['data']['access_token']}"}


def test_contacts_crud_and_detailed_research_dossier():
    fake_signals = [
        {
            "title": "Sunrise Academy Lucknow - Admissions",
            "url": "https://sunrise-academy.example.org/admissions",
            "snippet": "CBSE senior secondary school in Lucknow offering science and commerce streams.",
        }
    ]
    with TestClient(app) as client:
        headers = _headers(client)
        lead_r = client.post(
            "/api/v1/leads",
            headers=headers,
            json={
                "business_name": f"Sunrise Academy {uuid4().hex[:5]}",
                "specialty": "school",
                "city": "Lucknow",
                "website_url": "https://sunrise-academy.example.org",
                "email": "info@sunrise-academy.example.org",
                "phone": "+91-9839000555",
            },
        )
        assert lead_r.status_code == 201, lead_r.text
        lead_id = lead_r.json()["data"]["id"]

        # Create, verify, and delete contact
        c_r = client.post(
            f"/api/v1/leads/{lead_id}/contacts",
            headers=headers,
            json={
                "full_name": "Anita Verma",
                "role_title": "Principal",
                "email": "principal@sunrise-academy.example.org",
                "phone": "+91-9839000556",
                "is_primary": True,
                "verified": False,
            },
        )
        assert c_r.status_code == 201, c_r.text
        cid = c_r.json()["data"]["id"]

        u_r = client.patch(
            f"/api/v1/leads/{lead_id}/contacts/{cid}",
            headers=headers,
            json={"verified": True},
        )
        assert u_r.status_code == 200 and u_r.json()["data"]["verified"] is True

        # Run detailed research (offline deterministic fallback + mocked web signals)
        with (
            patch("ai.services.deep_research.search_business_signals", return_value=fake_signals),
            patch("ai.model_gateway.gateway.ModelGateway._invoke_provider", side_effect=RuntimeError("offline")),
        ):
            rr = client.post(f"/api/v1/leads/{lead_id}/research", headers=headers)
        assert rr.status_code == 200, rr.text
        data = rr.json()["data"]
        assert "report" in data
        assert len(data["report"]["pain_points"]) >= 1
        assert len(data["report"]["recommended_solutions"]) >= 1
        assert len(data["report"]["pitch_angles"]) >= 1
        assert len(data["report"]["discovery_questions"]) >= 1
        assert data["contacts_added"] >= 1  # info@ email auto-surfaced as unverified public contact

        detail = client.get(f"/api/v1/leads/{lead_id}", headers=headers)
        assert detail.status_code == 200
        dd = detail.json()["data"]
        assert len(dd["research_runs"]) == 1
        assert len(dd["research_findings"]) >= 4
        assert len(dd["evidence"]) == 1
        assert len(dd["contacts"]) == 2

        d_r = client.delete(f"/api/v1/leads/{lead_id}/contacts/{cid}", headers=headers)
        assert d_r.status_code == 200 and d_r.json()["data"]["deleted"] is True
