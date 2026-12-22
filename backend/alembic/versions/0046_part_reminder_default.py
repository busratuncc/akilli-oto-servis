"""Allow one default saved reminder filter per workshop and user."""

import sqlalchemy as sa
from alembic import op

revision = "0046_part_reminder_default"
down_revision = "0045_part_reminder_saved_filters"
branch_labels = None
depends_on = None

TABLE = "part_reminder_saved_filters"
INDEX = "uq_part_reminder_default_filter"


def upgrade() -> None:
    op.add_column(TABLE, sa.Column("is_default", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.create_index(INDEX, TABLE, ["user_id", "owner_id"], unique=True,
                    postgresql_where=sa.text("is_default"), sqlite_where=sa.text("is_default"))


def downgrade() -> None:
    op.drop_index(INDEX, table_name=TABLE)
    op.drop_column(TABLE, "is_default")
