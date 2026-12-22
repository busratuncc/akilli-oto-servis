"""Remember the source and revision of new shared reminder filter copies."""

import sqlalchemy as sa
from alembic import op

revision = "0048_reminder_filter_sources"
down_revision = "0047_share_reminder_filters"
branch_labels = None
depends_on = None

TABLE = "part_reminder_saved_filters"


def upgrade() -> None:
    op.add_column(TABLE, sa.Column("revision", sa.Integer(), server_default="1", nullable=False))
    op.add_column(TABLE, sa.Column("source_filter_id", sa.Uuid(), nullable=True))
    op.add_column(TABLE, sa.Column("source_name", sa.String(80), nullable=True))
    op.add_column(TABLE, sa.Column("source_revision", sa.Integer(), nullable=True))


def downgrade() -> None:
    for column in ("source_revision", "source_name", "source_filter_id", "revision"):
        op.drop_column(TABLE, column)
