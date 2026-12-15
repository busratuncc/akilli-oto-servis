"""Store confirmed corrections of spoken OBD codes."""

import sqlalchemy as sa
from alembic import op

revision = "0029_speech_obd_corrections"
down_revision = "0028_maintenance_and_parts"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "speech_obd_corrections",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("owner_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("recording_id", sa.Uuid(), nullable=False),
        sa.Column("candidate_start", sa.Integer(), nullable=False),
        sa.Column("original_fragment", sa.Text(), nullable=False),
        sa.Column("original_suffix", sa.String(4), nullable=False),
        sa.Column("confirmed_code", sa.String(5), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("owner_id", "recording_id", "candidate_start", name="uq_speech_obd_candidate"),
    )


def downgrade():
    op.drop_table("speech_obd_corrections")
