"""Allow one default notification filter per customer account."""

import sqlalchemy as sa
from alembic import op

revision = "0065_customer_notice_default"
down_revision = "0064_customer_notice_filters"
branch_labels = None
depends_on = None

TABLE = "customer_notice_saved_filters"
INDEX = "uq_customer_notice_default_filter"


def upgrade() -> None:
    op.add_column(TABLE, sa.Column("is_default", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.create_index(INDEX, TABLE, ["account_id"], unique=True,
                    postgresql_where=sa.text("is_default"), sqlite_where=sa.text("is_default"))


def downgrade() -> None:
    op.drop_index(INDEX, table_name=TABLE)
    op.drop_column(TABLE, "is_default")
