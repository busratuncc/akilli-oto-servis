"""Remember work order submissions across client retries."""

import sqlalchemy as sa
from alembic import op

revision = "0031_work_order_requests"
down_revision = "0030_repeat_fault_reason"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "work_order_creation_requests",
        sa.Column("owner_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("request_id", sa.Uuid(), primary_key=True),
        sa.Column("payload_hash", sa.String(64), nullable=False),
        sa.Column("work_order_id", sa.Uuid(), sa.ForeignKey("work_orders.id", ondelete="CASCADE"), nullable=False, unique=True),
    )


def downgrade():
    op.drop_table("work_order_creation_requests")
