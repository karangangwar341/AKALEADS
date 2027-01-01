"""Ensure pytest never writes to a production DATABASE_URL from local .env."""
from __future__ import annotations

import os
import tempfile

if "PYTEST_ALLOW_EXTERNAL_DB" not in os.environ:
    _cur = os.environ.get("DATABASE_URL", "")
    if not _cur.startswith("sqlite:"):
        _tmp = tempfile.NamedTemporaryFile(suffix="_pytest_isolated.db", delete=False)
        _tmp.close()
        os.environ["DATABASE_URL"] = f"sqlite:///{_tmp.name}"
        os.environ.setdefault("AUTO_SEED", "true")
