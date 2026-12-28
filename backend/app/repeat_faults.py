from collections.abc import Iterable, Iterator
from datetime import datetime, timedelta
from typing import Literal, get_args
from uuid import UUID

from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session, aliased, load_only, selectinload

from app import models, scheduling, schemas
from app.date_range import DateRange

LOOKBACK = timedelta(days=30)
REASON_SEARCH_LIMIT = 200
REASON_LETTERS = "İıÇçĞğÖöŞşÜü"
REASON_EQUIVALENTS = "iiccggoossuu"
REASON_FOLD = str.maketrans(REASON_LETTERS, REASON_EQUIVALENTS)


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


def _quality_query(
    owner_id: UUID, date_range: DateRange, vehicle_id: UUID | None, reason: str, reviewer_id: UUID | None,
    *, recorded_dates: DateRange = DateRange(),
):
    review, current, vehicle = models.RepeatFaultReview, models.WorkOrder, models.Vehicle
    decision = models.ReturnWarrantyDecision
    previous = aliased(models.WorkOrder)
    query = (
        select(
            current.id.label("work_order_id"), current.vehicle_id, current.created_at.label("returned_at"),
            current.customer_complaint.label("current_complaint"),
            vehicle.anonymous_code.label("vehicle_code"), vehicle.brand, vehicle.model,
            previous.id.label("previous_order_id"), previous.customer_complaint.label("previous_complaint"),
            previous.diagnosis.label("previous_diagnosis"), previous.actions.label("previous_actions"),
            previous.result.label("previous_result"), previous.completed_at.label("previous_completed_at"),
            previous.delivered_at.label("previous_delivered_at"), review.repeat_reason,
        )
        .select_from(review)
        .join(current, current.id == review.work_order_id)
        .join(previous, (previous.id == review.previous_order_id) & (previous.vehicle_id == current.vehicle_id))
        .join(vehicle, current.vehicle_id == vehicle.id)
        .outerjoin(decision, (decision.work_order_id == review.work_order_id) & (decision.previous_order_id == review.previous_order_id))
        .where(
            vehicle.owner_id == owner_id, review.decision == "confirmed", current.status != "cancelled",
            *date_range.conditions(current.created_at),
        )
    )
    if vehicle_id is not None:
        query = query.where(current.vehicle_id == vehicle_id)
    if reason:
        # SQLite's lower() handles ASCII only. Fold Turkish letters consistently on both databases.
        folded = review.repeat_reason
        for letter, replacement in zip(REASON_LETTERS, REASON_EQUIVALENTS):
            folded = func.replace(folded, letter, replacement)
        query = query.where(func.lower(folded).contains(reason.translate(REASON_FOLD).lower(), autoescape=True))
    if reviewer_id is not None:
        query = query.where(review.reviewer_id == reviewer_id, review.repeat_reason.is_not(None))
    if recorded_dates.start_date is not None or recorded_dates.end_date is not None:
        query = query.where(
            review.repeat_reason.is_not(None), review.reviewed_at.is_not(None),
            *recorded_dates.conditions(review.reviewed_at),
        )
    return query


def _filter_warranty_status(query, warranty_status: schemas.WarrantyStatusFilter | None):
    if warranty_status is None:
        return query
    status = models.ReturnWarrantyDecision.status
    return query.where(status.is_(None) if warranty_status == "unrecorded" else status == warranty_status)


def _filter_reason_status(query, reason_status: schemas.RepeatRepairReasonStatus | None):
    if reason_status is None:
        return query
    reason = models.RepeatFaultReview.repeat_reason
    return query.where(reason.is_not(None) if reason_status == "recorded" else reason.is_(None))


def quality_reviewers(db: Session, owner_id: UUID, reviewer_id: UUID | None = None) -> list[schemas.RepeatRepairQualityReviewer]:
    review, user = models.RepeatFaultReview, models.User
    query = (
        _quality_query(owner_id, DateRange(), None, "", reviewer_id)
        .join(user, user.id == review.reviewer_id)
        .with_only_columns(user.id, user.full_name)
        .where(review.repeat_reason.is_not(None), user.full_name.is_not(None))
        .distinct()
        .order_by(user.full_name, user.id)
    )
    return [schemas.RepeatRepairQualityReviewer(id=id_, name=name) for id_, name in db.execute(query)]


