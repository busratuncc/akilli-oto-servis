"""Keep sign-in and password-reset codes separate."""

import sqlalchemy as sa
from alembic import op

revision = "0033_password_reset_codes"
down_revision = "0032_account_passwords"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "otp_challenges",
        sa.Column("purpose", sa.String(16), nullable=False, server_default="login"),
    )


def downgrade() -> None:
    op.execute("DELETE FROM otp_challenges WHERE purpose = 'password_reset'")
    op.drop_column("otp_challenges", "purpose")
