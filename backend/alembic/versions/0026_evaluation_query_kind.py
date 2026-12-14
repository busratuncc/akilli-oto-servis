"""Add categories for evaluating different kinds of search queries."""

import sqlalchemy as sa
from alembic import op

revision = "0026_evaluation_query_kind"
down_revision = "0025_repeat_fault_reviews"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("evaluation_queries", sa.Column("query_kind", sa.String(16), server_default="general", nullable=False))


def downgrade():
    op.drop_column("evaluation_queries", "query_kind")
