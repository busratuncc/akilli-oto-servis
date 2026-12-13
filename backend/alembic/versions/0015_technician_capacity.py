"""Add technician identities, assignments and labor capacity fields.

Revision ID: 0015_technicians
Revises: 0014_order_times
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0015_technicians"
down_revision: Union[str, None] = "0014_order_times"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "technicians",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("owner_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("full_name", sa.String(length=120), nullable=False),
        sa.Column("normalized_name", sa.String(length=120), nullable=False),
        sa.Column("specialty", sa.String(length=120), nullable=True),
        sa.Column("phone", sa.String(length=24), nullable=True),
        sa.Column("weekly_capacity_hours", sa.Numeric(5, 2), nullable=False, server_default="40"),
        sa.Column("color", sa.String(length=7), nullable=False, server_default="#3468D4"),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("owner_id", "normalized_name", name="uq_technicians_owner_name"),
    )
    op.create_index("ix_technicians_owner_id", "technicians", ["owner_id"])
    op.create_index("ix_technicians_active", "technicians", ["active"])

    op.add_column("appointments", sa.Column("technician_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_appointments_technician_id",
        "appointments",
        "technicians",
        ["technician_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_appointments_technician_id", "appointments", ["technician_id"])

    op.add_column("work_orders", sa.Column("technician_id", sa.Uuid(), nullable=True))
    op.add_column("work_orders", sa.Column("estimated_labor_hours", sa.Numeric(6, 2), nullable=True))
    op.add_column("work_orders", sa.Column("actual_labor_hours", sa.Numeric(6, 2), nullable=True))
    op.create_foreign_key(
        "fk_work_orders_technician_id",
        "work_orders",
        "technicians",
        ["technician_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_work_orders_technician_id", "work_orders", ["technician_id"])

    # Preserve legacy appointment assignments without merging unrelated accounts.
    op.execute(
        """
        INSERT INTO technicians (id, owner_id, full_name, normalized_name, specialty, weekly_capacity_hours, color, active)
        SELECT gen_random_uuid(), owner_id, display_name, lower(display_name), NULL, 40, '#3468D4', true
        FROM (
            SELECT DISTINCT ON (owner_id, lower(trim(assigned_technician)))
                owner_id,
                trim(assigned_technician) AS display_name
            FROM appointments
            WHERE assigned_technician IS NOT NULL AND trim(assigned_technician) <> ''
            ORDER BY owner_id, lower(trim(assigned_technician)), created_at
        ) AS legacy_names
        """
    )
    op.execute(
        """
        UPDATE appointments AS appointment
        SET technician_id = technician.id
        FROM technicians AS technician
        WHERE appointment.owner_id = technician.owner_id
          AND lower(trim(appointment.assigned_technician)) = technician.normalized_name
        """
    )


def downgrade() -> None:
    op.drop_index("ix_work_orders_technician_id", table_name="work_orders")
    op.drop_constraint("fk_work_orders_technician_id", "work_orders", type_="foreignkey")
    op.drop_column("work_orders", "actual_labor_hours")
    op.drop_column("work_orders", "estimated_labor_hours")
    op.drop_column("work_orders", "technician_id")
    op.drop_index("ix_appointments_technician_id", table_name="appointments")
    op.drop_constraint("fk_appointments_technician_id", "appointments", type_="foreignkey")
    op.drop_column("appointments", "technician_id")
    op.drop_index("ix_technicians_active", table_name="technicians")
    op.drop_index("ix_technicians_owner_id", table_name="technicians")
    op.drop_table("technicians")
