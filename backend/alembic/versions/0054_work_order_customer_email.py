"""Associate each service visit with the intake email address."""

import sqlalchemy as sa
from alembic import op

revision = "0054_work_order_customer_email"
down_revision = "0053_customer_portal"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("work_orders", sa.Column("customer_email", sa.String(320), nullable=True))
    op.create_index("ix_work_orders_customer_email", "work_orders", ["customer_email"])


def downgrade() -> None:
    op.drop_index("ix_work_orders_customer_email", table_name="work_orders")
    op.drop_column("work_orders", "customer_email")
