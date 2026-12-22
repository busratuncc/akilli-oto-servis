"""Preserve part notices and attribute the first read to a workshop account."""

import sqlalchemy as sa
from alembic import op

revision = "0043_part_notification_reads"
down_revision = "0042_part_ready_notifications"
branch_labels = None
depends_on = None

TABLE = "part_ready_notifications"


def upgrade() -> None:
    op.add_column(TABLE, sa.Column("is_current", sa.Boolean(), server_default=sa.true(), nullable=False))
    op.add_column(TABLE, sa.Column("read_by_id", sa.Uuid(), nullable=True))
    op.add_column(TABLE, sa.Column("read_by_name", sa.String(120), nullable=True))
    op.create_foreign_key("fk_part_notice_reader", TABLE, "users", ["read_by_id"], ["id"], ondelete="SET NULL")
    op.drop_constraint("part_ready_notifications_pkey", TABLE, type_="primary")
    op.drop_constraint("part_ready_notifications_receipt_id_key", TABLE, type_="unique")
    op.create_primary_key("part_ready_notifications_pkey", TABLE, ["receipt_id"])
    op.create_index("ix_part_ready_notifications_work_order_id", TABLE, ["work_order_id"])
    op.create_index("uq_part_notice_current_work_order", TABLE, ["work_order_id"], unique=True, postgresql_where=sa.text("is_current"))


def downgrade() -> None:
    op.execute(sa.text("DELETE FROM part_ready_notifications WHERE NOT is_current"))
    op.drop_index("uq_part_notice_current_work_order", table_name=TABLE)
    op.drop_index("ix_part_ready_notifications_work_order_id", table_name=TABLE)
    op.drop_constraint("part_ready_notifications_pkey", TABLE, type_="primary")
    op.create_primary_key("part_ready_notifications_pkey", TABLE, ["work_order_id"])
    op.create_unique_constraint("part_ready_notifications_receipt_id_key", TABLE, ["receipt_id"])
    op.drop_constraint("fk_part_notice_reader", TABLE, type_="foreignkey")
    op.drop_column(TABLE, "read_by_name")
    op.drop_column(TABLE, "read_by_id")
    op.drop_column(TABLE, "is_current")
