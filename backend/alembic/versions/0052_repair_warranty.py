"""Record repair warranty terms and decisions for confirmed returns."""

import sqlalchemy as sa
from alembic import op

revision = "0052_repair_warranty"
down_revision = "0051_work_order_profit"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "repair_warranty_terms",
        sa.Column("work_order_id", sa.Uuid(), sa.ForeignKey("work_orders.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("part_valid_until", sa.Date()),
        sa.Column("part_terms", sa.Text()),
        sa.Column("labor_valid_until", sa.Date()),
        sa.Column("labor_terms", sa.Text()),
        sa.Column("revision", sa.Integer(), nullable=False),
    )
    op.create_table(
        "return_warranty_decisions",
        sa.Column("work_order_id", sa.Uuid(), sa.ForeignKey("repeat_fault_reviews.work_order_id", ondelete="CASCADE"), primary_key=True),
        sa.Column("previous_order_id", sa.Uuid(), sa.ForeignKey("work_orders.id", ondelete="CASCADE"), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("decided_by_name", sa.String(120), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("terms_revision", sa.Integer(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.CheckConstraint("status in ('covered', 'partial', 'not_covered', 'under_review')", name="ck_return_warranty_status"),
    )


def downgrade() -> None:
    op.drop_table("return_warranty_decisions")
    op.drop_table("repair_warranty_terms")
