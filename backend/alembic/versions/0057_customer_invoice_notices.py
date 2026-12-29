"""Store customer notifications for newly issued invoices."""

import sqlalchemy as sa
from alembic import op

revision = "0057_customer_invoice_notices"
down_revision = "0056_customer_estimate_notices"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "customer_invoice_notifications",
        sa.Column("invoice_id", sa.Uuid(), sa.ForeignKey("invoices.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("recipient_email", sa.String(320), nullable=False),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_customer_invoice_notifications_recipient_email", "customer_invoice_notifications", ["recipient_email"])


def downgrade() -> None:
    op.drop_table("customer_invoice_notifications")
