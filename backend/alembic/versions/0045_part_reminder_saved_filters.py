"""Store named part reminder filters per user and workshop."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0045_part_reminder_saved_filters"
down_revision = "0044_part_reminder_technicians"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "part_reminder_saved_filters",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("owner_id", UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("filters", sa.JSON(), nullable=False),
        sa.UniqueConstraint("user_id", "owner_id", "name", name="uq_part_reminder_saved_filter_name"),
    )
    op.create_index("ix_part_reminder_saved_filters_owner_id", "part_reminder_saved_filters", ["owner_id"])


def downgrade() -> None:
    op.drop_table("part_reminder_saved_filters")
