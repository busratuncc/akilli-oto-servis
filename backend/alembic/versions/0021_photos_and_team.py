"""Add work order photos and email-bound workshop memberships."""

import sqlalchemy as sa
from alembic import op

revision = "0021_photos_and_team"
down_revision = "0020_extras_refunds"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "work_order_photos",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("work_order_id", sa.Uuid(), sa.ForeignKey("work_orders.id", ondelete="CASCADE"), nullable=False),
        sa.Column("uploader_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("inspection_item_id", sa.Uuid(), sa.ForeignKey("inspection_items.id", ondelete="SET NULL")),
        sa.Column("stage", sa.String(8), nullable=False),
        sa.Column("caption", sa.String(240)),
        sa.Column("shared_with_customer", sa.Boolean(), nullable=False),
        sa.Column("image", sa.LargeBinary(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_work_order_photos_work_order_id", "work_order_photos", ["work_order_id"])
    op.create_table(
        "team_memberships",
        sa.Column("member_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("owner_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("role", sa.String(16), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_team_memberships_owner_id", "team_memberships", ["owner_id"])
    op.create_table(
        "team_invitations",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("owner_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("role", sa.String(16), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_team_invitations_owner_id", "team_invitations", ["owner_id"])
    op.add_column("audit_events", sa.Column("actor_id", sa.Uuid()))
    op.create_foreign_key("fk_audit_actor", "audit_events", "users", ["actor_id"], ["id"], ondelete="SET NULL")


def downgrade():
    op.drop_constraint("fk_audit_actor", "audit_events", type_="foreignkey")
    op.drop_column("audit_events", "actor_id")
    op.drop_table("team_invitations")
    op.drop_table("team_memberships")
    op.drop_table("work_order_photos")
