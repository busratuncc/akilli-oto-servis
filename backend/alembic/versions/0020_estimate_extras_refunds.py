"""Persist customer decisions for extra costs and test-bank deposit refunds."""

import sqlalchemy as sa
from alembic import op

revision = "0020_extras_refunds"
down_revision = "0019_speech_evaluation"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "estimate_extras",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("estimate_id", sa.Uuid(), sa.ForeignKey("estimates.id", ondelete="CASCADE"), nullable=False),
        sa.Column("inventory_part_id", sa.Uuid(), sa.ForeignKey("inventory_parts.id", ondelete="SET NULL")),
        sa.Column("item_type", sa.String(20), nullable=False),
        sa.Column("description", sa.String(240), nullable=False),
        sa.Column("reason", sa.String(1000), nullable=False),
        sa.Column("quantity", sa.Numeric(10, 2), nullable=False),
        sa.Column("unit_price", sa.Numeric(12, 2), nullable=False),
        sa.Column("line_total", sa.Numeric(12, 2), nullable=False),
        sa.Column("charged_amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_estimate_extras_estimate_id", "estimate_extras", ["estimate_id"])
    op.create_table(
        "deposit_refunds",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("payment_id", sa.Uuid(), sa.ForeignKey("payments.id", ondelete="RESTRICT"), nullable=False, unique=True),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("reason", sa.String(1000), nullable=False),
        sa.Column("reference", sa.String(40), nullable=False, unique=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )


def downgrade():
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM deposit_refunds) OR EXISTS (SELECT 1 FROM estimate_extras) THEN
                RAISE EXCEPTION 'Retain extra cost and refund records before downgrading';
            END IF;
        END $$;
    """)
    op.drop_table("deposit_refunds")
    op.drop_table("estimate_extras")
