from collections.abc import Iterable
from datetime import datetime, timedelta
from typing import Literal
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.orm import Session, aliased, load_only, selectinload

from app import models, scheduling, schemas
from app.date_range import DateRange

LOOKBACK = timedelta(days=30)


def _return_time(
    returned_at: datetime, completed_at: datetime | None, delivered_at: datetime | None,
) -> tuple[int | None, Literal["delivery", "repair_completion"] | None]:
    returned = schemas.to_utc(returned_at)
    returned_day = scheduling.workshop_today(returned)
    if delivered_at is not None and schemas.to_utc(delivered_at) <= returned:
        return (returned_day - scheduling.workshop_today(delivered_at)).days, "delivery"
    if completed_at is not None and schemas.to_utc(completed_at) <= returned:
        return (returned_day - scheduling.workshop_today(completed_at)).days, "repair_completion"
    return None, None


def quality_page(
    db: Session, owner_id: UUID, offset: int, limit: int, date_range: DateRange, vehicle_id: UUID | None,
) -> schemas.RepeatRepairQualityPage:
    review, current, vehicle = models.RepeatFaultReview, models.WorkOrder, models.Vehicle
    previous = aliased(models.WorkOrder)
    filtered = (
        select(current.vehicle_id, current.created_at, previous.completed_at, previous.delivered_at)
        .select_from(review)
        .join(current, current.id == review.work_order_id)
        .join(previous, (previous.id == review.previous_order_id) & (previous.vehicle_id == current.vehicle_id))
        .join(vehicle, current.vehicle_id == vehicle.id)
        .where(
            vehicle.owner_id == owner_id, review.decision == "confirmed", current.status != "cancelled",
            *date_range.conditions(current.created_at),
        )
    )
    if vehicle_id is not None:
        filtered = filtered.where(current.vehicle_id == vehicle_id)

    # Aggregate every matching visit using the same Istanbul calendar-day rule as each displayed row.
    returned_vehicles = set()
    measured_returns = total_days = 0
    with db.execute(filtered.execution_options(yield_per=250)) as matching:
        for matched_vehicle, returned_at, completed_at, delivered_at in matching:
            returned_vehicles.add(matched_vehicle)
            days, _ = _return_time(returned_at, completed_at, delivered_at)
            if days is not None:
                total_days += days
                measured_returns += 1

    query = (
        filtered.with_only_columns(
            current.id, current.created_at, current.customer_complaint,
            vehicle.anonymous_code, vehicle.brand, vehicle.model,
            previous.id, previous.customer_complaint, previous.diagnosis, previous.actions, previous.result,
            previous.completed_at, previous.delivered_at, review.repeat_reason,
        )
        .order_by(current.created_at.desc(), current.id.desc())
        .offset(offset).limit(limit + 1)
    )
    results = db.execute(query).all()
    rows = []
    for (order_id, returned_at, complaint, vehicle_code, brand, model, previous_id, previous_complaint,
         diagnosis, actions, result, completed_at, delivered_at, reason) in results[:limit]:
        days, clock = _return_time(returned_at, completed_at, delivered_at)
        rows.append(schemas.RepeatRepairQualityRow(
            work_order_id=order_id, vehicle_code=vehicle_code, vehicle_description=f"{brand} {model}",
            returned_at=returned_at, current_complaint=complaint, previous_order_id=previous_id,
            previous_complaint=previous_complaint, previous_diagnosis=diagnosis, previous_actions=actions,
            previous_result=result, previous_completed_at=completed_at, previous_delivered_at=delivered_at,
            days_to_return=days, return_clock=clock, repeat_reason=reason,
        ))
    return schemas.RepeatRepairQualityPage(
        rows=rows, has_more=len(results) > limit,
        summary=schemas.RepeatRepairQualitySummary(
            vehicle_count=len(returned_vehicles),
            average_days_to_return=round(total_days / measured_returns, 1) if measured_returns else None,
            measured_returns=measured_returns,
        ),
    )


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
