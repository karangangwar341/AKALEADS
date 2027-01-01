from __future__ import annotations

from uuid import uuid4

from fastapi.testclient import TestClient

from config import get_settings
from main import app


def _headers(client: TestClient) -> dict[str, str]:
    s = get_settings()
    r = client.post(
        "/api/v1/auth/login",
        json={"email": s.seed_admin_email, "password": s.seed_admin_password},
        headers={"X-Forwarded-For": f"10.55.{uuid4().int % 250}.{uuid4().int % 250}"},
    )
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['data']['access_token']}"}


def test_workspace_settings_team_invite_trigger_and_attribution():
    with TestClient(app) as client:
        headers = _headers(client)

        # Workspace settings round-trip
        put = client.put(
            "/api/v1/settings/workspace",
            headers=headers,
            json={
                "booking_url": "https://cal.com/aka-innovations/intro",
                "sender_name": "AKA Innovations Team",
                "email_signature": "Regards,\nAKA Innovations",
                "default_daily_limit": 20,
            },
        )
        assert put.status_code == 200, put.text
        got = client.get("/api/v1/settings/workspace", headers=headers)
        assert got.status_code == 200
        assert got.json()["data"]["booking_url"] == "https://cal.com/aka-innovations/intro"
        assert got.json()["data"]["default_daily_limit"] == 20

        # Team invite + deactivate
        email = f"sales-{uuid4().hex[:5]}@akainnovations.example"
        inv = client.post(
            "/api/v1/users",
            headers=headers,
            json={
                "full_name": "Test Sales Rep",
                "email": email,
                "role": "sales",
                "password": "StrongTempPassword123!",
            },
        )
        assert inv.status_code == 201, inv.text
        uid = inv.json()["data"]["id"]
        tog = client.patch(f"/api/v1/users/{uid}", headers=headers, json={"is_active": False})
        assert tog.status_code == 200 and tog.json()["data"]["is_active"] is False

        # Trigger cycle without token fails cleanly with workflow URL
        trig = client.post("/api/v1/system/trigger-cycle", headers=headers)
        assert trig.status_code == 200
        assert "workflow_url" in trig.json()["data"]

        # Attribution analytics
        attr = client.get("/api/v1/analytics/attribution", headers=headers)
        assert attr.status_code == 200
        body = attr.json()["data"]
        assert "by_source" in body and "by_category" in body and "by_city" in body
