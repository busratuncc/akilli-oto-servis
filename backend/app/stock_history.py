import csv
import io
from collections.abc import Iterator
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app import models, scheduling, schemas
from app.csv_export import csv_cell
from app.date_range import DateRange


@dataclass(frozen=True)
class StockHistoryFilter:
    part_id: UUID | None
    date_range: DateRange
    movement_type: schemas.StockMovementFilterType | None
    work_order_id: UUID | None

    def query(self, owner_id: UUID):
        movement, part, invoice, record = models.StockMovement, models.InventoryPart, models.Invoice, models.Estimate
        order_id = func.coalesce(invoice.work_order_id, record.work_order_id)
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
    rows = db.execute(filters.query(owner_id).offset(offset).limit(limit + 1)).all()
    return schemas.StockMovementPage(
        items=[_read_movement(*row) for row in rows[:limit]],
        next_offset=offset + limit if len(rows) > limit else None,
    )


def _read_movement(movement, order_id, number, sku, name, unit) -> schemas.StockMovementWithPart:
    return schemas.StockMovementWithPart(
        **schemas.StockMovementRead.model_validate(movement).model_dump(exclude={"work_order_id", "reference_number"}),
        work_order_id=order_id, reference_number=number, part_sku=sku, part_name=name, part_unit=unit,
    )


def read_all(db: Session, owner_id: UUID, filters: StockHistoryFilter) -> list[schemas.StockMovementWithPart]:
    rows = db.execute(filters.query(owner_id).execution_options(yield_per=500))
    return [_read_movement(*row) for row in rows]


def export_csv(db: Session, owner_id: UUID, filters: StockHistoryFilter) -> Iterator[str]:
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow([
        "date_istanbul", "sku", "part_name", "movement_type", "quantity_delta", "unit", "on_hand_after",
        "work_order", "reference_number", "notes",
    ])
    yield "\ufeff" + output.getvalue()
    output.seek(0)
    output.truncate(0)
    rows = db.execute(filters.query(owner_id).execution_options(yield_per=500))
    for batch in rows.partitions():
        for movement, order_id, number, sku, name, unit in batch:
            movement_type = "invoice_refund" if movement.reference_type == "invoice_refund" else movement.movement_type
            writer.writerow([
                schemas.to_utc(movement.created_at).astimezone(scheduling.WORKSHOP_TIMEZONE).isoformat(),
                csv_cell(sku), csv_cell(name), movement_type, movement.quantity_delta, csv_cell(unit), movement.balance_after,
                f"SE-{order_id.hex[:6].upper()}" if order_id else None, csv_cell(number), csv_cell(movement.notes),
            ])
        yield output.getvalue()
        output.seek(0)
        output.truncate(0)
