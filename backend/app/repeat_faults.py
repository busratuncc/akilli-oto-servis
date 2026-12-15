from collections.abc import Iterable
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session, load_only, selectinload

from app import models, schemas

LOOKBACK = timedelta(days=30)


def previous_repair(db: Session, current: models.WorkOrder, previous_order_id: UUID) -> models.WorkOrder | None:
    order = models.WorkOrder
    return db.scalar(
        select(order)
        .options(selectinload(order.dtc_codes))
        .where(
            order.id == previous_order_id,
            order.id != current.id,
            order.vehicle_id == current.vehicle_id,
            order.status == "completed",
            order.created_at < current.created_at,
            or_(order.completed_at.is_(None), order.completed_at <= current.created_at),
        )
        .with_for_update(of=order)
    )


def candidates(
    db: Session,
    vehicle_id: UUID,
    codes: Iterable[str],
    reference_time: datetime,
    *,
    previous_order_id: UUID | None = None,
) -> list[schemas.RepeatFaultCandidate]:
    matching = set(codes)
    if not matching:
        return []

    reference_time = schemas.to_utc(reference_time)
    order = models.WorkOrder
    query = (
        select(order)
        .options(
            load_only(order.id, order.completed_at, order.mileage, order.customer_complaint, order.diagnosis, order.actions, order.result),
            selectinload(order.dtc_codes),
        )
        .where(
            order.vehicle_id == vehicle_id,
            order.status == "completed",
            order.created_at < reference_time,
            order.completed_at >= reference_time - LOOKBACK,
            order.completed_at <= reference_time,
            order.dtc_codes.any(models.DtcCode.code.in_(matching)),
        )
        .order_by(order.completed_at.desc(), order.id)
    )
    if previous_order_id is not None:
        query = query.where(order.id == previous_order_id).with_for_update(of=order)

    return [
        schemas.RepeatFaultCandidate(
            id=record.id, completed_at=record.completed_at, mileage=record.mileage,
            customer_complaint=record.customer_complaint, diagnosis=record.diagnosis, actions=record.actions,
            result=record.result, matched_codes=sorted(matching.intersection(code.code for code in record.dtc_codes)),
        )
        for record in db.scalars(query)
    ]
