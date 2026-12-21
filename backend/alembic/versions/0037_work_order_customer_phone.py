"""Store an optional customer phone number on each intake."""

import sqlalchemy as sa
from alembic import op

revision = "0037_work_order_customer_phone"
down_revision = "0036_delivery_delay"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("work_orders", sa.Column("customer_phone", sa.String(16), nullable=True))


def downgrade() -> None:
    op.drop_column("work_orders", "customer_phone")
