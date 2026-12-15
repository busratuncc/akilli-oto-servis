import csv
import io
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal
from uuid import UUID

from sqlalchemy import Numeric, and_, func, or_, select, type_coerce
from sqlalchemy.orm import Session

from app import models, scheduling, schemas
from app.csv_export import csv_cell
from app.date_range import DateRange

SummaryBucket = Literal["incoming", "outgoing", "reserved", "returned"]
TotalsByUnit = dict[str, dict[SummaryBucket, Decimal]]
SUMMARY_BUCKETS: dict[str, SummaryBucket] = {
    "initial": "incoming",
    "stock_in": "incoming",
    "stock_out": "outgoing",
    "invoice_sale": "outgoing",
    "reservation_created": "reserved",
    "reservation_released": "returned",
    "invoice_refund": "returned",
}

@dataclass(frozen=True)
class StockHistoryFilter:
    part_id: UUID | None
    date_range: DateRange
    movement_type: schemas.StockMovementFilterType | None
    work_order_id: UUID | None

    def query(self, owner_id: UUID):
        movement, part, invoice, record = models.StockMovement, models.InventoryPart, models.Invoice, models.Estimate
        purchase = models.PartOrder
        order_id = func.coalesce(invoice.work_order_id, record.work_order_id, purchase.work_order_id)
        query = (
            select(movement, order_id, func.coalesce(invoice.invoice_number, record.estimate_number), part.sku, part.name, part.unit)
            .join(movement.part)
            .outerjoin(invoice, and_(
                movement.reference_type.in_(("invoice", "invoice_refund")),
                movement.reference_id == invoice.id, invoice.owner_id == owner_id,
            ))
            .outerjoin(record, and_(
                movement.reference_type == "estimate",
                movement.reference_id == record.id, record.owner_id == owner_id,
            ))
            .outerjoin(purchase, and_(
                movement.reference_type == "part_order", movement.reference_id == purchase.id,
                movement.part_id == purchase.part_id,
            ))
            .where(part.owner_id == owner_id, *self.date_range.conditions(movement.created_at))
            .order_by(movement.created_at.desc(), movement.id.desc())
        )
        if self.part_id is not None:
            query = query.where(movement.part_id == self.part_id)
        if self.work_order_id is not None:
            query = query.where(order_id == self.work_order_id)
        if self.movement_type == "invoice_refund":
            return query.where(movement.reference_type == "invoice_refund", movement.movement_type == "stock_in")
        if self.movement_type is not None:
            query = query.where(movement.movement_type == self.movement_type)
            if self.movement_type == "stock_in":
                query = query.where(or_(movement.reference_type.is_(None), movement.reference_type != "invoice_refund"))
        return query


def read_page(db: Session, owner_id: UUID, filters: StockHistoryFilter, offset: int, limit: int) -> schemas.StockMovementPage:
    query = filters.query(owner_id)
    rows = db.execute(query.offset(offset).limit(limit + 1)).all()
    movement, part = models.StockMovement, models.InventoryPart
    totals = db.execute(
        query.with_only_columns(
            part.unit, movement.movement_type, movement.reference_type,
            type_coerce(func.sum(func.abs(movement.quantity_delta)), Numeric(scale=2)),
        )
        .order_by(None)
        .group_by(part.unit, movement.movement_type, movement.reference_type)
    )
    return schemas.StockMovementPage(
        items=[_read_movement(*row) for row in rows[:limit]],
        next_offset=offset + limit if len(rows) > limit else None,
        totals=summarize(totals),
    )


def _read_movement(movement, order_id, number, sku, name, unit) -> schemas.StockMovementWithPart:
    return schemas.StockMovementWithPart(
        **schemas.StockMovementRead.model_validate(movement).model_dump(exclude={"work_order_id", "reference_number"}),
        work_order_id=order_id, reference_number=number, part_sku=sku, part_name=name, part_unit=unit,
    )


def read_all(db: Session, owner_id: UUID, filters: StockHistoryFilter) -> list[schemas.StockMovementWithPart]:
    rows = db.execute(filters.query(owner_id).execution_options(yield_per=500))
    return [_read_movement(*row) for row in rows]


def summarize(rows: Iterable[tuple[str, str, str | None, Decimal]]) -> list[schemas.StockMovementTotals]:
    totals: TotalsByUnit = {}
    for unit, movement_type, reference_type, quantity in rows:
        _add_to_totals(totals, unit, _movement_kind(movement_type, reference_type), quantity)
    return _totals_by_unit(totals)


def _movement_kind(movement_type: str, reference_type: str | None) -> str:
    return "invoice_refund" if reference_type == "invoice_refund" else movement_type


def _add_to_totals(totals: TotalsByUnit, unit: str, kind: str, quantity: Decimal) -> None:
    bucket = SUMMARY_BUCKETS[kind]
    by_unit = totals.setdefault(unit, {})
    by_unit[bucket] = by_unit.get(bucket, Decimal("0")) + abs(quantity)


def _totals_by_unit(totals: TotalsByUnit) -> list[schemas.StockMovementTotals]:
    return [schemas.StockMovementTotals(unit=unit, **amounts) for unit, amounts in sorted(totals.items())]


def export_csv(db: Session, owner_id: UUID, filters: StockHistoryFilter) -> Iterator[str]:
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=[
        "date_istanbul", "sku", "part_name", "movement_type", "quantity_delta", "unit", "on_hand_after",
        "work_order", "reference_number", "notes", "row_type", "total_incoming", "total_outgoing", "total_reserved", "total_returned",
    ])
    writer.writeheader()
    yield "\ufeff" + output.getvalue()
    output.seek(0)
    output.truncate(0)
    totals: TotalsByUnit = {}
    rows = db.execute(filters.query(owner_id).execution_options(yield_per=500))
    for batch in rows.partitions():
        for movement, order_id, number, sku, name, unit in batch:
            kind = _movement_kind(movement.movement_type, movement.reference_type)
            _add_to_totals(totals, unit, kind, movement.quantity_delta)
            writer.writerow({
                "date_istanbul": schemas.to_utc(movement.created_at).astimezone(scheduling.WORKSHOP_TIMEZONE).isoformat(),
                "sku": csv_cell(sku),
                "part_name": csv_cell(name),
                "movement_type": kind,
                "quantity_delta": movement.quantity_delta,
                "unit": csv_cell(unit),
                "on_hand_after": movement.balance_after,
                "work_order": f"SE-{order_id.hex[:6].upper()}" if order_id else None,
                "reference_number": csv_cell(number),
                "notes": csv_cell(movement.notes),
                "row_type": "movement",
            })
        yield output.getvalue()
        output.seek(0)
        output.truncate(0)
    for total in _totals_by_unit(totals):
        writer.writerow({
            "unit": csv_cell(total.unit),
            "row_type": "summary",
            "total_incoming": total.incoming,
            "total_outgoing": total.outgoing,
            "total_reserved": total.reserved,
            "total_returned": total.returned,
        })
    if totals:
        yield output.getvalue()
