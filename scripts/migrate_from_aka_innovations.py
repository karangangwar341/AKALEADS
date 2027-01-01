"""
One-time idempotent migration script: AKA-Innovations (Prisma PostgreSQL) -> AKA Growth Engine.

Usage:
    .venv/Scripts/python.exe scripts/migrate_from_aka_innovations.py \
        --source-url "postgresql://user:pass@host:5432/aka_innovations" \
        --target-url "sqlite:///./aka_growth_engine.db" \
        --dry-run

Notes:
- Requires `psycopg` installed when reading from PostgreSQL (`uv pip install ".[postgres]"`).
- Matches existing Leads by lowercase email so repeated runs are safe / idempotent.
- Never modifies or deletes data in the source AKA-Innovations database.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps" / "api" / "src"))
sys.path.insert(0, str(ROOT))

from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import sessionmaker

from database.models import Activity, AnalyticsEvent, Lead, LeadNote, LeadSource, LeadTag
from integrations.business_data.normalizer import normalize_business_name

STATUS_MAP = {
    "NEW": "discovered",
    "CONTACTED": "contacted",
    "QUALIFIED": "qualified",
    "PROPOSAL": "opportunity",
    "NEGOTIATION": "opportunity",
    "WON": "won",
    "LOST": "lost",
}


def migrate(source_url: str, target_url: str, dry_run: bool = True) -> dict[str, int]:
    src_engine = create_engine(source_url, future=True)
    dst_engine = create_engine(target_url, future=True)
    DstSession = sessionmaker(bind=dst_engine, autoflush=False, autocommit=False)

    stats = {
        "leads_created": 0,
        "leads_skipped": 0,
        "notes_created": 0,
        "activities_created": 0,
        "events_created": 0,
    }

    with src_engine.connect() as src, DstSession() as dst:
        src_leads = src.execute(text('SELECT * FROM "Lead" ORDER BY "createdAt" ASC')).mappings().all()
        id_map: dict[str, str] = {}

        for row in src_leads:
            email = (row.get("email") or "").lower().strip()
            existing = dst.scalar(select(Lead).where(Lead.email == email)) if email else None
            if existing:
                id_map[str(row["id"])] = str(existing.id)
                stats["leads_skipped"] += 1
                continue

            biz_name = (row.get("company") or row.get("name") or email or "Inbound Lead").strip()
            lead = Lead(
                business_name=biz_name,
                normalized_name=normalize_business_name(biz_name),
                business_type="inbound_inquiry",
                specialty="general",
                phone=row.get("phone") or "",
                email=email,
                status=STATUS_MAP.get(str(row.get("status") or "NEW"), "qualified"),
                source=row.get("source") or "website",
                direction="inbound",
                priority=str(row.get("priority") or "MEDIUM").lower(),
                budget=row.get("budget") or "",
                project_type=row.get("projectType") or row.get("service") or "",
                inquiry_message=row.get("message") or "",
                utm_source=row.get("utmSource") or "",
                utm_medium=row.get("utmMedium") or "",
                utm_campaign=row.get("utmCampaign") or "",
                last_contacted_at=row.get("lastContactedAt"),
                next_follow_up_at=row.get("nextFollowUpAt"),
                verified=True,
                created_at=row.get("createdAt"),
            )
            dst.add(lead)
            dst.flush()
            id_map[str(row["id"])] = str(lead.id)
            dst.add(
                LeadSource(
                    lead_id=lead.id,
                    provider="aka_innovations_legacy",
                    external_id=str(row["id"]),
                    source_url="/contact",
                )
            )
            stats["leads_created"] += 1

        # Migrate LeadNotes
        for note in src.execute(text('SELECT * FROM "LeadNote"')).mappings().all():
            mapped_id = id_map.get(str(note["leadId"]))
            if not mapped_id:
                continue
            dst.add(
                LeadNote(
                    lead_id=mapped_id,
                    author_name="AKA Legacy Import",
                    body=note["body"],
                    created_at=note["createdAt"],
                )
            )
            stats["notes_created"] += 1

        # Migrate LeadActivities
        for act in src.execute(text('SELECT * FROM "LeadActivity"')).mappings().all():
            mapped_id = id_map.get(str(act["leadId"]))
            if not mapped_id:
                continue
            dst.add(
                Activity(
                    lead_id=mapped_id,
                    activity_type=str(act["type"]).lower(),
                    summary=act.get("detail") or str(act["type"]),
                    actor_name="AKA Legacy Import",
                    created_at=act["createdAt"],
                )
            )
            stats["activities_created"] += 1

        # Migrate AnalyticsEvents
        for ev in src.execute(text('SELECT * FROM "AnalyticsEvent" ORDER BY "createdAt" ASC')).mappings().all():
            dst.add(
                AnalyticsEvent(
                    type=ev["type"],
                    path=ev.get("path"),
                    referrer=ev.get("referrer"),
                    landing_page=ev.get("landingPage"),
                    utm_source=ev.get("utmSource"),
                    utm_medium=ev.get("utmMedium"),
                    utm_campaign=ev.get("utmCampaign"),
                    metadata_json=ev.get("metadata") or {},
                    created_at=ev["createdAt"],
                )
            )
            stats["events_created"] += 1

        if dry_run:
            dst.rollback()
        else:
            dst.commit()

    return stats


def main() -> None:
    parser = argparse.ArgumentParser(description="Import AKA-Innovations CRM & Analytics into AKA Growth Engine")
    parser.add_argument("--source-url", required=True, help="Source PostgreSQL URL (AKA-Innovations Prisma DB)")
    parser.add_argument("--target-url", required=True, help="Target SQLAlchemy URL (AKA Growth Engine DB)")
    parser.add_argument("--dry-run", action="store_true", help="Rollback changes after printing counts")
    args = parser.parse_args()

    result = migrate(args.source_url, args.target_url, dry_run=args.dry_run)
    mode = "DRY-RUN" if args.dry_run else "COMMITTED"
    print(f"[{mode}] Migration summary: {result}")


if __name__ == "__main__":
    main()
