"""Initial AKA Growth Engine schema (all core modules)

Revision ID: 0001_initial
Revises: None
Create Date: 2027-01-01
"""
from __future__ import annotations

from alembic import op

from database import models  # noqa: F401
from database.session import Base

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    Base.metadata.create_all(bind=bind)


def downgrade() -> None:
    bind = op.get_bind()
    Base.metadata.drop_all(bind=bind)
