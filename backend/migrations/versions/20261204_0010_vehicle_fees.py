"""Phase 2.3 vehicle fees (founder, 2026-12-04): walker < bicycle < motorbike at every distance,
priced on Uyo transport costs, and bicycles cover trips up to 10 km.

The walker rule was first seeded with the motorbike bands, so Walker cost more than every other
option; bicycle stopped at 4 km; and the bands were below what a keke costs (about ₦1,700 there
and back for ~10 km). Databases that already hold these rules get a new version of
each (the highest version is in force), and the bicycle limits in `market.vehicle_rules` and
`agents.max_km` are raised. A fresh database gets the same values from the seed.

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-04
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op

from app.core.ids import uuid7

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ACTOR = "migration:0010"
# Copies, not imports: a migration must not change when the seed does.
# Walker is the base; bicycle = walker + 10% and motorbike = bicycle + 10%, rounded to ₦50.
EDGES = (0, 2_000, 4_000, 7_000, None)


def _bands(*amounts: int) -> list[dict[str, Any]]:
    return [{"min": EDGES[i], "max": EDGES[i + 1], "amount_kobo": a} for i, a in enumerate(amounts)]


RULES: dict[str, list[dict[str, Any]]] = {
    "delivery_fee.walker": _bands(80_000, 110_000, 150_000, 200_000),
    "delivery_fee.bicycle": _bands(90_000, 120_000, 165_000, 220_000),
    "delivery_fee.motorbike": _bands(95_000, 135_000, 180_000, 240_000),
}
# (setting key, JSON path, new value, old value)
LIMITS = [
    ("market.vehicle_rules", "{bicycle,max_distance_m}", 10_000, 4_000),
    ("agents.max_km", "{bicycle}", 12, 6),
]


def upgrade() -> None:
    # One new version per zone that has the rule; nothing where it is missing (the seed adds it).
    bind = op.get_bind()
    for code, bands in RULES.items():
        rows = bind.execute(
            sa.text("SELECT zone_id, MAX(version) FROM fee_rules WHERE code = :code GROUP BY zone_id"),
            {"code": code},
        ).all()
        rule = json.dumps({"kind": "bands", "unit": "metres", "bands": bands})
        for zone_id, version in rows:
            bind.execute(
                sa.text(
                    "INSERT INTO fee_rules (id, code, version, zone_id, rule, created_by) "
                    "VALUES (:id, :code, :version, :zone_id, CAST(:rule AS jsonb), :actor)"
                ),
                {"id": uuid7(), "code": code, "version": version + 1, "zone_id": zone_id, "rule": rule, "actor": ACTOR},
            )
    for key, path, new, _old in LIMITS:
        _set(key, path, new)


def _set(key: str, path: str, value: int) -> None:
    op.get_bind().execute(
        sa.text(
            "UPDATE settings SET value = jsonb_set(value, CAST(:path AS text[]), to_jsonb(CAST(:value AS integer))) "
            "WHERE key = :key"
        ),
        {"key": key, "path": path, "value": value},
    )


def downgrade() -> None:
    op.get_bind().execute(sa.text("DELETE FROM fee_rules WHERE created_by = :actor"), {"actor": ACTOR})
    for key, path, _new, old in LIMITS:
        _set(key, path, old)
