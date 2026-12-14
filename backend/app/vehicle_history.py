from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session, load_only, selectinload

from app import finance, models, scheduling, schemas


@dataclass(frozen=True)
class DateRange:
    start_date: date | None = None
    end_date: date | None = None

    def conditions(self, column):
        if self.start_date and self.start_date > date.min:
            yield column >= scheduling.local_day_start(self.start_date)
        if self.end_date and self.end_date < date.max:
            yield column < scheduling.local_day_start(self.end_date + timedelta(days=1))


def read(
    db: Session, vehicle: schemas.VehicleRead, owner_id: UUID, *,
    include_administration: bool, date_range: DateRange,
) -> schemas.VehicleHistoryRead:
    order = models.WorkOrder
    orders = [
        schemas.VehicleHistoryOrder.model_validate(record)
        for record in db.scalars(
            select(order)
            .options(
                load_only(
                    order.id, order.status, order.customer_complaint, order.diagnosis, order.actions,
                    order.result, order.mileage, order.created_at, order.completed_at, order.delivered_at,
                ),
                selectinload(order.dtc_codes),
            )
            .where(order.vehicle_id == vehicle.id, *date_range.conditions(order.created_at))
            .order_by(order.created_at.desc(), order.id)
        )
    ]
    events = []
    for kind, timestamp, title in (
        ("repair_completed", order.completed_at, order.customer_complaint),
        ("delivered", order.delivered_at, None),
    ):
        for order_id, occurred_at, description in db.execute(
            select(order.id, timestamp, title)
            .where(order.vehicle_id == vehicle.id, timestamp.is_not(None), *date_range.conditions(timestamp))
        ):
            events.append(schemas.VehicleServiceEvent(
                id=order_id, kind=kind, occurred_at=occurred_at, title=description, work_order_id=order_id,
            ))

    report = models.InspectionReport
    for row in db.execute(
        select(report.id, report.work_order_id, report.status, report.created_at, report.completed_at)
        .join(order, report.work_order_id == order.id)
        .where(
            order.vehicle_id == vehicle.id, report.owner_id == owner_id,
            *date_range.conditions(func.coalesce(report.completed_at, report.created_at)),
        )
    ):
        events.append(schemas.VehicleServiceEvent(
            id=row.id, kind="inspection", occurred_at=row.completed_at or row.created_at,
            status=row.status, work_order_id=row.work_order_id,
        ))

    invoices = None
    if include_administration:
        appointment = models.Appointment
        for row in db.execute(
            select(appointment.id, appointment.work_order_id, appointment.scheduled_start, appointment.service_type, appointment.status)
            .where(
                appointment.vehicle_id == vehicle.id, appointment.owner_id == owner_id,
                *date_range.conditions(appointment.scheduled_start),
            )
        ):
            events.append(schemas.VehicleServiceEvent(
                id=row.id, kind="appointment", occurred_at=row.scheduled_start,
                title=row.service_type, status=row.status, work_order_id=row.work_order_id,
            ))

        reminder = models.MaintenanceReminder
        for row in db.execute(
            select(reminder.id, reminder.title, reminder.status, reminder.created_at, reminder.completed_at)
            .where(
                reminder.vehicle_id == vehicle.id, reminder.owner_id == owner_id,
                *date_range.conditions(func.coalesce(reminder.completed_at, reminder.created_at)),
            )
        ):
            events.append(schemas.VehicleServiceEvent(
                id=row.id, kind="reminder", occurred_at=row.completed_at or row.created_at,
                title=row.title, status=row.status,
            ))

        invoice = models.Invoice
        invoices = [
            schemas.VehicleHistoryInvoice(
                id=record.id, work_order_id=record.work_order_id, invoice_number=record.invoice_number,
                status=record.status, currency=record.currency, issued_at=record.issued_at,
                total_amount=record.total_amount, paid_amount=finance.paid_amount(record),
                balance_due=Decimal("0.00") if record.status == "cancelled" else finance.balance_due(record),
            )
            for record in db.scalars(
                select(invoice)
                .join(order, invoice.work_order_id == order.id)
                .options(selectinload(invoice.payments))
                .where(
                    order.vehicle_id == vehicle.id, invoice.owner_id == owner_id,
                    *date_range.conditions(invoice.issued_at),
                )
                .order_by(invoice.issued_at.desc(), invoice.id)
            )
        ]

    events.sort(key=lambda event: (event.occurred_at, event.kind, event.id), reverse=True)
    return schemas.VehicleHistoryRead(vehicle=vehicle, events=events, work_orders=orders, invoices=invoices)
