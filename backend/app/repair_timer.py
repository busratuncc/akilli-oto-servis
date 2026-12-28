from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from app import auth, models, schemas

_MILLISECOND = timedelta(milliseconds=1)


def read(order: models.WorkOrder, now: datetime) -> schemas.RepairTimerRead:
    reason = order.repair_timer_wait_reason
    waiting_ms = order.repair_wait_ms + (_elapsed_ms(order, now) if reason else 0)
    return schemas.RepairTimerRead(
        revision=order.repair_timer_revision,
        state=("waiting" if reason else "active") if order.repair_timer_since else "idle",
        active_seconds=active_milliseconds(order, now) // 1000,
        waiting_seconds=waiting_ms // 1000,
        wait_reason=reason,
        work_order_status=order.status,
        can_change=order.delivered_at is None and order.status not in {"completed", "cancelled"},
    )


def active_milliseconds(order: models.WorkOrder, now: datetime) -> int:
    return order.active_repair_ms + (_elapsed_ms(order, now) if order.repair_timer_wait_reason is None else 0)


def _elapsed_ms(order: models.WorkOrder, now: datetime) -> int:
    if order.repair_timer_since is None:
        return 0
    delta = now - schemas.to_utc(order.repair_timer_since)
    return max(0, delta // _MILLISECOND)


def move(
    db: Session,
    order: models.WorkOrder,
    now: datetime,
    action: str,
    reason: schemas.RepairWaitReason | None = None,
) -> None:
    elapsed = _elapsed_ms(order, now)
    if order.repair_timer_wait_reason:
        order.repair_wait_ms += elapsed
    else:
        order.active_repair_ms += elapsed
    order.repair_timer_since = None if action in {"finish", "stop"} else now
    order.repair_timer_wait_reason = reason
    order.repair_timer_revision += 1
    auth.add_audit_event(
        db, order.vehicle.owner_id, "work_order.repair_timer_changed",
        entity_type="work_order", entity_id=order.id, created_at=now,
        event_data={"action": action, "reason": reason, "revision": order.repair_timer_revision},
    )
