"""Record the latest supplier date change for a part order."""

import sqlalchemy as sa
from alembic import op

revision = "0041_part_order_schedule"
down_revision = "0040_work_order_handover_details"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("part_orders", sa.Column("previous_expected_on", sa.Date(), nullable=True))
    op.add_column("part_orders", sa.Column("schedule_version", sa.Integer(), nullable=False, server_default="0"))


def downgrade() -> None:
    op.drop_column("part_orders", "schedule_version")
    op.drop_column("part_orders", "previous_expected_on")
