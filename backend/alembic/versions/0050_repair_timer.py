"""Track active repair and waiting time on work orders."""

import sqlalchemy as sa
from alembic import op

revision = "0050_repair_timer"
down_revision = "0049_delivery_timing"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("work_orders", sa.Column("repair_timer_revision", sa.Integer(), server_default="0", nullable=False))
    op.add_column("work_orders", sa.Column("repair_timer_since", sa.DateTime(timezone=True)))
    op.add_column("work_orders", sa.Column("repair_timer_wait_reason", sa.String(32)))
    op.add_column("work_orders", sa.Column("active_repair_ms", sa.BigInteger(), server_default="0", nullable=False))
    op.add_column("work_orders", sa.Column("repair_wait_ms", sa.BigInteger(), server_default="0", nullable=False))


def downgrade() -> None:
    for column in ("repair_wait_ms", "active_repair_ms", "repair_timer_wait_reason", "repair_timer_since", "repair_timer_revision"):
        op.drop_column("work_orders", column)
