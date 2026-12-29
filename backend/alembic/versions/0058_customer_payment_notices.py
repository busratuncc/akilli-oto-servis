"""Keep customer notifications for payments recorded against invoices."""

import sqlalchemy as sa
from alembic import op

revision = "0058_customer_payment_notices"
down_revision = "0057_customer_invoice_notices"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "customer_invoice_payment_notifications",
        sa.Column("payment_id", sa.Uuid(), sa.ForeignKey("payments.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("recipient_email", sa.String(320), nullable=False),
        sa.Column("balance_due", sa.Numeric(12, 2), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_customer_invoice_payment_notifications_recipient_email",
        "customer_invoice_payment_notifications", ["recipient_email"],
    )


def downgrade() -> None:
    op.drop_table("customer_invoice_payment_notifications")
