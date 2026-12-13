"""Link repair appointments to their work orders."""

import sqlalchemy as sa
from alembic import op

revision = "0017_appointment_work_order"
down_revision = "0016_estimate_payments"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("appointments", sa.Column("work_order_id", sa.Uuid()))
    op.create_foreign_key(
        "fk_appointments_work_order_id",
        "appointments", "work_orders", ["work_order_id"], ["id"], ondelete="RESTRICT",
    )
    op.create_index("ix_appointments_work_order_id", "appointments", ["work_order_id"])


def downgrade() -> None:
    op.drop_index("ix_appointments_work_order_id", table_name="appointments")
    op.drop_constraint("fk_appointments_work_order_id", "appointments", type_="foreignkey")
    op.drop_column("appointments", "work_order_id")
