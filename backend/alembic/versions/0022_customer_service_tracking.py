"""Add customer-facing delivery dates and service updates."""

import sqlalchemy as sa
from alembic import op

revision = "0022_customer_service_tracking"
down_revision = "0021_photos_and_team"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("work_orders", sa.Column("expected_delivery_on", sa.Date()))
    op.add_column("work_orders", sa.Column("customer_update_note", sa.String(600)))
    op.add_column("work_orders", sa.Column("customer_updated_at", sa.DateTime(timezone=True)))


def downgrade():
    op.drop_column("work_orders", "customer_updated_at")
    op.drop_column("work_orders", "customer_update_note")
    op.drop_column("work_orders", "expected_delivery_on")
