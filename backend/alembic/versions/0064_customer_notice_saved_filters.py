"""Store named notification filters per customer account."""

import sqlalchemy as sa
from alembic import op

revision = "0064_customer_notice_filters"
down_revision = "0063_customer_notice_unread"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "customer_notice_saved_filters",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("account_id", sa.Uuid(), sa.ForeignKey("customer_accounts.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("name_key", sa.String(240), nullable=False),
        sa.Column("filters", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("account_id", "name_key", name="uq_customer_notice_filter_name"),
    )


def downgrade() -> None:
    op.drop_table("customer_notice_saved_filters")
