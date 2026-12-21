"""Track which delivery plan a customer notification confirmed."""

import sqlalchemy as sa
from alembic import op

revision = "0038_delivery_plan_revision"
down_revision = "0037_work_order_customer_phone"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("work_orders", sa.Column("delivery_plan_revision", sa.Integer(), nullable=False, server_default="0"))
    # Existing notifications belong to revision zero. Preserve schedules that already changed after one.
    op.execute("""
        UPDATE work_orders AS work
        SET delivery_plan_revision = 1
        FROM (
            SELECT entity_id, user_id, max(created_at) AS notified_at
            FROM audit_events
            WHERE entity_type = 'work_order' AND event_type = 'work_order.customer_notified_whatsapp'
            GROUP BY entity_id, user_id
        ) AS last_notification
        WHERE work.id = last_notification.entity_id
          AND EXISTS (
            SELECT 1 FROM audit_events AS plan
            WHERE plan.entity_id = work.id
              AND plan.user_id = last_notification.user_id
              AND plan.entity_type = 'work_order'
              AND plan.event_type = 'work_order.customer_progress_updated'
              AND plan.created_at > last_notification.notified_at
              AND CAST(plan.event_data -> 'fields' AS jsonb) ?| ARRAY['expected_delivery_on', 'expected_delivery_time']
          )
    """)


def downgrade() -> None:
    op.drop_column("work_orders", "delivery_plan_revision")
