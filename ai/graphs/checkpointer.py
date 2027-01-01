from __future__ import annotations

import logging
import threading
from typing import Any

from langgraph.checkpoint.memory import MemorySaver

logger = logging.getLogger("aka.langgraph.checkpointer")

_lock = threading.Lock()
_cached_saver: Any = None
_cached_backend: str = "uninitialized"
_pg_pool: Any = None


def _normalize_psycopg_dsn(database_url: str) -> str:
    """Convert SQLAlchemy postgresql+psycopg:// URLs into standard libpq postgresql:// DSNs."""
    if database_url.startswith("postgresql+psycopg://"):
        return "postgresql://" + database_url[len("postgresql+psycopg://"):]
    if database_url.startswith("postgresql+psycopg2://"):
        return "postgresql://" + database_url[len("postgresql+psycopg2://"):]
    return database_url


def _ensure_postgres_migrations(conn: Any) -> None:
    """
    Apply LangGraph checkpoint migrations safely even behind PgBouncer / Neon `-pooler`
    endpoints where `CREATE INDEX CONCURRENTLY` can hang indefinitely.
    """
    from langgraph.checkpoint.postgres.base import MIGRATIONS

    latest_needed = len(MIGRATIONS) - 1
    try:
        row = conn.execute("SELECT COALESCE(MAX(v), -1) FROM checkpoint_migrations").fetchone()
        current_v = int(row[0]) if row else -1
    except Exception:
        current_v = -1

    if current_v >= latest_needed:
        return

    for v in range(current_v + 1, len(MIGRATIONS)):
        sql = MIGRATIONS[v]
        # Avoid CONCURRENTLY hang on transaction-pooled serverless Postgres (Neon `-pooler`)
        safe_sql = sql.replace("CREATE INDEX CONCURRENTLY", "CREATE INDEX")
        conn.execute(safe_sql)
        conn.execute("INSERT INTO checkpoint_migrations (v) VALUES (%s) ON CONFLICT (v) DO NOTHING", (v,))


def get_checkpointer() -> tuple[Any, str]:
    """
    Return the process-wide LangGraph checkpointer.
    - PostgreSQL (Neon / prod): real PostgresSaver with persistent checkpoint tables.
    - SQLite / offline unit tests: MemorySaver fallback so tests run without Postgres.
    """
    global _cached_saver, _cached_backend, _pg_pool
    if _cached_saver is not None:
        return _cached_saver, _cached_backend

    with _lock:
        if _cached_saver is not None:
            return _cached_saver, _cached_backend

        from config import get_settings

        db_url = get_settings().database_url
        if db_url.startswith("postgresql"):
            try:
                from langgraph.checkpoint.postgres import PostgresSaver
                from psycopg_pool import ConnectionPool

                dsn = _normalize_psycopg_dsn(db_url)
                _pg_pool = ConnectionPool(
                    conninfo=dsn,
                    min_size=1,
                    max_size=4,
                    timeout=15.0,
                    kwargs={"autocommit": True, "prepare_threshold": None, "connect_timeout": 15},
                    open=True,
                )
                with _pg_pool.connection(timeout=15.0) as conn:
                    _ensure_postgres_migrations(conn)

                saver = PostgresSaver(_pg_pool)
                _cached_saver = saver
                _cached_backend = "postgres_saver"
                logger.info("langgraph.checkpointer initialized backend=postgres_saver")
                return _cached_saver, _cached_backend
            except Exception as exc:
                logger.warning("langgraph.postgres_checkpointer_failed using transient MemorySaver fallback: %s", type(exc).__name__)
                if _pg_pool is not None:
                    try:
                        _pg_pool.close()
                    except Exception:
                        pass
                    _pg_pool = None
                # Do NOT permanently cache MemorySaver when Postgres is configured so transient outages recover
                return MemorySaver(), "memory_saver_transient"

        _cached_saver = MemorySaver()
        _cached_backend = "memory_saver"
        logger.info("langgraph.checkpointer initialized backend=memory_saver")
        return _cached_saver, _cached_backend


def reset_checkpointer_cache() -> None:
    """Test helper to reset cached checkpointer cleanly."""
    global _cached_saver, _cached_backend, _pg_pool
    with _lock:
        if _pg_pool is not None:
            try:
                _pg_pool.close()
            except Exception:
                pass
            _pg_pool = None
        _cached_saver = None
        _cached_backend = "uninitialized"
