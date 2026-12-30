"""Allow customers to mark a notice unread without losing its history."""

import sqlalchemy as sa
from alembic import op

revision = "0063_customer_notice_unread"
down_revision = "0062_customer_notice_history"
branch_labels = None
depends_on = None

ARCHIVE = "archived_customer_notifications"
CURRENT = (
    "customer_estimate_notifications",
    "customer_delivery_plan_notifications",
    "customer_pickup_notifications",
)


def upgrade() -> None:
    for table in CURRENT:
        op.add_column(table, sa.Column("keep_in_history", sa.Boolean(), nullable=False, server_default=sa.false()))
    with op.batch_alter_table(ARCHIVE) as batch:
        batch.alter_column("read_at", existing_type=sa.DateTime(timezone=True), nullable=True)


def downgrade() -> None:
    archive = sa.table(ARCHIVE, sa.column("read_at"), sa.column("occurred_at"))
    op.execute(archive.update().where(archive.c.read_at.is_(None)).values(read_at=archive.c.occurred_at))
    with op.batch_alter_table(ARCHIVE) as batch:
        batch.alter_column("read_at", existing_type=sa.DateTime(timezone=True), nullable=False)
    for table in reversed(CURRENT):
        op.drop_column(table, "keep_in_history")
