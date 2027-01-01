from __future__ import annotations

import os
import tempfile
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import jwt
import pytest
from fastapi.testclient import TestClient

_tmp = tempfile.NamedTemporaryFile(suffix="_security.db", delete=False)
_tmp.close()
os.environ.setdefault("DATABASE_URL", f"sqlite:///{_tmp.name}")
os.environ.setdefault("AUTO_SEED", "true")

from config import Settings, get_settings  # noqa: E402
from database.models import User  # noqa: E402
from database.session import SessionLocal  # noqa: E402
from integrations.crawling.ssrf import UnsafeURLError, validate_safe_url  # noqa: E402
from main import app  # noqa: E402
from security.auth import hash_password  # noqa: E402
from security.rate_limit import SlidingWindowRateLimiter  # noqa: E402


def _login(client: TestClient, email: str, password: str) -> dict[str, str]:
    r = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['data']['access_token']}"}


def test_production_config_fails_closed_on_weak_secrets():
    weak_prod = Settings(
        app_env="production",
        secret_key="dev-secret-key-change-in-production-32bytes",
        email_webhook_secret="dev-webhook-secret",
        public_intake_api_key="",
        cors_origins="*",
        auto_seed=True,
    )
    with pytest.raises(RuntimeError) as exc_info:
        weak_prod.validate_production_security()
    msg = str(exc_info.value)
    assert "SECRET_KEY" in msg
    assert "EMAIL_WEBHOOK_SECRET" in msg
    assert "PUBLIC_INTAKE_API_KEY" in msg
    assert "CORS_ORIGINS" in msg
    assert "AUTO_SEED" in msg

    strong_prod = Settings(
        app_env="production",
        secret_key="s" * 48,
        email_webhook_secret="w" * 32,
        public_intake_api_key="i" * 32,
        cors_origins="https://growth.akainnovations.in",
        auto_seed=False,
    )
    strong_prod.validate_production_security()  # Must not raise


def test_ssrf_blocks_ipv4_mapped_credentials_and_unresolvable():
    for bad in [
        "http://[::ffff:127.0.0.1]/admin",
        "http://user:pass@example.com/",
        "http://0.0.0.0/",
        "http://localhost.localdomain/",
        "http://nonexistent-host-aka-sec-test-999999.invalid/",
    ]:
        with pytest.raises(UnsafeURLError):
            validate_safe_url(bad)


def test_jwt_without_jti_or_session_fails_closed():
    settings = get_settings()
    with TestClient(app) as c:
        with SessionLocal() as db:
            admin = db.query(User).filter(User.email == settings.seed_admin_email).first()
            assert admin is not None
            admin_id = str(admin.id)

        # Token with NO jti
        no_jti = jwt.encode(
            {"sub": admin_id, "role": "owner", "exp": datetime.now(timezone.utc) + timedelta(minutes=10)},
            settings.secret_key,
            algorithm="HS256",
        )
        assert c.get("/api/v1/users/me", headers={"Authorization": f"Bearer {no_jti}"}).status_code == 401

        # Token with unknown jti not backed by UserSession row
        fake_jti = jwt.encode(
            {"sub": admin_id, "role": "owner", "jti": uuid4().hex, "exp": datetime.now(timezone.utc) + timedelta(minutes=10)},
            settings.secret_key,
            algorithm="HS256",
        )
        assert c.get("/api/v1/users/me", headers={"Authorization": f"Bearer {fake_jti}"}).status_code == 401


def test_analyst_role_cannot_mutate_leads_campaigns_or_approvals():
    with TestClient(app) as c:
        analyst_email = f"analyst-{uuid4().hex[:6]}@aka.in"
        pw = "AnalystSafePass123!"
        with SessionLocal() as db:
            db.add(User(email=analyst_email, full_name="Read Only Analyst", hashed_password=hash_password(pw), role="analyst", is_active=True))
            db.commit()

        headers = _login(c, analyst_email, pw)
        # Read-only access allowed
        assert c.get("/api/v1/leads", headers=headers).status_code == 200
        assert c.get("/api/v1/analytics/overview", headers=headers).status_code == 200
        # Mutating operations MUST be denied with 403
        assert c.post("/api/v1/leads", json={"business_name": "Blocked Clinic", "city": "Lucknow"}, headers=headers).status_code == 403
        assert c.post("/api/v1/campaigns", json={"name": "Blocked Campaign"}, headers=headers).status_code == 403
        assert c.post(f"/api/v1/approvals/{uuid4()}/approve", json={}, headers=headers).status_code == 403
        assert c.post(f"/api/v1/messages/{uuid4()}/send", headers=headers).status_code == 403


def test_webhook_and_csv_size_limits_and_security_headers():
    with TestClient(app) as c:
        s = get_settings()
        headers = _login(c, s.seed_admin_email, s.seed_admin_password)

        # Oversized webhook rejected with 413
        big_wh = b"x" * 600_000
        assert c.post("/api/v1/webhooks/email/postmark", content=big_wh).status_code == 413

        # Oversized CSV rejected with 413
        big_csv = b"business_name,city\n" + (b"Clinic,Lucknow\n" * 160_000)
        r = c.post("/api/v1/leads/import", files={"file": ("big.csv", big_csv, "text/csv")}, headers=headers)
        assert r.status_code == 413

        # Security headers + Cache-Control no-store on auth
        auth_resp = c.get("/api/v1/users/me", headers=headers)
        assert auth_resp.headers.get("x-content-type-options") == "nosniff"
        assert auth_resp.headers.get("x-frame-options") == "DENY"
        assert auth_resp.headers.get("permissions-policy") is not None


def test_rate_limiter_evicts_stale_keys():
    rl = SlidingWindowRateLimiter(max_requests=2, window_seconds=60, max_keys=5)
    for i in range(20):
        rl.allow(f"ip:{i}")
    assert len(rl._hits) <= 6
