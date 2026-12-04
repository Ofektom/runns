"""Local market units (founder, 2026-12-04): an item is sold in several units, each priced on its
own and named in the city's words, never converted. In Uyo garri is sold by the cup and the
custard bucket, crayfish by the custard bucket, the half custard bucket and the heap.

Each existing item keeps its one unit as an `item_units` row (city "uyo", the usual unit), and
its observations point at it. Markets get a city. The item's unit columns move to the units.
`seed` then brings the sample catalog to the Uyo units.

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-04
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("markets", sa.Column("city", sa.String(40), nullable=False, server_default="uyo"))
    op.create_table(
        "item_units",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "item_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("price_index_items.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("city", sa.String(40), nullable=False),
        sa.Column("name", sa.String(40), nullable=False),
        sa.Column("aliases", postgresql.ARRAY(sa.Text()), nullable=False, server_default="{}"),
        sa.Column("est_weight_g", sa.Integer(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default="true"),
        sa.UniqueConstraint("item_id", "city", "name", name="uq_item_units_item_city_name"),
    )
    op.create_index("ix_item_units_item_id", "item_units", ["item_id"])
    # gen_random_uuid: a migration can't call uuid7 per row in SQL; ids only need to be unique.
    op.execute(
        """
        INSERT INTO item_units (id, item_id, city, name, aliases, est_weight_g, position, is_active)
        SELECT gen_random_uuid(), id, 'uyo', unit, unit_aliases, est_weight_g, 0, true
        FROM price_index_items
        """
    )
    op.add_column("price_observations", sa.Column("unit_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.execute("UPDATE price_observations o SET unit_id = u.id FROM item_units u WHERE u.item_id = o.item_id")
    op.alter_column("price_observations", "unit_id", nullable=False)
    op.create_foreign_key(
        "fk_price_observations_unit_id_item_units",
        "price_observations",
        "item_units",
        ["unit_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.drop_constraint("uq_price_observations_batch", "price_observations", type_="unique")
    op.create_unique_constraint(
        "uq_price_observations_unit_batch",
        "price_observations",
        ["unit_id", "market_id", "source", "import_batch"],
    )
    op.drop_index("ix_price_observations_item_market_time", table_name="price_observations")
    op.create_index(
        "ix_price_observations_unit_market_time", "price_observations", ["unit_id", "market_id", "observed_at"]
    )
    op.drop_column("price_index_items", "unit")
    op.drop_column("price_index_items", "unit_aliases")
    op.drop_column("price_index_items", "est_weight_g")


def downgrade() -> None:
    op.add_column("price_index_items", sa.Column("unit", sa.String(40), nullable=True))
    op.add_column(
        "price_index_items",
        sa.Column("unit_aliases", postgresql.ARRAY(sa.Text()), nullable=False, server_default="{}"),
    )
    op.add_column("price_index_items", sa.Column("est_weight_g", sa.Integer(), nullable=True))
    # Each item goes back to its usual unit; prices of its other units are dropped.
    op.execute(
        """
        UPDATE price_index_items i SET unit = u.name, unit_aliases = u.aliases, est_weight_g = u.est_weight_g
        FROM (
            SELECT DISTINCT ON (item_id) item_id, name, aliases, est_weight_g
            FROM item_units ORDER BY item_id, (city = 'uyo') DESC, is_active DESC, position, name
        ) u
        WHERE u.item_id = i.id
        """
    )
    op.execute("UPDATE price_index_items SET unit = 'piece', est_weight_g = 500 WHERE unit IS NULL")
    op.alter_column("price_index_items", "unit", nullable=False)
    op.alter_column("price_index_items", "est_weight_g", nullable=False)
    op.execute(
        """
        DELETE FROM price_observations o USING item_units u, price_index_items i
        WHERE u.id = o.unit_id AND i.id = u.item_id AND u.name <> i.unit
        """
    )
    op.drop_index("ix_price_observations_unit_market_time", table_name="price_observations")
    op.create_index(
        "ix_price_observations_item_market_time", "price_observations", ["item_id", "market_id", "observed_at"]
    )
    op.drop_constraint("uq_price_observations_unit_batch", "price_observations", type_="unique")
    op.create_unique_constraint(
        "uq_price_observations_batch", "price_observations", ["item_id", "market_id", "source", "import_batch"]
    )
    op.drop_constraint("fk_price_observations_unit_id_item_units", "price_observations", type_="foreignkey")
    op.drop_column("price_observations", "unit_id")
    op.drop_index("ix_item_units_item_id", table_name="item_units")
    op.drop_table("item_units")
    op.drop_column("markets", "city")
