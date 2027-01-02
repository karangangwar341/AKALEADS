from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi.testclient import TestClient

from config import get_settings
from database.models import AuditShareLink, Lead, WebsiteAudit
from database.session import SessionLocal
from main import app
from security.share_links import (
    create_short_audit_share_link,
    resolve_audit_share_token,
    slugify_business_name,
)


def _headers(client: TestClient) -> dict[str, str]:
    s = get_settings()
    r = client.post(
        "/api/v1/auth/login",
        json={"email": s.seed_admin_email, "password": s.seed_admin_password},
        headers={"X-Forwarded-For": f"10.88.{uuid4().int % 250}.{uuid4().int % 250}"},
    )
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['data']['access_token']}"}


def _create_lead_and_audit(db, name: str = "Sadguru Medicals Lucknow, Lucknow"):
    lead = Lead(
        business_name=name,
        normalized_name=name.lower(),
        specialty="pharmacy",
        city="Lucknow",
        website_url="https://example.test",
        email=f"secret-owner-{uuid4().hex[:5]}@example.test",
        phone="+91-99999-11111",
    )
    db.add(lead)
    db.flush()
    audit = WebsiteAudit(
        lead_id=lead.id,
        target_url="https://example.test",
        final_url="https://example.test",
        status="completed",
        http_status=200,
        has_ssl=True,
        overall_score=74.5,
        category_scores={"seo": 80.0, "campaign_fit": 40.0},
        page_metadata={"campaign_checks": [{"key": "drug_license_compliance", "label": "Drug license", "status": "missing"}]},
        pages_crawled=2,
        recommended_service="Medicine Catalog & Compliance Portal",
        summary="Test summary",
        completed_at=datetime.now(timezone.utc),
    )
    db.add(audit)
    db.commit()
    return lead, audit


def test_slug_is_clean_and_short():
    assert slugify_business_name("Apollo Pharmacy INDRA NAGAR LUCKNOW, Lucknow") == "apollo-pharmacy-indra-nagar"
    assert slugify_business_name("Dr. Asma M.D Skin Clinic") == "dr-asma-m-d-skin-clinic"
    assert slugify_business_name("!!!") == "report"


def test_short_share_link_is_opaque_hashed_and_revocable():
    with TestClient(app) as client:
        auth_headers = _headers(client)
        with SessionLocal() as db:
            lead, audit = _create_lead_and_audit(db, "Sadguru Medicals Lucknow, Lucknow")
            audit_id = audit.id
            lead_id = lead.id
            secret_email = lead.email

        resp = client.post(f"/api/v1/audits/{audit_id}/share-link?ttl_days=30", headers=auth_headers)
        assert resp.status_code == 200, resp.text
        token = resp.json()["data"]["token"]
        assert re.match(r"^sadguru-medicals-lucknow-[a-z0-9]{14}$", token), f"Unexpected token format: {token}"
        assert len(token) <= 45

        # Verify DB stores ONLY SHA-256 hash, never plaintext key
        with SessionLocal() as db:
            row = db.query(AuditShareLink).filter(AuditShareLink.audit_id == audit_id).first()
            assert row is not None
            secret_part = token.rsplit("-", 1)[-1]
            assert secret_part not in row.token_hash
            assert len(row.token_hash) == 64
            assert resolve_audit_share_token(db, token) == audit_id

        # Public fetch returns 200 + strict privacy/no-index headers + zero PII/internal IDs
        pub = client.get(f"/api/v1/public/audits/{token}")
        assert pub.status_code == 200, pub.text
        assert pub.headers.get("X-Robots-Tag") == "noindex, nofollow"
        assert pub.headers.get("Referrer-Policy") == "no-referrer"
        assert "no-store" in pub.headers.get("Cache-Control", "")
        body = pub.text
        assert str(lead_id) not in body
        assert str(audit_id) not in body
        assert secret_email not in body
        assert "+91-99999-11111" not in body
        data = pub.json()["data"]
        assert data["business_name"] == "Sadguru Medicals Lucknow, Lucknow"
        assert len(data["campaign_checks"]) == 1

        # Tampered, malformed, and unknown tokens all return uniform 404 (no oracle leak)
        for bad_tok in (
            token[:-1] + ("a" if token[-1] != "a" else "b"),
            "sadguru-medicals-wrongkey123456",
            "x" * 250,
            "not-a-valid-token!",
        ):
            r = client.get(f"/api/v1/public/audits/{bad_tok}")
            assert r.status_code == 404, f"Expected 404 for {bad_tok}, got {r.status_code}"

        # Expired link returns uniform 404
        with SessionLocal() as db:
            row = db.query(AuditShareLink).filter(AuditShareLink.audit_id == audit_id).first()
            row.expires_at = datetime.now(timezone.utc) - timedelta(seconds=5)
            db.commit()
        assert client.get(f"/api/v1/public/audits/{token}").status_code == 404

        # Fresh link + instant revoke via DELETE endpoint
        resp2 = client.post(f"/api/v1/audits/{audit_id}/share-link", headers=auth_headers)
        token2 = resp2.json()["data"]["token"]
        assert client.get(f"/api/v1/public/audits/{token2}").status_code == 200
        rev = client.delete(f"/api/v1/audits/{audit_id}/share-links", headers=auth_headers)
        assert rev.status_code == 200
        assert rev.json()["data"]["revoked_count"] >= 1
        assert client.get(f"/api/v1/public/audits/{token2}").status_code == 404


def test_public_audit_endpoint_is_rate_limited():
    with TestClient(app) as client:
        with SessionLocal() as db:
            _, audit = _create_lead_and_audit(db, "Rate Limit Pharmacy")
            token, _ = create_short_audit_share_link(db, audit_id=audit.id, business_name="Rate Limit Pharmacy")
            db.commit()

        ip = {"X-Forwarded-For": "203.0.113.55"}
        statuses = [client.get(f"/api/v1/public/audits/{token}", headers=ip).status_code for _ in range(23)]
        assert 429 in statuses, f"Expected 429 after 20 req/min, got {statuses}"
