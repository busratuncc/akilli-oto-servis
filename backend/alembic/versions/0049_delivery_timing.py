"""Preserve the first delivery plan and record the reason for a late repair."""

import sqlalchemy as sa
from alembic import op

revision = "0049_delivery_timing"
down_revision = "0048_reminder_filter_sources"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("work_orders", sa.Column("initial_delivery_on", sa.Date()))
    op.add_column("work_orders", sa.Column("initial_delivery_time", sa.Time()))
    op.add_column("work_orders", sa.Column("has_had_delivery_plan", sa.Boolean(), server_default=sa.false(), nullable=False))
    op.add_column("work_orders", sa.Column("repair_delay_reason", sa.String(600)))
    # Older audit events record changed fields only. The current values are the first
    # plan only if the history records exactly one plan change.
    op.execute("""
        WITH plan_history AS (
            SELECT entity_id, count(*) AS changes
            FROM audit_events
            WHERE entity_type = 'work_order' AND event_type = 'work_order.customer_progress_updated'
              AND CAST(event_data -> 'fields' AS jsonb) ?| ARRAY['expected_delivery_on', 'expected_delivery_time']
            GROUP BY entity_id
        )
        UPDATE work_orders AS work
        SET has_had_delivery_plan = true,
            initial_delivery_on = CASE WHEN history.changes = 1 THEN work.expected_delivery_on END,
            initial_delivery_time = CASE WHEN history.changes = 1 AND work.expected_delivery_on IS NOT NULL
                THEN work.expected_delivery_time END
        FROM plan_history AS history
        WHERE work.id = history.entity_id
    """)
    op.execute("UPDATE work_orders SET has_had_delivery_plan = true WHERE expected_delivery_on IS NOT NULL")


def downgrade() -> None:
    for column in ("repair_delay_reason", "has_had_delivery_plan", "initial_delivery_time", "initial_delivery_on"):
        op.drop_column("work_orders", column)
