from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient

_tmp = tempfile.NamedTemporaryFile(suffix="_unified.db", delete=False)
_tmp.close()
os.environ.setdefault("DATABASE_URL", f"sqlite:///{_tmp.name}")
os.environ.setdefault("AUTO_SEED", "true")

from config import get_settings  # noqa: E402
from main import app  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[3]


def _auth_headers(client: TestClient) -> dict[str, str]:
    s = get_settings()
    r = client.post("/api/v1/auth/login", json={"email": s.seed_admin_email, "password": s.seed_admin_password})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['data']['access_token']}"}


def test_alembic_0003_unified_crm_analytics_roundtrip(tmp_path: Path):
    db_file = tmp_path / "u_alembic.db"
    env = os.environ.copy()
    env["DATABASE_URL"] = f"sqlite:///{db_file.as_posix()}"
    alembic_exe = str(Path(sys.executable).parent / ("alembic.exe" if os.name == "nt" else "alembic"))

    up = subprocess.run([alembic_exe, "upgrade", "head"], cwd=REPO_ROOT, env=env, capture_output=True, text=True)
    assert up.returncode == 0, up.stderr
    cur = subprocess.run([alembic_exe, "current"], cwd=REPO_ROOT, env=env, capture_output=True, text=True)
    assert "0003_unified_crm_analytics (head)" in cur.stdout

    down = subprocess.run([alembic_exe, "downgrade", "0002_user_sessions"], cwd=REPO_ROOT, env=env, capture_output=True, text=True)
    assert down.returncode == 0, down.stderr
    reup = subprocess.run([alembic_exe, "upgrade", "head"], cwd=REPO_ROOT, env=env, capture_output=True, text=True)
    assert reup.returncode == 0, reup.stderr


def test_public_inquiry_intake_and_crm_controls():
    from config import get_settings
    intake_key = get_settings().public_intake_api_key
    intake_headers = {"X-Intake-Key": intake_key} if intake_key else {}
    with TestClient(app) as c:
        email = f"school-{uuid4().hex[:6]}@academy.example"
        r = c.post(
            "/api/v1/public/inquiries",
            headers=intake_headers,
            json={
                "firstName": "Asha",
                "lastName": "Verma",
                "email": email,
                "phone": "+91-9839000123",
                "company": "Green Valley Academy",
                "subject": "AI School ERP",
                "budget": "₹3,00,000",
                "message": "Interested in fee management and parent mobile app.",
                "utmSource": "google",
                "utmCampaign": "erp-lucknow",
                "referrer": "https://google.com",
            },
        )
        assert r.status_code == 201, r.text
        lead_id = r.json()["data"]["lead_id"]
        assert r.json()["data"]["direction"] == "inbound"

        headers = _auth_headers(c)
        # Direction filter returns inbound leads
        inb = c.get("/api/v1/leads?direction=inbound", headers=headers).json()["data"]
        assert any(l["id"] == lead_id for l in inb)

        # Notes & Tags CRUD
        note = c.post(f"/api/v1/leads/{lead_id}/notes", json={"body": "Spoke with principal — demo Friday."}, headers=headers)
        assert note.status_code == 201
        tags = c.put(f"/api/v1/leads/{lead_id}/tags", json={"tags": ["school-erp", "demo-booked"]}, headers=headers)
        assert tags.status_code == 200
        assert set(tags.json()["data"]["tags"]) == {"school-erp", "demo-booked"}

        # Priority & follow-up update
        upd = c.patch(
            f"/api/v1/leads/{lead_id}",
            json={"priority": "high", "next_follow_up_at": "2027-01-10T10:00:00Z"},
            headers=headers,
        )
        assert upd.status_code == 200
        assert upd.json()["data"]["priority"] == "high"
        assert upd.json()["data"]["next_follow_up_at"] is not None


def test_public_track_dedup_and_web_analytics_journey():
    with TestClient(app) as c:
        headers = _auth_headers(c)
        unique_path = f"/guides/test-{uuid4().hex[:6]}"

        # Admin path is silently ignored (204)
        assert c.post("/api/v1/public/track", json={"type": "page_view", "path": "/admin/leads"}).status_code == 204
        before = c.get("/api/v1/analytics/web/overview?days=30", headers=headers).json()["data"]["page_views"]

        # Duplicate page_view within 10 minutes is deduplicated
        assert c.post("/api/v1/public/track", json={"type": "page_view", "path": unique_path, "metadata": {"prevPath": "/"}}).status_code == 204
        assert c.post("/api/v1/public/track", json={"type": "page_view", "path": unique_path, "metadata": {"prevPath": "/"}}).status_code == 204
        after = c.get("/api/v1/analytics/web/overview?days=30", headers=headers).json()["data"]["page_views"]
        assert after == before + 1

        # Traffic, breakdowns, and 21-node journey endpoints return expected shapes
        tr = c.get("/api/v1/analytics/web/traffic?days=14", headers=headers).json()["data"]
        assert len(tr) == 14
        brk = c.get("/api/v1/analytics/web/breakdowns?days=30", headers=headers).json()["data"]
        assert "top_paths" in brk and "cta_breakdown" in brk and "sources" in brk
        jrn = c.get("/api/v1/analytics/web/journey?days=30", headers=headers).json()["data"]
        assert len(jrn["nodes"]) == 21
        assert jrn["total_journeys"] > 0
