"""Keep the current customer notification when a vehicle is ready for pickup."""

import sqlalchemy as sa
from alembic import op

revision = "0061_customer_pickup_notices"
down_revision = "0060_customer_delivery_notices"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "customer_pickup_notifications",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("work_order_id", sa.Uuid(), sa.ForeignKey("work_orders.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("recipient_email", sa.String(320), nullable=False),
        sa.Column("ready_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_customer_pickup_notifications_recipient_email", "customer_pickup_notifications", ["recipient_email"])


def downgrade() -> None:
    op.drop_table("customer_pickup_notifications")
