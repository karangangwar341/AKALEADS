"""Unified CRM (inbound leads, notes, tags, priority, follow-ups) & Web Analytics events

Revision ID: 0003_unified_crm_analytics
Revises: 0002_user_sessions
Create Date: 2027-01-01
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0003_unified_crm_analytics"
down_revision = "0002_user_sessions"
branch_labels = None
depends_on = None

NEW_LEAD_COLUMNS = [
    ("direction", sa.String(length=20), False, "outbound"),
    ("priority", sa.String(length=20), False, "medium"),
    ("assignee_id", sa.Uuid(), True, None),
    ("budget", sa.String(length=120), False, ""),
    ("project_type", sa.String(length=120), False, ""),
    ("inquiry_message", sa.Text(), False, ""),
    ("utm_source", sa.String(length=200), False, ""),
    ("utm_medium", sa.String(length=200), False, ""),
    ("utm_campaign", sa.String(length=200), False, ""),
    ("last_contacted_at", sa.DateTime(timezone=True), True, None),
    ("next_follow_up_at", sa.DateTime(timezone=True), True, None),
]


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    if "leads" in tables:
        existing_cols = {c["name"] for c in inspector.get_columns("leads")}
        with op.batch_alter_table("leads") as batch_op:
            for col_name, col_type, nullable, server_default in NEW_LEAD_COLUMNS:
                if col_name not in existing_cols:
                    batch_op.add_column(
                        sa.Column(
                            col_name,
                            col_type,
                            nullable=nullable,
                            server_default=server_default,
                        )
                    )

    if "lead_tags" not in tables:
        op.create_table(
            "lead_tags",
            sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
            sa.Column("name", sa.String(length=80), nullable=False, unique=True),
        )

    if "lead_tag_links" not in tables:
        op.create_table(
            "lead_tag_links",
            sa.Column("lead_id", sa.Uuid(), sa.ForeignKey("leads.id", ondelete="CASCADE"), primary_key=True, nullable=False),
            sa.Column("tag_id", sa.Uuid(), sa.ForeignKey("lead_tags.id", ondelete="CASCADE"), primary_key=True, nullable=False),
        )

    if "lead_notes" not in tables:
        op.create_table(
            "lead_notes",
            sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
            sa.Column("lead_id", sa.Uuid(), sa.ForeignKey("leads.id", ondelete="CASCADE"), nullable=False),
            sa.Column("author_name", sa.String(length=255), nullable=False, server_default="system"),
            sa.Column("body", sa.Text(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_lead_notes_lead_id", "lead_notes", ["lead_id"])

    if "analytics_events" not in tables:
        op.create_table(
            "analytics_events",
            sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
            sa.Column("type", sa.String(length=60), nullable=False),
            sa.Column("path", sa.String(length=512), nullable=True),
            sa.Column("referrer", sa.String(length=512), nullable=True),
            sa.Column("landing_page", sa.String(length=512), nullable=True),
            sa.Column("utm_source", sa.String(length=200), nullable=True),
            sa.Column("utm_medium", sa.String(length=200), nullable=True),
            sa.Column("utm_campaign", sa.String(length=200), nullable=True),
            sa.Column("metadata_json", sa.JSON(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_analytics_events_type", "analytics_events", ["type"])
        op.create_index("ix_analytics_events_path", "analytics_events", ["path"])
        op.create_index("ix_analytics_events_created_at", "analytics_events", ["created_at"])


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    for tbl in ("analytics_events", "lead_notes", "lead_tag_links", "lead_tags"):
        if tbl in tables:
            op.drop_table(tbl)

    if "leads" in tables:
        existing_cols = {c["name"] for c in inspector.get_columns("leads")}
        existing_indexes = {idx["name"] for idx in inspector.get_indexes("leads")}
        with op.batch_alter_table("leads") as batch_op:
            for idx_name in ("ix_leads_assignee_id", "ix_leads_direction"):
                if idx_name in existing_indexes:
                    batch_op.drop_index(idx_name)
            for col_name, _, _, _ in reversed(NEW_LEAD_COLUMNS):
                if col_name in existing_cols:
                    batch_op.drop_column(col_name)
