"""Link maintenance appointments and track purchased parts."""

import sqlalchemy as sa
from alembic import op

revision = "0028_maintenance_and_parts"
down_revision = "0027_stock_reservations"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("maintenance_reminders", sa.Column("completed_mileage", sa.Integer()))
    op.add_column("appointments", sa.Column("maintenance_reminder_id", sa.Uuid()))
    op.create_foreign_key(
        "fk_appointments_maintenance_reminder", "appointments", "maintenance_reminders",
        ["maintenance_reminder_id"], ["id"], ondelete="SET NULL",
    )
    op.create_index("ix_appointments_maintenance_reminder_id", "appointments", ["maintenance_reminder_id"])
    op.create_index(
        "uq_appointments_open_reminder", "appointments", ["maintenance_reminder_id"],
        unique=True, postgresql_where=sa.text("status NOT IN ('cancelled', 'no_show')"),
    )
    op.create_table(
        "part_orders",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("work_order_id", sa.Uuid(), sa.ForeignKey("work_orders.id", ondelete="CASCADE"), nullable=False),
        sa.Column("part_id", sa.Uuid(), sa.ForeignKey("inventory_parts.id", ondelete="CASCADE"), nullable=False),
        sa.Column("supplier", sa.String(120), nullable=False),
        sa.Column("expected_on", sa.Date(), nullable=False),
        sa.Column("quantity", sa.Numeric(12, 2), nullable=False),
        sa.Column("unit", sa.String(20), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("quantity > 0", name="ck_part_orders_positive"),
    )
    op.create_index("ix_part_orders_work_order_id", "part_orders", ["work_order_id"])
    op.create_index("ix_part_orders_part_id", "part_orders", ["part_id"])


def downgrade():
    op.drop_table("part_orders")
    op.drop_index("uq_appointments_open_reminder", table_name="appointments")
    op.drop_index("ix_appointments_maintenance_reminder_id", table_name="appointments")
    op.drop_constraint("fk_appointments_maintenance_reminder", "appointments", type_="foreignkey")
    op.drop_column("appointments", "maintenance_reminder_id")
    op.drop_column("maintenance_reminders", "completed_mileage")
