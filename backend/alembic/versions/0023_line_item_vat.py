"""Allow each estimate and invoice line to use its own VAT rate."""

import sqlalchemy as sa
from alembic import op

revision = "0023_line_item_vat"
down_revision = "0022_customer_service_tracking"
branch_labels = None
depends_on = None


def upgrade():
    for table in ("estimate_line_items", "estimate_extras", "invoice_line_items"):
        op.add_column(table, sa.Column("tax_rate", sa.Numeric(5, 2)))
    op.add_column(
        "invoice_line_items",
        sa.Column("discount_eligible", sa.Boolean(), server_default=sa.true(), nullable=False),
    )


def downgrade():
    op.drop_column("invoice_line_items", "discount_eligible")
    for table in ("invoice_line_items", "estimate_extras", "estimate_line_items"):
        op.drop_column(table, "tax_rate")
