from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session


def _parse_iso_dt(raw: str | None) -> datetime | None:
    if not raw or not raw.strip():
        return None
    txt = raw.strip()
    if txt.endswith("Z"):
        txt = txt[:-1] + "+00:00"
    # URL query strings decode an unencoded '+' in timezone offsets (e.g. +00:00) as a space
    txt = re.sub(r" (\d{2}:\d{2})$", r"+\1", txt)
    try:
        dt = datetime.fromisoformat(txt)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def resolve_time_window(
    days: int | None = None,
    since: str | None = None,
    until: str | None = None,
) -> tuple[datetime | None, datetime | None]:
    """Convert optional `days` / ISO `since` / ISO `until` params into UTC datetime bounds."""
    since_dt = _parse_iso_dt(since)
    until_dt = _parse_iso_dt(until)
    if days is not None and days > 0 and since_dt is None:
        since_dt = datetime.now(timezone.utc) - timedelta(days=min(int(days), 3650))
    return since_dt, until_dt


def apply_time_and_pagination(
    db: Session,
    stmt: Any,
    ts_col: Any,
    order_by: tuple[Any, ...],
    *,
    limit: int,
    offset: int,
    days: int | None = None,
    since: str | None = None,
    until: str | None = None,
) -> tuple[list[Any], dict[str, Any]]:
    """Push time filtering, COUNT(*), LIMIT, and OFFSET directly into SQL (never loads whole table)."""
    since_dt, until_dt = resolve_time_window(days=days, since=since, until=until)
    if since_dt is not None:
        stmt = stmt.where(ts_col >= since_dt)
    if until_dt is not None:
        stmt = stmt.where(ts_col <= until_dt)

    total = int(db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0)
    rows = list(db.scalars(stmt.order_by(*order_by).limit(limit).offset(offset)).all())
    meta = {
        "total": total,
        "limit": limit,
        "offset": offset,
        "has_more": (offset + len(rows)) < total,
        "days": days,
    }
    return rows, meta
