from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient

_tmp = tempfile.NamedTemporaryFile(suffix="_phase4.db", delete=False)
_tmp.close()
os.environ.setdefault("DATABASE_URL", f"sqlite:///{_tmp.name}")
os.environ.setdefault("AUTO_SEED", "true")

from ai.evaluators.runner import run_all_evaluations  # noqa: E402
from config import get_settings  # noqa: E402
from main import app  # noqa: E402
from security.rate_limit import SlidingWindowRateLimiter  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[3]


def _login(client: TestClient) -> tuple[str, dict[str, str]]:
    s = get_settings()
    r = client.post("/api/v1/auth/login", json={"email": s.seed_admin_email, "password": s.seed_admin_password})
    assert r.status_code == 200, r.text
    token = r.json()["data"]["access_token"]
    return token, {"Authorization": f"Bearer {token}"}


def test_alembic_0002_user_sessions_roundtrip(tmp_path: Path):
    db_file = tmp_path / "p4_alembic.db"
    env = os.environ.copy()
    env["DATABASE_URL"] = f"sqlite:///{db_file.as_posix()}"
    alembic_exe = str(Path(sys.executable).parent / ("alembic.exe" if os.name == "nt" else "alembic"))

    up = subprocess.run([alembic_exe, "upgrade", "head"], cwd=REPO_ROOT, env=env, capture_output=True, text=True)
    assert up.returncode == 0, up.stderr
    cur = subprocess.run([alembic_exe, "current"], cwd=REPO_ROOT, env=env, capture_output=True, text=True)
    assert "0003_unified_crm_analytics (head)" in cur.stdout

    down = subprocess.run([alembic_exe, "downgrade", "0001_initial"], cwd=REPO_ROOT, env=env, capture_output=True, text=True)
    assert down.returncode == 0, down.stderr
    reup = subprocess.run([alembic_exe, "upgrade", "head"], cwd=REPO_ROOT, env=env, capture_output=True, text=True)
    assert reup.returncode == 0, reup.stderr


def test_logout_revokes_active_jwt_session():
    with TestClient(app) as c:
        _, headers = _login(c)
        assert c.get("/api/v1/users/me", headers=headers).status_code == 200

        out = c.post("/api/v1/auth/logout", headers=headers)
        assert out.status_code == 200
        assert out.json()["data"]["session_revoked"] is True

        # Revoked session token must now be rejected with 401
        assert c.get("/api/v1/users/me", headers=headers).status_code == 401


def test_rate_limiter_enforces_limit():
    rl = SlidingWindowRateLimiter(max_requests=2, window_seconds=60)
    assert rl.allow("ip:1") is True
    assert rl.allow("ip:1") is True
    assert rl.allow("ip:1") is False
    assert rl.allow("ip:2") is True


def test_prompt_studio_draft_then_publish_archives_old():
    with TestClient(app) as c:
        _, headers = _login(c)
        ver = f"v2.{uuid4().hex[:4]}"
        created = c.post(
            "/api/v1/agents/prompts",
            json={
                "agent_name": "personalization",
                "version": ver,
                "system_prompt": "Always cite observed website HTML findings and never fabricate rankings.",
                "model_preference": "gemini",
                "description": "Controlled draft test",
            },
            headers=headers,
        )
        assert created.status_code == 201, created.text
        draft = created.json()["data"]
        assert draft["status"] == "draft"

        pub = c.post(f"/api/v1/agents/prompts/{draft['id']}/publish", headers=headers)
        assert pub.status_code == 200
        assert pub.json()["data"]["status"] == "published"

        all_prompts = c.get("/api/v1/agents/prompts", headers=headers).json()["data"]
        pers = [p for p in all_prompts if p["agent_name"] == "personalization"]
        live = [p for p in pers if p["status"] == "published"]
        assert len(live) == 1 and live[0]["id"] == draft["id"]


def test_security_headers_present():
    with TestClient(app) as c:
        r = c.get("/api/v1/health/live")
        assert r.headers.get("x-content-type-options") == "nosniff"
        assert r.headers.get("x-frame-options") == "DENY"


def test_ai_evaluator_gates_pass():
    report = run_all_evaluations()
    assert report["critical_optout_recall"] == 1.0, report
    assert report["reply_accuracy"] >= 0.90, report
    assert report["audit_eval_passed"] == report["audit_eval_total"], report
    assert report["scoring_monotonic"] is True
    assert report["all_gates_passed"] is True
