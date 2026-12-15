"""Reserve inventory by approved estimate until invoicing or cancellation."""

import sqlalchemy as sa
from alembic import op

revision = "0027_stock_reservations"
down_revision = "0026_evaluation_query_kind"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "stock_reservations",
        sa.Column("estimate_id", sa.Uuid(), sa.ForeignKey("estimates.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("part_id", sa.Uuid(), sa.ForeignKey("inventory_parts.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("quantity", sa.Numeric(12, 2), nullable=False),
        sa.CheckConstraint("quantity > 0", name="ck_stock_reservations_positive"),
    )
    op.create_index("ix_stock_reservations_part_id", "stock_reservations", ["part_id"])


def downgrade():
    op.drop_table("stock_reservations")