def _summarize_returns(
    visits: Iterable[tuple[UUID, int | None, bool, schemas.WarrantyStatus | None]],
    *, reason_status: schemas.RepeatRepairReasonStatus | None = None,
    warranty_status: schemas.WarrantyStatusFilter | None = None,
) -> schemas.RepeatRepairQualitySummary:
    returned_vehicles = set()
    measured_returns = total_days = 0
    recorded_count = missing_count = 0
    warranty_counts = dict.fromkeys(get_args(schemas.WarrantyStatusFilter), 0)
    for vehicle_id, days, has_reason, status in visits:
        warranty = status or "unrecorded"
        matches_reason = reason_status is None or has_reason == (reason_status == "recorded")
        if matches_reason:
            warranty_counts[warranty] += 1
        if warranty_status is not None and warranty != warranty_status:
            continue
        if has_reason:
            recorded_count += 1
        else:
            missing_count += 1
        if not matches_reason:
            continue
        returned_vehicles.add(vehicle_id)
        if days is not None:
            total_days += days
            measured_returns += 1
    return schemas.RepeatRepairQualitySummary(
        vehicle_count=len(returned_vehicles),
        average_days_to_return=round(total_days / measured_returns, 1) if measured_returns else None,
        measured_returns=measured_returns,
        reason_recorded_count=recorded_count,
        reason_missing_count=missing_count,
        warranty_counts=warranty_counts,
    )


def _quality_rows(db: Session, query, *, include_terms: bool = False) -> Iterator[tuple[UUID, schemas.RepeatRepairQualityRow]]:
    review, user = models.RepeatFaultReview, models.User
    has_reason = review.repeat_reason.is_not(None)
    query = query.outerjoin(
        user, (user.id == review.reviewer_id) & has_reason,
    ).add_columns(
        user.full_name.label("reviewer_name"),
        case((has_reason, review.reviewed_at)).label("reason_recorded_at"),
    )
    terms = models.RepairWarrantyTerms
    decision = models.ReturnWarrantyDecision
    query = query.add_columns(decision)
    if include_terms:
        query = query.outerjoin(terms, terms.work_order_id == review.previous_order_id).add_columns(
            terms, review.reviewed_at.label("repeat_review_version"),
        )
    with db.execute(query.execution_options(yield_per=250)).mappings() as results:
        for record in results:
            days, clock = _return_time(record["returned_at"], record["previous_completed_at"], record["previous_delivered_at"])
            yield record["vehicle_id"], schemas.RepeatRepairQualityRow(
                **record, vehicle_description=f"{record['brand']} {record['model']}", days_to_return=days, return_clock=clock,
                warranty_terms=record[terms] if include_terms else None, warranty_decision=record[decision],
            )


def quality_page(
    db: Session, owner_id: UUID, offset: int, limit: int, date_range: DateRange, vehicle_id: UUID | None,
    reason: str, reviewer_id: UUID | None, *, recorded_dates: DateRange,
    reason_status: schemas.RepeatRepairReasonStatus | None,
    warranty_status: schemas.WarrantyStatusFilter | None,
) -> schemas.RepeatRepairQualityPage:
    current = models.WorkOrder
    base_query = _quality_query(
        owner_id, date_range, vehicle_id, reason, reviewer_id, recorded_dates=recorded_dates,
    )

    # Each set of status cards applies the other filters, so every option remains visible when switching statuses.
    columns = base_query.selected_columns
    summary_query = base_query.with_only_columns(
        columns.vehicle_id, columns.returned_at, columns.previous_completed_at, columns.previous_delivered_at,
        columns.repeat_reason.is_not(None), models.ReturnWarrantyDecision.status,
    )
    with db.execute(summary_query.execution_options(yield_per=250)) as matching:
        summary = _summarize_returns(
            ((matched_vehicle, _return_time(returned, completed, delivered)[0], has_reason, status)
             for matched_vehicle, returned, completed, delivered, has_reason, status in matching),
            reason_status=reason_status, warranty_status=warranty_status,
        )
    page_query = (
        _filter_reason_status(_filter_warranty_status(base_query, warranty_status), reason_status)
        .order_by(current.created_at.desc(), current.id.desc())
        .offset(offset).limit(limit + 1)
    )
    rows = [row for _, row in _quality_rows(db, page_query, include_terms=True)]
    return schemas.RepeatRepairQualityPage(rows=rows[:limit], has_more=len(rows) > limit, summary=summary)


def quality_export(
    db: Session, owner_id: UUID, date_range: DateRange, vehicle_id: UUID | None, reason: str, reviewer_id: UUID | None,
    *, recorded_dates: DateRange, reason_status: schemas.RepeatRepairReasonStatus | None,
    warranty_status: schemas.WarrantyStatusFilter | None,
) -> schemas.RepeatRepairQualityPage:
    current = models.WorkOrder
    base_query = _quality_query(
        owner_id, date_range, vehicle_id, reason, reviewer_id, recorded_dates=recorded_dates,
    )
    query = _filter_reason_status(_filter_warranty_status(base_query, warranty_status), reason_status)
    query = query.order_by(current.created_at.desc(), current.id.desc())
    records = list(_quality_rows(db, query))
    return schemas.RepeatRepairQualityPage(
        rows=[row for _, row in records], has_more=False,
        summary=_summarize_returns(
            (id_, row.days_to_return, row.repeat_reason is not None, row.warranty_decision.status if row.warranty_decision else None)
            for id_, row in records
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
