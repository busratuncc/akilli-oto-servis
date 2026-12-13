"""Store speech evaluation transcripts and reproducible metrics."""

import sqlalchemy as sa
from alembic import op

revision = "0019_speech_evaluation"
down_revision = "0018_work_order_reviews"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "speech_evaluations",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("owner_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("sample_label", sa.String(100), nullable=False),
        sa.Column("environment", sa.String(12), nullable=False),
        sa.Column("provider", sa.String(120), nullable=False),
        sa.Column("reference", sa.Text(), nullable=False),
        sa.Column("transcript", sa.Text(), nullable=False),
        sa.Column("metrics", sa.JSON(), nullable=False),
        sa.Column("work_order_id", sa.Uuid(), sa.ForeignKey("work_orders.id", ondelete="SET NULL")),
        sa.Column("corrected_fields", sa.JSON()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_speech_evaluations_owner_id", "speech_evaluations", ["owner_id"])


def downgrade():
    op.drop_table("speech_evaluations")
