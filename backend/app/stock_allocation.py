from collections.abc import Iterable
from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import Select, delete, func, select
from sqlalchemy.orm import Session

from app import models, schemas

StockItem = schemas.InvoiceLineCreate | models.EstimateLineItem | models.EstimateExtra


def list_for_part(db: Session, part_id: UUID, owner_id: UUID) -> list[schemas.StockReservationRead]:
    reservation, estimate, order, vehicle = models.StockReservation, models.Estimate, models.WorkOrder, models.Vehicle
    rows = db.execute(
        select(
            reservation.estimate_id, estimate.estimate_number, estimate.work_order_id,
            vehicle.anonymous_code.label("vehicle_code"), vehicle.brand.label("vehicle_brand"),
            vehicle.model.label("vehicle_model"), reservation.quantity,
        )
        .join(estimate, reservation.estimate_id == estimate.id)
        .join(order, estimate.work_order_id == order.id)
        .join(vehicle, order.vehicle_id == vehicle.id)
        .where(reservation.part_id == part_id, estimate.owner_id == owner_id, vehicle.owner_id == owner_id)
        .order_by(estimate.responded_at.desc(), estimate.id)
    ).mappings()
    return [schemas.StockReservationRead.model_validate(row) for row in rows]


def list_for_work_order(db: Session, work_order_id: UUID, owner_id: UUID) -> list[schemas.ReservedWorkOrderPart]:
    reservation, estimate, part = models.StockReservation, models.Estimate, models.InventoryPart
    rows = db.execute(
        select(
            reservation.part_id, part.sku, part.name, part.unit,
            func.sum(reservation.quantity).label("quantity"),
        )
        .join(estimate, reservation.estimate_id == estimate.id)
        .join(part, reservation.part_id == part.id)
        .where(estimate.work_order_id == work_order_id, estimate.owner_id == owner_id, part.owner_id == owner_id)
        .group_by(reservation.part_id, part.sku, part.name, part.unit)
        .order_by(part.name, part.sku)
    ).mappings()
    return [schemas.ReservedWorkOrderPart.model_validate(row) for row in rows]


def requirements(items: Iterable[StockItem | models.InvoiceLineItem]) -> dict[UUID, Decimal]:
    quantities: dict[UUID, Decimal] = {}
    for item in items:
        part_id = item.inventory_part_id
        if part_id is None:
            continue
        if item.item_type != "part":
            raise HTTPException(status_code=422, detail="Stok kartı yalnızca parça kalemine bağlanabilir")
        quantities[part_id] = quantities.get(part_id, Decimal("0")) + item.quantity
    return quantities


def available_parts(
    db: Session, owner_id: UUID, quantities: dict[UUID, Decimal], *, estimate_id: UUID | None = None,
) -> list[models.InventoryPart]:
    if not quantities:
        return []
    part = models.InventoryPart
    parts = list(db.scalars(
        select(part)
        .where(part.owner_id == owner_id, part.active.is_(True), part.id.in_(quantities))
        .order_by(part.id)
        .with_for_update(of=part)
        .execution_options(populate_existing=True)
    ))
    if len(parts) != len(quantities):
        raise HTTPException(status_code=404, detail="Stok parçalarından biri bulunamadı veya pasif")
    reserved = reserved_amounts(db, quantities, except_estimate_id=estimate_id)
    for item in parts:
        if item.stock_quantity - reserved.get(item.id, Decimal("0")) < quantities[item.id]:
            raise HTTPException(status_code=409, detail=f"{item.name} için kullanılabilir stok yetersiz")
    return parts


def reserved_amounts(
    db: Session, part_ids: Iterable[UUID], *, except_estimate_id: UUID | None = None,
) -> dict[UUID, Decimal]:
    # Read reservations after locking parts so approvals waiting for a lock see committed allocations.
    reservation = models.StockReservation
    query = (
        select(reservation.part_id, func.sum(reservation.quantity))
        .where(reservation.part_id.in_(part_ids)).group_by(reservation.part_id)
    )
    if except_estimate_id is not None:
        query = query.where(reservation.estimate_id != except_estimate_id)
    return dict(db.execute(query).all())


def consume(db: Session, estimate_id: UUID) -> None:
    db.execute(delete(models.StockReservation).where(models.StockReservation.estimate_id == estimate_id))


def record_reservation_movement(
    db: Session, *, part_id: UUID, estimate_id: UUID, change: Decimal, on_hand: Decimal,
) -> None:
    db.add(models.StockMovement(
        part_id=part_id,
        movement_type="reservation_created" if change > 0 else "reservation_released",
        quantity_delta=-change,
        balance_after=on_hand,
        reference_type="estimate",
        reference_id=estimate_id,
        created_at=datetime.now(timezone.utc),
    ))


def release(db: Session, estimate_ids: Iterable[UUID] | Select) -> None:
    reservations = list(db.scalars(select(models.StockReservation).where(
        models.StockReservation.estimate_id.in_(estimate_ids),
    )))
    if not reservations:
        return
    part = models.InventoryPart
    balances = dict(db.execute(
        select(part.id, part.stock_quantity)
        .where(part.id.in_({item.part_id for item in reservations}))
        .order_by(part.id)
        .with_for_update(of=part)
    ).all())
    for item in reservations:
        record_reservation_movement(
            db, part_id=item.part_id, estimate_id=item.estimate_id, change=-item.quantity, on_hand=balances[item.part_id],
        )
    db.execute(delete(models.StockReservation).where(models.StockReservation.estimate_id.in_(estimate_ids)))


def reserve(db: Session, record: models.Estimate, *, extra: models.EstimateExtra | None = None) -> None:
    items = [*record.line_items, *(item for item in record.extras if item.status == "approved")]
    if extra is not None:
        items.append(extra)
    quantities = requirements(items)
    previous = {item.part_id: item for item in db.scalars(select(models.StockReservation).where(
        models.StockReservation.estimate_id == record.id,
    ))}
    if not quantities and not previous:
        return
    part_ids = quantities.keys() | previous.keys()
    required = {part_id: quantities.get(part_id, Decimal("0")) for part_id in part_ids}
    for part in available_parts(db, record.owner_id, required, estimate_id=record.id):
        old = previous.get(part.id)
        amount = required[part.id]
        change = amount - (old.quantity if old else Decimal("0"))
        if not change:
            continue
        if old and amount:
            old.quantity = amount
        elif old:
            db.delete(old)
        else:
            db.add(models.StockReservation(estimate_id=record.id, part_id=part.id, quantity=amount))
        record_reservation_movement(
            db, part_id=part.id, estimate_id=record.id, change=change, on_hand=part.stock_quantity,
        )
