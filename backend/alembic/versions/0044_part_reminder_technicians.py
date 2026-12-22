"""Recover recipients for earlier bulk reminder deliveries."""

from alembic import op

revision = "0044_part_reminder_technicians"
down_revision = "0043_part_notification_reads"


def upgrade() -> None:
    op.execute("""
        UPDATE audit_events AS batch
        SET event_data = jsonb_set(batch.event_data::jsonb, '{results}', (
            SELECT jsonb_agg(
                CASE WHEN target.item->>'status' = 'sent'
                          AND NOT (target.item ? 'technician_id')
                          AND recipient.name IS NOT NULL
                     THEN target.item || jsonb_build_object(
                          'technician_id', recipient.id, 'technician_name', recipient.name)
                     ELSE target.item
                END ORDER BY target.position
            )
            FROM jsonb_array_elements(batch.event_data::jsonb->'results')
                 WITH ORDINALITY AS target(item, position)
            LEFT JOIN LATERAL (
                SELECT COALESCE(reminder.event_data->>'technician_id', technician.id::text, account.id::text) AS id,
                       COALESCE(reminder.event_data->>'technician_name', technician.full_name, account.full_name) AS name
                FROM audit_events AS reminder
                JOIN users AS account ON account.id::text = reminder.event_data->>'recipient_id'
                LEFT JOIN technicians AS technician
                  ON technician.owner_id = batch.user_id AND technician.notification_user_id = account.id
                WHERE reminder.user_id = batch.user_id
                  AND reminder.entity_type = 'work_order'
                  AND reminder.entity_id = (target.item->>'work_order_id')::uuid
                  AND reminder.event_type = 'work_order.part_notification_reminded'
                  AND reminder.event_data->>'request_id' = batch.id::text
                  AND reminder.event_data->>'receipt_id' = replace(target.item->>'receipt_id', '-', '')
                  AND target.item->>'status' = 'sent'
                  AND NOT (target.item ? 'technician_id')
                ORDER BY reminder.created_at DESC, reminder.id DESC
                LIMIT 1
            ) AS recipient ON true
        ))::json
        WHERE batch.event_type = 'workshop.part_reminders_sent'
          AND EXISTS (
              SELECT 1 FROM jsonb_array_elements(batch.event_data::jsonb->'results') AS target(item)
              WHERE target.item->>'status' = 'sent' AND NOT (target.item ? 'technician_id')
          )
    """)


def downgrade() -> None:
    # Saved recipient details are compatible with the previous application version.
    pass
