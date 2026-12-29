"""Store customer notifications for service status changes."""

import sqlalchemy as sa
from alembic import op

revision = "0059_customer_service_notices"
down_revision = "0058_customer_payment_notices"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "customer_service_status_notifications",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("work_order_id", sa.Uuid(), sa.ForeignKey("work_orders.id", ondelete="CASCADE"), nullable=False),
        sa.Column("recipient_email", sa.String(320), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("changed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
    )
    for column in ("work_order_id", "recipient_email"):
        op.create_index(f"ix_customer_service_status_notifications_{column}", "customer_service_status_notifications", [column])


def downgrade() -> None:
    op.drop_table("customer_service_status_notifications")
