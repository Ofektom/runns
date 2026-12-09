"""Phase 4B: riders and hand-offs, disputes, WhatsApp agent mode, and the 4A run fixes.

- `agent_kyc` gains `face_confirmed_by/at`: an admin compared the selfie with the ID (0.4).
- `order_purchases.outside_area`: bought outside the shopping area, no customer OK (decision 3).

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-09
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("agent_kyc", sa.Column("face_confirmed_by", sa.String(64)))
    op.add_column("agent_kyc", sa.Column("face_confirmed_at", sa.DateTime(timezone=True)))
    # Agents approved before 4B were checked by eye at approval: record that.
    op.execute(
        "UPDATE agent_kyc k SET face_confirmed_at = a.updated_at, face_confirmed_by = 'migration-0014' "
        "FROM agents a WHERE a.id = k.agent_id AND a.status IN ('active', 'suspended')"
    )
    op.add_column("order_purchases", sa.Column("outside_area", sa.Boolean, nullable=False, server_default=sa.false()))


def downgrade() -> None:
    op.drop_column("order_purchases", "outside_area")
    op.drop_column("agent_kyc", "face_confirmed_at")
    op.drop_column("agent_kyc", "face_confirmed_by")
