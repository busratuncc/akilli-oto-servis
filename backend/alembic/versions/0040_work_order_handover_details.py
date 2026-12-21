"""Keep the customer-facing details recorded at handover."""

import sqlalchemy as sa
from alembic import op

revision = "0040_work_order_handover_details"
down_revision = "0039_daily_cash_counts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("work_orders", sa.Column("handover_details", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("work_orders", "handover_details")
