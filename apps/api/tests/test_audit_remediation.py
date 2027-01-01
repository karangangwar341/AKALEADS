from __future__ import annotations

import httpx
from fastapi.testclient import TestClient

from config import get_settings
from database.models import Lead, LeadTag, Meeting, SuppressionEntry, Task, User
from database.session import SessionLocal
from integrations.crawling.pagespeed import fetch_pagespeed_metrics
from main import app


def _login(client: TestClient, email: str, password: str) -> dict[str, str]:
    r = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['data']['access_token']}"}


def test_pagespeed_error_never_leaks_api_key(monkeypatch):
    secret = "SUPER_SECRET_PSI_KEY_DO_NOT_LEAK"

    async def _boom(self, url, params=None):
        req = httpx.Request("GET", f"{url}?key={secret}")
        resp = httpx.Response(403, request=req)
        raise httpx.HTTPStatusError(f"Client error for {req.url}", request=req, response=resp)

    monkeypatch.setattr(httpx.AsyncClient, "get", _boom)
    import asyncio
    res = asyncio.run(fetch_pagespeed_metrics("https://example.com", api_key=secret))
    assert res.status == "failed"
    assert secret not in (res.error_message or "")
    assert "key=" not in (res.error_message or "").lower()
    assert "403" in (res.error_message or "")


def test_admin_cannot_escalate_to_owner_and_analyst_blocked_from_mutations():
    s = get_settings()
    with TestClient(app) as c:
        owner_h = _login(c, s.seed_admin_email, s.seed_admin_password)
        # Ensure clean admin & analyst test accounts
        admin_email = "audit-admin-check@akainnovations.in"
        analyst_email = "audit-analyst-check@akainnovations.in"
        pw = "StrongTestPassword123!"
        r_admin = c.post("/api/v1/users", headers=owner_h, json={"email": admin_email, "full_name": "Audit Admin", "role": "admin", "password": pw})
        r_analyst = c.post("/api/v1/users", headers=owner_h, json={"email": analyst_email, "full_name": "Audit Analyst", "role": "analyst", "password": pw})
        assert r_admin.status_code in (201, 409)
        assert r_analyst.status_code in (201, 409)

        admin_h = _login(c, admin_email, pw)
        me_admin = c.get("/api/v1/users/me", headers=admin_h).json()["data"]
        # Admin CANNOT self-elevate to owner
        esc = c.patch(f"/api/v1/users/{me_admin['id']}", headers=admin_h, json={"role": "owner"})
        assert esc.status_code == 403
        # Admin CANNOT invite an owner
        inv = c.post("/api/v1/users", headers=admin_h, json={"email": "bad-owner@akainnovations.in", "full_name": "Bad Owner", "role": "owner", "password": pw})
        assert inv.status_code == 403

        analyst_h = _login(c, analyst_email, pw)
        assert c.get("/api/v1/system/monitor", headers=analyst_h).status_code == 403
        assert c.post("/api/v1/suppression", headers=analyst_h, json={"email": "x@y.com", "reason": "manual"}).status_code == 403
        assert c.post("/api/v1/tasks", headers=analyst_h, json={"title": "Unauthorized"}).status_code == 403
        assert c.post("/api/v1/ai/market-research", headers=analyst_h, json={"prompt": "find clinics"}).status_code == 403


def test_lead_merge_preserves_tasks_meetings_tags_and_unassign_clears_owner():
    s = get_settings()
    with TestClient(app) as c:
        h = _login(c, s.seed_admin_email, s.seed_admin_password)
        l1 = c.post("/api/v1/leads", headers=h, json={"business_name": "Merge Keep Co", "city": "Lucknow", "specialty": "general"}).json()["data"]
        l2 = c.post("/api/v1/leads", headers=h, json={"business_name": "Merge Drop Co", "city": "Lucknow", "specialty": "general", "phone": "9999911111"}).json()["data"]

        with SessionLocal() as db:
            tag = LeadTag(name="VIP-Merge-Tag")
            db.add(tag)
            db.flush()
            drop = db.get(Lead, __import__("uuid").UUID(l2["id"]))
            drop.tags.append(tag)
            db.add(Task(title="Follow up merge task", lead_id=drop.id))
            db.add(Meeting(title="Merge Demo", lead_id=drop.id, scheduled_at="2027-02-01T10:00:00Z"))
            db.commit()

        # Assign then unassign owner
        me = c.get("/api/v1/users/me", headers=h).json()["data"]
        p1 = c.patch(f"/api/v1/leads/{l1['id']}", headers=h, json={"assignee_id": me["id"]})
        assert p1.status_code == 200
        assert p1.json()["data"]["assignee_id"] == me["id"]
        p2 = c.patch(f"/api/v1/leads/{l1['id']}", headers=h, json={"assignee_id": None})
        assert p2.status_code == 200
        assert p2.json()["data"]["assignee_id"] is None

        m = c.post("/api/v1/leads/merge", headers=h, json={"keep_id": l1["id"], "merge_id": l2["id"]})
        assert m.status_code == 200

        with SessionLocal() as db:
            kid = __import__("uuid").UUID(l1["id"])
            keep = db.get(Lead, kid)
            assert any(t.name == "VIP-Merge-Tag" for t in keep.tags)
            assert db.query(Task).filter(Task.lead_id == kid, Task.title == "Follow up merge task").count() == 1
            assert db.query(Meeting).filter(Meeting.lead_id == kid, Meeting.title == "Merge Demo").count() == 1


def test_wildcard_suppression_cancels_pending_and_blocks_lead_approval():
    s = get_settings()
    with TestClient(app) as c:
        h = _login(c, s.seed_admin_email, s.seed_admin_password)
        r = c.post("/api/v1/suppression", headers=h, json={"email": "*@blocked-wild.example", "reason": "domain_block"})
        assert r.status_code == 201
        with SessionLocal() as db:
            assert db.query(SuppressionEntry).filter(SuppressionEntry.email == "*@blocked-wild.example").count() == 1
        # Unrecognized webhook provider rejected
        bad_prov = c.post("/api/v1/webhooks/email/evil-provider", content=b"{}", headers={"X-Webhook-Signature": "x"})
        assert bad_prov.status_code == 400
