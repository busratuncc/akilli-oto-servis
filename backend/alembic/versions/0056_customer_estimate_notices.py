"""Store unread notices for customers when a workshop shares an estimate."""

import sqlalchemy as sa
from alembic import op

revision = "0056_customer_estimate_notices"
down_revision = "0055_estimate_decision_receipts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "customer_estimate_notifications",
        sa.Column("estimate_id", sa.Uuid(), sa.ForeignKey("estimates.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("recipient_email", sa.String(320), nullable=False),
        sa.Column("shared_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_customer_estimate_notifications_recipient_email", "customer_estimate_notifications", ["recipient_email"])


def downgrade() -> None:
    op.drop_table("customer_estimate_notifications")
