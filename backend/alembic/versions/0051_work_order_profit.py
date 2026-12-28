"""Store per-order labor rates and historical invoice part costs."""

import sqlalchemy as sa
from alembic import op

revision = "0051_work_order_profit"
down_revision = "0050_repair_timer"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("work_orders", sa.Column("hourly_labor_cost", sa.Numeric(12, 2)))
    op.add_column("invoice_line_items", sa.Column("part_unit_cost", sa.Numeric(12, 2)))


def downgrade() -> None:
    op.drop_column("invoice_line_items", "part_unit_cost")
    op.drop_column("work_orders", "hourly_labor_cost")
