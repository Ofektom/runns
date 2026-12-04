"""Customer-confirmed address text and Google place_id on orders and saved places (Phase 2.2).

Only these two Google-related values are stored; coordinates are always the customer's own pin.

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-04
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("orders", sa.Column("address_text", sa.String(200), nullable=True))
    op.add_column("orders", sa.Column("place_id", sa.String(255), nullable=True))
    op.alter_column("customer_places", "place_name", new_column_name="address_text", type_=sa.String(200))
    op.add_column("customer_places", sa.Column("place_id", sa.String(255), nullable=True))


def downgrade() -> None:
    op.drop_column("customer_places", "place_id")
    op.alter_column("customer_places", "address_text", new_column_name="place_name", type_=sa.String(160))
    op.drop_column("orders", "place_id")
    op.drop_column("orders", "address_text")
