"""Keep the read state of estimate decisions per workshop account."""

import sqlalchemy as sa
from alembic import op

revision = "0055_estimate_decision_receipts"
down_revision = "0054_work_order_customer_email"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "estimate_decision_read_receipts",
        sa.Column("event_id", sa.Uuid(), sa.ForeignKey("audit_events.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_estimate_decision_read_receipts_user_id", "estimate_decision_read_receipts", ["user_id"])


def downgrade() -> None:
    op.drop_table("estimate_decision_read_receipts")
