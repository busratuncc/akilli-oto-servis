"""Keep technician-verified work-order revisions alongside the first extraction."""

import sqlalchemy as sa
from alembic import op

revision = "0018_work_order_reviews"
down_revision = "0017_appointment_work_order"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("work_orders", sa.Column("mileage", sa.Integer()))
    op.create_index("ix_ai_extractions_work_order_id", "ai_extractions", ["work_order_id"])
    op.create_table(
        "work_order_reviews",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("extraction_id", sa.Uuid(), sa.ForeignKey("ai_extractions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("reviewer_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("verified_fields", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_work_order_reviews_extraction_id", "work_order_reviews", ["extraction_id"])


def downgrade() -> None:
    op.drop_table("work_order_reviews")
    op.drop_index("ix_ai_extractions_work_order_id", table_name="ai_extractions")
    op.drop_column("work_orders", "mileage")
