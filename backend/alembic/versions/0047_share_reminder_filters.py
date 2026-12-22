"""Allow saved reminder filters to be shared within a workshop."""

import sqlalchemy as sa
from alembic import op

revision = "0047_share_reminder_filters"
down_revision = "0046_part_reminder_default"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("part_reminder_saved_filters", sa.Column(
        "is_shared", sa.Boolean(), server_default=sa.false(), nullable=False,
    ))


def downgrade() -> None:
    op.drop_column("part_reminder_saved_filters", "is_shared")
