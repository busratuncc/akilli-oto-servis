"""Link technicians to accounts and store the latest parts-ready notice."""

import sqlalchemy as sa
from alembic import op

revision = "0042_part_ready_notifications"
down_revision = "0041_part_order_schedule"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("technicians", sa.Column("notification_user_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_technicians_notification_user", "technicians", "users",
        ["notification_user_id"], ["id"], ondelete="SET NULL",
    )
    op.create_unique_constraint("uq_technicians_notification_user", "technicians", ["owner_id", "notification_user_id"])
    op.create_table(
        "part_ready_notifications",
        sa.Column("work_order_id", sa.Uuid(), sa.ForeignKey("work_orders.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("receipt_id", sa.Uuid(), sa.ForeignKey("part_orders.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("read_at", sa.DateTime(timezone=True)),
    )


def downgrade() -> None:
    op.drop_table("part_ready_notifications")
    op.drop_constraint("uq_technicians_notification_user", "technicians", type_="unique")
    op.drop_constraint("fk_technicians_notification_user", "technicians", type_="foreignkey")
    op.drop_column("technicians", "notification_user_id")
