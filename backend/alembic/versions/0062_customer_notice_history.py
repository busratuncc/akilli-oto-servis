"""Retain read customer notices when a new update replaces them."""

import sqlalchemy as sa
from alembic import op

revision = "0062_customer_notice_history"
down_revision = "0061_customer_pickup_notices"
branch_labels = None
depends_on = None

TABLE = "archived_customer_notifications"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("work_order_id", sa.Uuid(), sa.ForeignKey("work_orders.id", ondelete="CASCADE"), nullable=False),
        sa.Column("estimate_id", sa.Uuid(), sa.ForeignKey("estimates.id", ondelete="CASCADE")),
        sa.Column("recipient_email", sa.String(320), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=False),
    )
    for column in ("work_order_id", "recipient_email"):
        op.create_index(f"ix_{TABLE}_{column}", TABLE, [column])


def downgrade() -> None:
    op.drop_table(TABLE)
