"""Store account password hashes and password attempt limits."""

import sqlalchemy as sa
from alembic import op

revision = "0032_account_passwords"
down_revision = "0031_work_order_requests"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("password_hash", sa.String(200)))
    op.add_column("users", sa.Column("password_failed_attempts", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("users", sa.Column("password_retry_after", sa.DateTime(timezone=True)))


def downgrade() -> None:
    op.drop_column("users", "password_retry_after")
    op.drop_column("users", "password_failed_attempts")
    op.drop_column("users", "password_hash")
