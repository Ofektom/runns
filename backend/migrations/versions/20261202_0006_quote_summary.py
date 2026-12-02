"""Quote summary: basket, measures, blockers, notes and market per quote version.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-02
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("order_quotes", sa.Column("summary", pg.JSONB(), server_default="{}", nullable=False))


def downgrade() -> None:
    op.drop_column("order_quotes", "summary")
