"""Add estimate deposits, customer payment challenges and delivery tracking."""

import sqlalchemy as sa
from alembic import op

revision = "0016_estimate_payments"
down_revision = "0015_technicians"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("work_orders", sa.Column("delivered_at", sa.DateTime(timezone=True)))
    op.add_column("estimates", sa.Column("deposit_mode", sa.String(12), nullable=False, server_default="percent"))
    for name in ("deposit_value", "deposit_required"):
        op.add_column("estimates", sa.Column(name, sa.Numeric(12, 2), nullable=False, server_default="0"))
    op.add_column("estimates", sa.Column("deposit_due_at", sa.DateTime(timezone=True)))

    for table in ("payments", "card_payment_challenges"):
        op.add_column(table, sa.Column("estimate_id", sa.Uuid()))
        op.create_foreign_key(
            f"fk_{table}_estimate_id", table, "estimates", ["estimate_id"], ["id"], ondelete="CASCADE"
        )
        op.alter_column(table, "invoice_id", existing_type=sa.Uuid(), nullable=True)
        op.create_check_constraint(
            f"ck_{table}_payment_target", table, "invoice_id IS NOT NULL OR estimate_id IS NOT NULL"
        )
    op.create_unique_constraint("uq_payments_estimate_id", "payments", ["estimate_id"])
    op.create_index("ix_card_payment_challenges_estimate_id", "card_payment_challenges", ["estimate_id"])


def downgrade() -> None:
    # A deposit that has not yet been applied to an invoice cannot be represented in the old schema.
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM payments WHERE invoice_id IS NULL)
               OR EXISTS (SELECT 1 FROM work_orders WHERE delivered_at IS NOT NULL) THEN
                RAISE EXCEPTION 'Resolve deposits and retain delivery records before downgrading';
            END IF;
        END $$;
    """)
    op.execute("DELETE FROM card_payment_challenges WHERE invoice_id IS NULL")
    op.drop_index("ix_card_payment_challenges_estimate_id", table_name="card_payment_challenges")
    op.drop_constraint("uq_payments_estimate_id", "payments", type_="unique")
    for table in ("card_payment_challenges", "payments"):
        op.drop_constraint(f"ck_{table}_payment_target", table, type_="check")
        op.drop_constraint(f"fk_{table}_estimate_id", table, type_="foreignkey")
        op.drop_column(table, "estimate_id")
        op.alter_column(table, "invoice_id", existing_type=sa.Uuid(), nullable=False)
    for name in ("deposit_due_at", "deposit_required", "deposit_value", "deposit_mode"):
        op.drop_column("estimates", name)
    op.drop_column("work_orders", "delivered_at")
