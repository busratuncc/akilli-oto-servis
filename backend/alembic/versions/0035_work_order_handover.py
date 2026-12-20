"""Store who handed over each vehicle."""

import sqlalchemy as sa
from alembic import op

revision = "0035_work_order_handover"
down_revision = "0034_workshop_delivery_time"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("work_orders", sa.Column("delivered_by_id", sa.Uuid()))
    op.add_column("work_orders", sa.Column("delivered_by_name", sa.String(120)))
    op.create_foreign_key(
        "fk_work_orders_delivered_by_id", "work_orders", "users", ["delivered_by_id"], ["id"], ondelete="SET NULL",
    )
    op.create_index("ix_work_orders_delivered_at", "work_orders", ["delivered_at"])


def downgrade() -> None:
    op.drop_index("ix_work_orders_delivered_at", table_name="work_orders")
    op.drop_constraint("fk_work_orders_delivered_by_id", "work_orders", type_="foreignkey")
    op.drop_column("work_orders", "delivered_by_name")
    op.drop_column("work_orders", "delivered_by_id")
