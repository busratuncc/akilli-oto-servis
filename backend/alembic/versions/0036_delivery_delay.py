"""Store delivery delays and customer tracking visibility."""

import sqlalchemy as sa
from alembic import op

revision = "0036_delivery_delay"
down_revision = "0035_work_order_handover"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("work_orders", sa.Column("delivery_delay_reason", sa.String(600)))
    op.add_column("work_orders", sa.Column("customer_show_delivery_date", sa.Boolean(), nullable=False, server_default=sa.true()))
    op.add_column("work_orders", sa.Column("customer_show_delivery_time", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("work_orders", sa.Column("customer_show_note", sa.Boolean(), nullable=False, server_default=sa.true()))
    op.add_column("work_orders", sa.Column("customer_visible_updated_at", sa.DateTime(timezone=True)))
    op.execute("UPDATE work_orders SET customer_visible_updated_at = customer_updated_at WHERE customer_updated_at IS NOT NULL")


def downgrade() -> None:
    op.drop_column("work_orders", "customer_visible_updated_at")
    op.drop_column("work_orders", "customer_show_note")
    op.drop_column("work_orders", "customer_show_delivery_time")
    op.drop_column("work_orders", "customer_show_delivery_date")
    op.drop_column("work_orders", "delivery_delay_reason")
