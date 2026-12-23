from collections.abc import Iterable
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session, aliased, load_only, selectinload

from app import models, scheduling, schemas

LOOKBACK = timedelta(days=30)


def quality_page(db: Session, owner_id: UUID, offset: int, limit: int) -> schemas.RepeatRepairQualityPage:
    review, current, vehicle = models.RepeatFaultReview, models.WorkOrder, models.Vehicle
    previous = aliased(models.WorkOrder)
    query = (
        select(
            current.id, current.created_at, current.customer_complaint,
            vehicle.anonymous_code, vehicle.brand, vehicle.model,
            previous.id, previous.customer_complaint, previous.diagnosis, previous.actions, previous.result,
            previous.completed_at, previous.delivered_at, review.repeat_reason,
        )
        .select_from(review)
        .join(current, current.id == review.work_order_id)
        .join(previous, (previous.id == review.previous_order_id) & (previous.vehicle_id == current.vehicle_id))
        .join(vehicle, current.vehicle_id == vehicle.id)
        .where(vehicle.owner_id == owner_id, review.decision == "confirmed", current.status != "cancelled")
        .order_by(current.created_at.desc(), current.id.desc())
        .offset(offset).limit(limit + 1)
    )
    results = db.execute(query).all()
    rows = []
    for (order_id, returned_at, complaint, vehicle_code, brand, model, previous_id, previous_complaint,
         diagnosis, actions, result, completed_at, delivered_at, reason) in results[:limit]:
        returned = schemas.to_utc(returned_at)
        completed = schemas.to_utc(completed_at) if completed_at is not None else None
        delivered = schemas.to_utc(delivered_at) if delivered_at is not None else None
        days = None
        clock = None
        if delivered is not None and delivered <= returned:
            days = (scheduling.workshop_today(returned) - scheduling.workshop_today(delivered)).days
            clock = "delivery"
        elif completed is not None and completed <= returned:
            days = (scheduling.workshop_today(returned) - scheduling.workshop_today(completed)).days
            clock = "repair_completion"
        rows.append(schemas.RepeatRepairQualityRow(
            work_order_id=order_id, vehicle_code=vehicle_code, vehicle_description=f"{brand} {model}",
            returned_at=returned, current_complaint=complaint, previous_order_id=previous_id,
            previous_complaint=previous_complaint, previous_diagnosis=diagnosis, previous_actions=actions,
            previous_result=result, previous_completed_at=completed, previous_delivered_at=delivered,
            days_to_return=days, return_clock=clock, repeat_reason=reason,
        ))
    return schemas.RepeatRepairQualityPage(rows=rows, has_more=len(results) > limit)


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
