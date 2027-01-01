"""Ensure pytest never writes to a production DATABASE_URL from local .env."""
from __future__ import annotations

import os
import tempfile

import pytest

if "PYTEST_ALLOW_EXTERNAL_DB" not in os.environ:
    _cur = os.environ.get("DATABASE_URL", "")
    if not _cur.startswith("sqlite:"):
        _tmp = tempfile.NamedTemporaryFile(suffix="_pytest_isolated.db", delete=False)
        _tmp.close()
        os.environ["DATABASE_URL"] = f"sqlite:///{_tmp.name}"
        os.environ.setdefault("AUTO_SEED", "true")


@pytest.fixture(autouse=True)
def _reset_rate_limiter_between_tests():
    """Keep login/API rate limiting isolated per test while keeping enforcement active inside each test."""
    try:
        from main import rate_limiter

        rate_limiter._hits.clear()
    except Exception:
        pass
    yield
