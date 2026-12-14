"""Store the date when a vehicle was archived."""

import sqlalchemy as sa
from alembic import op

revision = "0024_archive_vehicles"
down_revision = "0023_line_item_vat"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("vehicles", sa.Column("archived_at", sa.DateTime(timezone=True)))


def downgrade():
    op.drop_column("vehicles", "archived_at")
