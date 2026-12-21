"""Store one cash count per workshop and day."""

import sqlalchemy as sa
from alembic import op

revision = "0039_daily_cash_counts"
down_revision = "0038_delivery_plan_revision"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "daily_cash_counts",
        sa.Column("owner_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("day", sa.Date(), primary_key=True),
        sa.Column("opening_cash", sa.Numeric(12, 2), nullable=False),
        sa.Column("counted_cash", sa.Numeric(12, 2), nullable=False),
        sa.Column("net_cash", sa.Numeric(16, 2), nullable=False),
        sa.Column("note", sa.String(1000)),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("daily_cash_counts")
