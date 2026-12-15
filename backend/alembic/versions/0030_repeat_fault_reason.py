"""Store the mechanic's reason for a repeat repair."""

import sqlalchemy as sa
from alembic import op

revision = "0030_repeat_fault_reason"
down_revision = "0029_speech_obd_corrections"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("repeat_fault_reviews", sa.Column("repeat_reason", sa.Text()))


def downgrade():
    op.drop_column("repeat_fault_reviews", "repeat_reason")
