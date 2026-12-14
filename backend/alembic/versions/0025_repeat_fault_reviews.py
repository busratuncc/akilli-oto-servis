"""Store workshop decisions about possible repeat faults."""

import sqlalchemy as sa
from alembic import op

revision = "0025_repeat_fault_reviews"
down_revision = "0024_archive_vehicles"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "repeat_fault_reviews",
        sa.Column("work_order_id", sa.Uuid(), sa.ForeignKey("work_orders.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("previous_order_id", sa.Uuid(), sa.ForeignKey("work_orders.id", ondelete="CASCADE"), nullable=False),
        sa.Column("reviewer_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("decision", sa.String(10), nullable=False),
        sa.Column("matched_codes", sa.JSON(), nullable=False),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("decision in ('confirmed', 'separate')", name="ck_repeat_fault_decision"),
        sa.CheckConstraint("work_order_id <> previous_order_id", name="ck_repeat_fault_distinct_orders"),
    )
    op.create_index("ix_repeat_fault_reviews_previous_order_id", "repeat_fault_reviews", ["previous_order_id"])


def downgrade():
    op.drop_table("repeat_fault_reviews")
