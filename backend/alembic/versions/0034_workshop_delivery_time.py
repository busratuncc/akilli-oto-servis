"""Record the workshop's planned pickup time."""

import sqlalchemy as sa
from alembic import op

revision = "0034_workshop_delivery_time"
down_revision = "0033_password_reset_codes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("work_orders", sa.Column("expected_delivery_time", sa.Time(), nullable=True))


def downgrade() -> None:
    op.drop_column("work_orders", "expected_delivery_time")
