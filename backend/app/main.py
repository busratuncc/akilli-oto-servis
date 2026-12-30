import csv
import hmac
import io
import json
import logging
import re
import uuid
from collections import Counter
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from hashlib import sha256
from math import ceil
from pathlib import Path
from typing import Literal

from fastapi import BackgroundTasks, Depends, FastAPI, File, Form, HTTPException, Query, Request, Response, UploadFile, status
from fastapi.exceptions import RequestValidationError
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse, StreamingResponse
from sqlalchemy import BigInteger, JSON, String, and_, case, delete, extract, func, literal, or_, select, text, true, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session, aliased, joinedload, load_only, selectinload
from starlette.concurrency import run_in_threadpool

from app import analytics, auth, estimate, evaluation, finance, inspection, inventory, ml, models, schemas, scheduling, services, technician as technician_service, test_bank
from app import access, customer_tracking, financial_pdf, handover_pdf, obd, photo_processing, repeat_faults, speech_evaluation, stock_allocation, stock_history, stock_history_pdf, vehicle_history, vehicle_history_pdf, work_order_review
from app import customer_portal, delivery_suggestions, part_reminder_report, quality_report, repair_timer, work_order_profit
from app.config import settings
from app.csv_export import csv_cell
from app.database import SessionLocal, get_db
from app.date_range import DateRange, read_date_range

app = FastAPI(title=settings.app_name, version="0.1.0")
app.router.route_class = access.WorkshopRoute
app.include_router(customer_portal.router)
logger = logging.getLogger(__name__)
PUBLIC_API_PATHS = {
    f"{settings.api_prefix}/health",
    f"{settings.api_prefix}/auth/register",
    f"{settings.api_prefix}/auth/request-otp",
    f"{settings.api_prefix}/auth/verify",
    f"{settings.api_prefix}/auth/password-reset/request",
    f"{settings.api_prefix}/auth/password-reset/confirm",
}
PUBLIC_API_PREFIXES = (
    f"{settings.api_prefix}/public/estimates/", f"{settings.api_prefix}/public/service-tracking/",
    f"{customer_portal.router.prefix}/",
)
MOBILE_WEB_SESSION_PATH = f"{settings.api_prefix}/auth/mobile-web"
CUSTOMER_NOTIFICATION_EVENT = "work_order.customer_notified_whatsapp"
PART_NOTIFICATION_REMINDER_EVENT = "work_order.part_notification_reminded"
PART_REMINDER_BATCH_EVENT = "workshop.part_reminders_sent"
PART_NOTIFICATION_REMINDER_INTERVAL = timedelta(minutes=5)
PART_NOTIFICATION_OVERDUE_AGE = timedelta(hours=1)
MOBILE_WEB_PAGES = frozenset({
    "/", "/vehicles", "/work-orders", "/workshop-queue", "/appointments", "/technicians",
    "/analytics", "/quality", "/inspections", "/estimates", "/inventory", "/finance", "/assistant", "/settings", "/team",
})


@app.exception_handler(RequestValidationError)
async def handle_auth_validation(request: Request, exc: RequestValidationError):
    if request.method == "POST" and (
        request.url.path in PUBLIC_API_PATHS or request.url.path.startswith(f"{customer_portal.router.prefix}/")
    ):
        return JSONResponse(status_code=422, content={"detail": [
            {"type": error["type"], "loc": error["loc"], "msg": error["msg"]}
            for error in exc.errors()
        ]})
    return await request_validation_exception_handler(request, exc)


@app.middleware("http")
async def require_authenticated_session(request: Request, call_next):
    if any(request.url.path.startswith(prefix) for prefix in PUBLIC_API_PREFIXES):
        response = await call_next(request)
        response.headers["Cache-Control"] = "private, no-store"
        return response
    if (
        request.method == "OPTIONS"
        or not request.url.path.startswith(settings.api_prefix)
        or request.url.path in PUBLIC_API_PATHS
    ):
        return await call_next(request)

    token = request.cookies.get(settings.auth_cookie_name)
    if request.method == "GET" and request.url.path == MOBILE_WEB_SESSION_PATH:
        authorization = request.headers.get("authorization", "")
        if not authorization.startswith("Bearer "):
            return JSONResponse(status_code=401, content={"detail": "Oturum açmanız gerekiyor"})
        token = authorization.removeprefix("Bearer ")
        if not re.fullmatch(r"[A-Za-z0-9_-]{64}", token):
            return JSONResponse(status_code=401, content={"detail": "Oturum açmanız gerekiyor"})
        request.state.mobile_web_token = token
    with SessionLocal() as db:
        user = auth.get_user_by_session(db, token)
        if not auth.is_registered(user):
            return JSONResponse(status_code=401, content={"detail": "Oturum açmanız gerekiyor"})
        member = auth.active_team_membership(db, user.id)
        request.state.owner_id = member.owner_id if member else user.id
        request.state.role = member.role if member else "owner"
        request.state.user = user
    actor = access.actor_id.set(user.id)
    try:
        return await call_next(request)
    finally:
        access.actor_id.reset(actor)


# CORS is registered after the authentication middleware so even 401 responses
# receive the required browser headers when the UI runs on another local port.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition"],
)


def get_work_order_or_404(
    work_order_id: uuid.UUID,
    user_id: uuid.UUID,
    db: Session,
    *,
    lock_for_update: bool = False,
) -> models.WorkOrder:
    query = (
        select(models.WorkOrder)
        .join(models.WorkOrder.vehicle)
        .options(selectinload(models.WorkOrder.dtc_codes))
        .where(
            models.WorkOrder.id == work_order_id,
            models.Vehicle.owner_id == user_id,
        )
    )
    if lock_for_update:
        query = query.with_for_update(of=models.WorkOrder)
    work_order = db.scalar(query)
    if work_order is None:
        raise HTTPException(status_code=404, detail="İş emri bulunamadı")
    return work_order


def get_invoice_or_404(
    invoice_id: uuid.UUID,
    user_id: uuid.UUID,
    db: Session,
    *,
    lock_for_update: bool = False,
) -> models.Invoice:
    query = (
        select(models.Invoice)
        .options(
            selectinload(models.Invoice.line_items),
            selectinload(models.Invoice.payments),
        )
        .where(
            models.Invoice.id == invoice_id,
            models.Invoice.owner_id == user_id,
        )
    )
    if lock_for_update:
        query = query.with_for_update()
    invoice = db.scalar(query)
    if invoice is None:
        raise HTTPException(status_code=404, detail="Fatura bulunamadı")
    return invoice


def get_inventory_part_or_404(
    part_id: uuid.UUID,
    user_id: uuid.UUID,
    db: Session,
    *,
    lock_for_update: bool = False,
) -> models.InventoryPart:
    query = select(models.InventoryPart).where(
        models.InventoryPart.id == part_id,
        models.InventoryPart.owner_id == user_id,
    )
    if lock_for_update:
        query = query.with_for_update()
    part = db.scalar(query)
    if part is None:
        raise HTTPException(status_code=404, detail="Stok parçası bulunamadı")
    return part


def get_appointment_or_404(
    appointment_id: uuid.UUID,
    user_id: uuid.UUID,
    db: Session,
    *,
    lock_for_update: bool = False,
) -> models.Appointment:
    query = select(models.Appointment).where(
        models.Appointment.id == appointment_id,
        models.Appointment.owner_id == user_id,
    )
    if lock_for_update:
        query = query.with_for_update().execution_options(populate_existing=True)
    appointment = db.scalar(query)
    if appointment is None:
        raise HTTPException(status_code=404, detail="Randevu bulunamadı")
    return appointment


def lock_workshop_schedule(owner_id: uuid.UUID, db: Session) -> None:
    # Serialize changes that claim a slot, while allowing foreign-key checks on the owner.
    db.scalar(select(models.User.id).where(models.User.id == owner_id).with_for_update(key_share=True))


def get_reminder_or_404(
    reminder_id: uuid.UUID,
    user_id: uuid.UUID,
    db: Session,
) -> models.MaintenanceReminder:
    reminder = db.scalar(
        select(models.MaintenanceReminder)
        .options(selectinload(models.MaintenanceReminder.vehicle))
        .where(
            models.MaintenanceReminder.id == reminder_id,
            models.MaintenanceReminder.owner_id == user_id,
        )
    )
    if reminder is None:
        raise HTTPException(status_code=404, detail="Bakım hatırlatması bulunamadı")
    return reminder


def ensure_owned_vehicle(
    vehicle_id: uuid.UUID, user_id: uuid.UUID, db: Session, *,
    lock_for_update: bool = False, require_active: bool = False,
) -> models.Vehicle:
    query = select(models.Vehicle).where(
        models.Vehicle.id == vehicle_id,
        models.Vehicle.owner_id == user_id,
    )
    if lock_for_update or require_active:
        query = query.with_for_update()
    vehicle = db.scalar(query)
    if vehicle is None:
        raise HTTPException(status_code=404, detail="Araç bulunamadı")
    if require_active and vehicle.archived_at:
        raise HTTPException(status_code=409, detail="Bu araç arşivde. Yeni kayıt açmak için önce arşivden çıkarın")
    return vehicle


def vehicle_has_history(vehicle_id):
    return or_(*(
        select(record.id).where(record.vehicle_id == vehicle_id).exists()
        for record in (models.WorkOrder, models.Appointment, models.MaintenanceReminder)
    ))


def vehicle_read(vehicle: models.Vehicle, db: Session) -> schemas.VehicleRead:
    return schemas.VehicleRead.model_validate(vehicle).model_copy(
        update={"has_history": bool(db.scalar(select(vehicle_has_history(vehicle.id))))},
    )


def get_technician_or_404(
    technician_id: uuid.UUID,
    user_id: uuid.UUID,
    db: Session,
    *,
    require_active: bool = False,
) -> models.Technician:
    technician_record = db.scalar(
        select(models.Technician).where(
            models.Technician.id == technician_id,
            models.Technician.owner_id == user_id,
        )
    )
    if technician_record is None:
        raise HTTPException(status_code=404, detail="Usta kaydı bulunamadı")
    if require_active and not technician_record.active:
        raise HTTPException(status_code=409, detail="Pasif usta yeni bir işe atanamaz")
    return technician_record


def resolve_technician_assignment(
    *,
    user_id: uuid.UUID,
    technician_id: uuid.UUID | None,
    legacy_name: str | None,
    db: Session,
    require_active: bool = True,
) -> tuple[uuid.UUID | None, str | None]:
    if technician_id is not None:
        technician_record = get_technician_or_404(
            technician_id, user_id, db, require_active=require_active
        )
        return technician_record.id, technician_record.full_name
    return None, legacy_name.strip() if legacy_name and legacy_name.strip() else None


def ensure_technician_available(
    *,
    user_id: uuid.UUID,
    technician_id: uuid.UUID | None,
    technician_name: str | None,
    scheduled_start: datetime,
    scheduled_end: datetime,
    appointment_status: str,
    db: Session,
    exclude_id: uuid.UUID | None = None,
    suggest_slots: bool = False,
) -> None:
    if (technician_id is None and not technician_name) or appointment_status in scheduling.NON_BLOCKING_APPOINTMENT_STATUSES:
        return
    appointment = models.Appointment
    same_name = func.lower(appointment.assigned_technician) == (technician_name or "").strip().lower()
    assignment_filter = same_name if technician_id is None else or_(
        appointment.technician_id == technician_id,
        and_(appointment.technician_id.is_(None), same_name),
    )
    busy = select(appointment.scheduled_start, appointment.scheduled_end).where(
        appointment.owner_id == user_id,
        assignment_filter,
        appointment.status.not_in(scheduling.NON_BLOCKING_APPOINTMENT_STATUSES),
    )
    if exclude_id is not None:
        busy = busy.where(appointment.id != exclude_id)
    conflict = db.execute(busy.where(
        appointment.scheduled_start < scheduled_end,
        appointment.scheduled_end > scheduled_start,
    ).limit(1)).first()
    if conflict is None:
        return
    message = "Bu usta için seçilen saat aralığında başka bir randevu var"
    if not suggest_slots:
        raise HTTPException(status_code=409, detail=message)
    horizon = scheduling.SUGGESTION_HORIZON
    occupied = [
        (schemas.to_utc(start), schemas.to_utc(end))
        for start, end in db.execute(busy.where(
            appointment.scheduled_start < scheduled_end + horizon,
            appointment.scheduled_end > scheduled_start - horizon,
        ))
    ]
    slots = scheduling.nearby_appointment_slots(
        scheduled_start, scheduled_end, occupied, now=datetime.now(timezone.utc),
    )
    raise HTTPException(status_code=409, detail={
        "code": "technician_conflict",
        "message": message,
        "suggestions": [
            schemas.AppointmentSlot(scheduled_start=start, scheduled_end=end).model_dump(mode="json")
            for start, end in slots
        ],
    })


def technician_reads(user_id: uuid.UUID, db: Session) -> list[schemas.TechnicianRead]:
    records = list(
        db.scalars(
            select(models.Technician)
            .where(models.Technician.owner_id == user_id)
            .order_by(models.Technician.active.desc(), models.Technician.full_name)
        ).all()
    )
    now = datetime.now(timezone.utc)
    horizon = now + timedelta(days=7)
    appointment_rows = db.execute(
        select(
            models.Appointment.technician_id,
            models.Appointment.scheduled_start,
            models.Appointment.scheduled_end,
        ).where(
            models.Appointment.owner_id == user_id,
            models.Appointment.technician_id.is_not(None),
            models.Appointment.status.not_in(("completed", "cancelled", "no_show")),
            models.Appointment.scheduled_start < horizon,
            models.Appointment.scheduled_end > now,
        )
    ).all()
    scheduled_by_technician: dict[uuid.UUID, Decimal] = {}
    for technician_id, start, end in appointment_rows:
        clipped_start = max(start, now)
        clipped_end = min(end, horizon)
        scheduled_by_technician[technician_id] = (
            scheduled_by_technician.get(technician_id, Decimal("0"))
            + technician_service.appointment_hours(clipped_start, clipped_end)
        )

    work_order_rows = db.execute(
        select(models.WorkOrder.technician_id, func.count())
        .join(models.WorkOrder.vehicle)
        .where(
            models.Vehicle.owner_id == user_id,
            models.WorkOrder.technician_id.is_not(None),
            models.WorkOrder.status.not_in(("completed", "cancelled")),
        )
        .group_by(models.WorkOrder.technician_id)
    ).all()
    active_orders_by_technician = dict(work_order_rows)

    result: list[schemas.TechnicianRead] = []
    for record in records:
        scheduled_hours = scheduled_by_technician.get(record.id, Decimal("0"))
        active_work_orders = active_orders_by_technician.get(record.id, 0)
        utilization = technician_service.utilization_percent(
            scheduled_hours, record.weekly_capacity_hours
        )
        result.append(
            schemas.TechnicianRead(
                id=record.id,
                full_name=record.full_name,
                specialty=record.specialty,
                phone=record.phone,
                notification_user_id=record.notification_user_id,
                weekly_capacity_hours=record.weekly_capacity_hours,
                color=record.color,
                active=record.active,
                scheduled_hours_next_7_days=scheduled_hours,
                active_work_orders=active_work_orders,
                utilization_percent=utilization,
                workload_state=technician_service.workload_state(
                    utilization, active_work_orders
                ),
                created_at=record.created_at,
                updated_at=record.updated_at,
            )
        )
    return result


def reminder_read(
    reminder: models.MaintenanceReminder, appointment: models.Appointment | None = None,
) -> schemas.MaintenanceReminderRead:
    current_mileage = reminder.vehicle.mileage
    state, reason = scheduling.assess_reminder(
        status=reminder.status,
        due_date=reminder.due_date,
        due_mileage=reminder.due_mileage,
        current_mileage=current_mileage,
    )
    return schemas.MaintenanceReminderRead(
        id=reminder.id,
        vehicle_id=reminder.vehicle_id,
        title=reminder.title,
        due_date=reminder.due_date,
        due_mileage=reminder.due_mileage,
        current_mileage=current_mileage,
        status=reminder.status,
        due_state=state,
        overdue_reason=reason,
        notes=reminder.notes,
        completed_at=reminder.completed_at,
        completed_mileage=reminder.completed_mileage,
        appointment=schemas.AppointmentRead.model_validate(appointment) if appointment is not None else None,
        created_at=reminder.created_at,
        updated_at=reminder.updated_at,
    )


def get_inspection_or_404(
    inspection_id: uuid.UUID,
    user_id: uuid.UUID,
    db: Session,
) -> models.InspectionReport:
    report = db.scalar(
        select(models.InspectionReport)
        .options(
            selectinload(models.InspectionReport.items),
            selectinload(models.InspectionReport.work_order).selectinload(models.WorkOrder.vehicle),
        )
        .where(
            models.InspectionReport.id == inspection_id,
            models.InspectionReport.owner_id == user_id,
        )
    )
    if report is None:
        raise HTTPException(status_code=404, detail="Araç kontrol formu bulunamadı")
    return report


def inspection_read(report: models.InspectionReport) -> schemas.InspectionReportRead:
    summary = inspection.summarize(report.items)
    return schemas.InspectionReportRead(
        id=report.id,
        work_order_id=report.work_order_id,
        status=report.status,
        odometer=report.odometer,
        technician_name=report.technician_name,
        notes=report.notes,
        mechanic_approved=report.mechanic_approved,
        completed_at=report.completed_at,
        created_at=report.created_at,
        updated_at=report.updated_at,
        items=[schemas.InspectionItemRead.model_validate(item) for item in report.items],
        **summary,
    )


def get_estimate_or_404(
    estimate_id: uuid.UUID,
    user_id: uuid.UUID,
    db: Session,
    *,
    lock_for_update: bool = False,
) -> models.Estimate:
    query = (
        select(models.Estimate)
        .options(
            selectinload(models.Estimate.line_items),
            selectinload(models.Estimate.work_order).selectinload(models.WorkOrder.vehicle),
        )
        .where(
            models.Estimate.id == estimate_id,
            models.Estimate.owner_id == user_id,
        )
    )
    if lock_for_update:
        work_order_id = db.scalar(
            select(models.Estimate.work_order_id).where(
                models.Estimate.id == estimate_id, models.Estimate.owner_id == user_id
            )
        )
        get_work_order_or_404(work_order_id, user_id, db, lock_for_update=True)
        query = query.with_for_update()
    estimate_record = db.scalar(query)
    if estimate_record is None:
        raise HTTPException(status_code=404, detail="Teklif bulunamadı")
    return estimate_record


def work_order_estimate_query(work_order_id):
    approved = models.Estimate.status.in_(("approved", "converted"))
    return (
        select(models.Estimate)
        .where(models.Estimate.work_order_id == work_order_id)
        .order_by(approved.desc(), (models.Estimate.status == "sent").desc(), models.Estimate.version.desc())
        .limit(1)
    )


def work_order_estimate(work_order_id: uuid.UUID, db: Session) -> models.Estimate | None:
    return db.scalar(work_order_estimate_query(work_order_id))


def deposit_state(record: models.Estimate) -> schemas.DepositState:
    if record.deposit_required == 0:
        return "not_required"
    if record.deposit is not None:
        return "refunded" if record.deposit.refund else "paid"
    if record.status != "approved":
        return "awaiting_approval"
    return "expired" if estimate.is_expired(record.deposit_due_at) else "awaiting_payment"


def require_repair_clearance(record: models.Estimate | None) -> None:
    if record is None:
        return
    if record.status not in {"approved", "converted"}:
        raise HTTPException(status_code=409, detail="İşleme başlamak için müşteri teklifi onaylamalı")
    if deposit_state(record) not in {"not_required", "paid"}:
        raise HTTPException(status_code=409, detail="Kapora ödenmeden onarım veya usta ataması yapılamaz")


def require_no_open_part_orders(db: Session, work_order_id: uuid.UUID) -> None:
    if db.scalar(select(
        select(models.PartOrder.id).where(
            models.PartOrder.work_order_id == work_order_id, models.PartOrder.status == "ordered",
        ).exists()
    )):
        raise HTTPException(status_code=409, detail="İş emri tamamlanmadan önce açık parça siparişlerini sonuçlandırın")


def check_repair_appointment(
    order: models.WorkOrder,
    vehicle_id: uuid.UUID,
    db: Session,
    *,
    requires_clearance: bool,
) -> None:
    if order.vehicle_id != vehicle_id:
        raise HTTPException(status_code=422, detail="Randevu ve iş emri aynı araca ait olmalıdır")
    if requires_clearance:
        if order.status == "cancelled" or order.delivered_at:
            raise HTTPException(status_code=409, detail="Bu iş emrine servis randevusu planlanamaz")
        require_repair_clearance(work_order_estimate(order.id, db))


def has_pending_extra(record: models.Estimate) -> bool:
    return any(item.status == "pending" for item in record.extras)


def can_request_extra(record: models.Estimate) -> bool:
    return (
        record.status in {"approved", "converted"}
        and deposit_state(record) == "paid"
        and record.work_order.status != "cancelled"
        and not record.work_order.delivered_at
        and not has_pending_extra(record)
    )


def can_refund_deposit(record: models.Estimate) -> bool:
    invoice = record.converted_invoice
    return (
        record.status in {"approved", "converted"}
        and record.deposit is not None
        and record.deposit.method in {"test_card", "cash", "card_pos", "bank_transfer"}
        and record.deposit.refund is None
        and not record.work_order.delivered_at
        and (invoice is None or (
            invoice.status != "cancelled" and all(payment.id == record.deposit.id for payment in invoice.payments)
        ))
    )


def revised_estimate_total(record: models.Estimate) -> Decimal:
    return record.total_amount + sum(
        (extra.charged_amount for extra in record.extras if extra.status == "approved"), Decimal("0")
    )


def estimate_tax_breakdown(
    record: models.Estimate,
    extras: tuple[tuple[Decimal, Decimal | None], ...] = (),
) -> list[schemas.TaxBreakdown]:
    return finance.tax_breakdown(
        ((item.line_total, item.tax_rate) for item in record.line_items),
        record.discount_amount,
        record.tax_rate,
        extras=extras,
    )


def estimate_payment_summary(record: models.Estimate) -> dict:
    paid = record.deposit.amount if record.deposit and not record.deposit.refund else Decimal("0")
    revised_total = revised_estimate_total(record)
    balance = finance.money(revised_total - paid)
    available = False
    if record.converted_invoice_id:
        invoice = record.converted_invoice
        if invoice and invoice.status != "cancelled":
            balance = finance.balance_due(invoice)
            available = record.work_order.status == "completed" and balance > 0 and not has_pending_extra(record)
    groups = estimate_tax_breakdown(record)
    approved_extras = tuple((item.line_total, item.tax_rate) for item in record.extras if item.status == "approved")
    return {
        "deposit_required": record.deposit_required,
        "deposit_paid": paid,
        "deposit_state": deposit_state(record),
        "deposit_due_at": record.deposit_due_at,
        "balance_due": Decimal("0.00") if record.status == "cancelled" else balance,
        "balance_payment_available": available and settings.test_card_payments_enabled,
        "revised_total": revised_total,
        "tax_breakdown": groups,
        "revised_tax_breakdown": estimate_tax_breakdown(record, approved_extras) if approved_extras else groups,
        "extras": [schemas.EstimateExtraRead.model_validate(item) for item in record.extras],
        "refund": schemas.DepositRefundRead.model_validate(record.deposit.refund)
        if record.deposit and record.deposit.refund else None,
    }


def estimate_read(estimate_record: models.Estimate) -> schemas.EstimateRead:
    invoice = estimate_record.converted_invoice
    payment = estimate_payment_summary(estimate_record)
    return schemas.EstimateRead(
        id=estimate_record.id,
        work_order_id=estimate_record.work_order_id,
        converted_invoice_id=estimate_record.converted_invoice_id,
        invoice_summary=schemas.EstimateInvoiceSummary(
            status=invoice.status, total_amount=invoice.total_amount,
            paid_amount=finance.paid_amount(invoice),
            balance_due=Decimal("0.00") if invoice.status == "cancelled" else payment["balance_due"],
        ) if invoice is not None else None,
        estimate_number=estimate_record.estimate_number,
        version=estimate_record.version,
        status=estimate_display_status(estimate_record),
        currency=estimate_record.currency,
        subtotal=estimate_record.subtotal,
        discount_amount=estimate_record.discount_amount,
        tax_rate=estimate_record.tax_rate,
        tax_amount=estimate_record.tax_amount,
        total_amount=estimate_record.total_amount,
        notes=estimate_record.notes,
        valid_until=estimate_record.valid_until,
        approval_expires_at=estimate_record.approval_expires_at,
        responded_at=estimate_record.responded_at,
        response_note=estimate_record.response_note,
        created_at=estimate_record.created_at,
        updated_at=estimate_record.updated_at,
        can_request_extra=can_request_extra(estimate_record),
        can_refund_deposit=can_refund_deposit(estimate_record),
        deposit_payment=schemas.PaymentRead.model_validate(estimate_record.deposit) if estimate_record.deposit else None,
        line_items=[
            schemas.EstimateLineRead.model_validate(item) for item in estimate_record.line_items
        ],
        **payment,
    )


def public_estimate_or_404(
    estimate_id: uuid.UUID,
    token: str | None,
    db: Session,
    request: Request,
    *,
    lock_for_update: bool = False,
) -> models.Estimate:
    query = (
        select(models.Estimate)
        .options(
            selectinload(models.Estimate.line_items),
            selectinload(models.Estimate.work_order).selectinload(models.WorkOrder.vehicle),
        )
        .where(models.Estimate.id == estimate_id)
    )
    if token is None:
        account = customer_portal.require_customer(request, db)
        scope = and_(customer_portal.shared_estimate_condition(), models.WorkOrder.customer_email == account.email)
        if lock_for_update:
            # The contact editor takes this same lock before changing who can access the visit.
            work_order_id = db.scalar(select(models.WorkOrder.id).join(models.Estimate, models.Estimate.work_order_id == models.WorkOrder.id)
                .where(models.Estimate.id == estimate_id, scope).with_for_update(of=models.WorkOrder))
            if work_order_id is None:
                raise HTTPException(status_code=404, detail="Teklif bulunamadı")
            query = query.with_for_update(of=models.Estimate)
        record = db.scalar(query.join(models.Estimate.work_order).where(scope))
        if record is None:
            raise HTTPException(status_code=404, detail="Teklif bulunamadı")
        return record
    if lock_for_update:
        owner_and_order = db.execute(
            select(models.Estimate.owner_id, models.Estimate.work_order_id).where(
                models.Estimate.id == estimate_id,
                models.Estimate.approval_token_hash == estimate.token_hash(token),
            )
        ).one_or_none()
        if owner_and_order is None:
            raise HTTPException(status_code=404, detail="Teklif bağlantısı geçersiz")
        owner_id, work_order_id = owner_and_order
        get_work_order_or_404(work_order_id, owner_id, db, lock_for_update=True)
        query = query.with_for_update()
    estimate_record = db.scalar(query)
    if estimate_record is None or not estimate.token_matches(
        token, estimate_record.approval_token_hash
    ):
        raise HTTPException(status_code=404, detail="Teklif bağlantısı geçersiz")
    return estimate_record


def customer_next_action(record: models.Estimate, payment: dict) -> schemas.CustomerNextAction | None:
    order = record.work_order
    if order.delivered_at or order.status == "cancelled" or record.status == "cancelled":
        return None
    if record.status == "sent":
        return "approve_estimate"
    if payment["deposit_state"] == "awaiting_payment":
        return "pay_deposit" if settings.test_card_payments_enabled else None
    if payment["deposit_state"] == "expired":
        return "request_deposit_extension"
    if has_pending_extra(record):
        return "review_extra"
    if order.status != "completed":
        return "await_workshop"
    if record.converted_invoice is None or record.converted_invoice.status == "cancelled":
        return "await_invoice"
    if payment["balance_due"] > 0:
        return "pay_balance" if settings.test_card_payments_enabled else None
    return "collect_vehicle"


def visible_customer_update(order: models.WorkOrder, *, closed: bool = False) -> tuple[date | None, time | None, str | None]:
    show_date = not closed and not order.delivered_at and order.customer_show_delivery_date
    expected_date = order.expected_delivery_on if show_date else None
    expected_time = order.expected_delivery_time if expected_date and order.customer_show_delivery_time else None
    note = order.customer_update_note if not closed and order.customer_show_note else None
    return expected_date, expected_time, note


def customer_delivery_update(order: models.WorkOrder, *, closed: bool = False) -> schemas.CustomerDeliveryUpdate:
    expected_date, expected_time, note = visible_customer_update(order, closed=closed)
    return schemas.CustomerDeliveryUpdate(
        expected_delivery_on=expected_date,
        expected_delivery_time=expected_time,
        note=note,
        updated_at=order.customer_visible_updated_at if expected_date or note else None,
    )


def service_tracking_progress(
    order: models.WorkOrder, *, closed: bool, next_action: schemas.CustomerNextAction | None = None,
    approved_at: datetime | None = None, deposit_paid_at: datetime | None = None, refunded_at: datetime | None = None,
) -> schemas.CustomerProgressRead:
    events = [
        ("opened", order.created_at),
        ("approved", approved_at),
        ("deposit_paid", deposit_paid_at),
        ("repair_completed", order.completed_at),
        ("delivered", order.delivered_at),
        ("refunded", refunded_at),
    ]
    milestones = [
        schemas.CustomerProgressMilestone(event=event, at=at)
        for event, at in events if at is not None
    ]
    milestones.sort(key=lambda milestone: milestone.at)
    return schemas.CustomerProgressRead(
        **customer_delivery_update(order, closed=closed).model_dump(),
        status="cancelled" if closed else customer_portal.order_status(order),
        next_action=next_action,
        milestones=milestones,
    )


def customer_progress(
    record: models.Estimate, status: str, payment: dict,
) -> schemas.CustomerProgressRead | None:
    if status not in {"sent", "approved", "converted", "cancelled"}:
        return None
    order = record.work_order
    deposit = record.deposit
    refund = deposit.refund if deposit else None
    return service_tracking_progress(
        order, closed=order.status == "cancelled" or status == "cancelled",
        next_action=customer_next_action(record, payment), approved_at=record.responded_at,
        deposit_paid_at=deposit.received_at if deposit else None, refunded_at=refund.created_at if refund else None,
    )


def public_estimate_read(
    estimate_record: models.Estimate,
    workshop_name: str,
) -> schemas.EstimatePublicRead:
    vehicle = estimate_record.work_order.vehicle
    vehicle_description = " ".join(
        part for part in [vehicle.brand, vehicle.model, str(vehicle.model_year or "")] if part
    )
    status = estimate_display_status(estimate_record)
    payment = estimate_payment_summary(estimate_record)
    return schemas.EstimatePublicRead(
        id=estimate_record.id,
        estimate_number=estimate_record.estimate_number,
        status=status,
        workshop_name=workshop_name,
        handover=customer_handover(estimate_record.work_order) if status == "converted" else None,
        vehicle_code=vehicle.anonymous_code,
        vehicle_description=vehicle_description,
        complaint=estimate_record.work_order.customer_complaint,
        currency=estimate_record.currency,
        subtotal=estimate_record.subtotal,
        discount_amount=estimate_record.discount_amount,
        tax_rate=estimate_record.tax_rate,
        tax_amount=estimate_record.tax_amount,
        total_amount=estimate_record.total_amount,
        notes=estimate_record.notes,
        valid_until=estimate_record.valid_until,
        approval_expires_at=estimate_record.approval_expires_at,
        responded_at=estimate_record.responded_at,
        response_note=estimate_record.response_note,
        line_items=[
            schemas.EstimateLineRead.model_validate(item) for item in estimate_record.line_items
        ],
        service_progress=customer_progress(estimate_record, status, payment),
        **payment,
    )


def estimate_display_status(record: models.Estimate) -> str:
    if record.status == "sent" and estimate.is_expired(record.approval_expires_at):
        return "expired"
    return record.status


def require_no_pending_extra(db: Session, invoice_id: uuid.UUID) -> None:
    if db.scalar(select(finance.invoice_pending_extra(invoice_id))):
        raise HTTPException(status_code=409, detail="Ek masraf kararı tamamlanmadan tahsilat veya teslim yapılamaz")


def apply_invoice_stock(
    db: Session, invoice: models.Invoice, items: list[models.InvoiceLineItem], *, estimate_id: uuid.UUID | None = None,
) -> int:
    part_requirements = stock_allocation.requirements(items)
    parts = stock_allocation.available_parts(db, invoice.owner_id, part_requirements, estimate_id=estimate_id)
    costs = {part.id: part.purchase_price for part in parts if part.purchase_price > 0}
    for item in items:
        item.part_unit_cost = costs.get(item.inventory_part_id)
    for part in parts:
        delta, balance = inventory.apply_movement(part.stock_quantity, "invoice_sale", part_requirements[part.id])
        part.stock_quantity = balance
        db.add(models.StockMovement(
            part_id=part.id, created_by_id=invoice.owner_id, movement_type="invoice_sale",
            quantity_delta=delta, balance_after=balance, reference_type="invoice",
            reference_id=invoice.id, notes=invoice.invoice_number,
            created_at=datetime.now(timezone.utc),
        ))
    if estimate_id is not None:
        stock_allocation.consume(db, estimate_id)
    return len(parts)


def build_invoice_record(
    *,
    work_order: models.WorkOrder,
    payload: schemas.InvoiceCreate,
    user_id: uuid.UUID,
    db: Session,
    base_line_count: int | None = None,
    estimate_id: uuid.UUID | None = None,
) -> tuple[models.Invoice, int]:
    if db.scalar(select(models.Invoice.id).where(models.Invoice.work_order_id == work_order.id)):
        raise HTTPException(status_code=409, detail="Bu iş emri için zaten fatura oluşturulmuş")

    try:
        line_totals, subtotal, tax_amount, total_amount = finance.calculate_invoice(
            payload.line_items,
            payload.discount_amount,
            payload.tax_rate,
            base_line_count=base_line_count,
        )
    except finance.FinanceValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    invoice_id = uuid.uuid4()
    invoice = models.Invoice(
        id=invoice_id,
        owner_id=user_id,
        work_order_id=work_order.id,
        invoice_number=f"FTR-{datetime.now(timezone.utc).year}-{invoice_id.hex[:8].upper()}",
        subtotal=subtotal,
        discount_amount=finance.money(payload.discount_amount),
        tax_rate=payload.tax_rate,
        tax_amount=tax_amount,
        total_amount=total_amount,
        notes=payload.notes,
        due_date=payload.due_date,
        line_items=[
            models.InvoiceLineItem(
                item_type=item.item_type,
                inventory_part_id=item.inventory_part_id,
                description=item.description.strip(),
                quantity=item.quantity,
                unit_price=item.unit_price,
                line_total=line_totals[index],
                tax_rate=item.tax_rate,
                discount_eligible=base_line_count is None or index < base_line_count,
            )
            for index, item in enumerate(payload.line_items)
        ],
    )
    db.add(invoice)
    if work_order.customer_email is not None:
        invoice.customer_notification = models.CustomerInvoiceNotification(recipient_email=work_order.customer_email)
    return invoice, apply_invoice_stock(db, invoice, invoice.line_items, estimate_id=estimate_id)


def validate_estimate_payload(
    payload: schemas.EstimateCreate,
    user_id: uuid.UUID,
    db: Session,
) -> tuple[list[Decimal], Decimal, Decimal, Decimal]:
    if payload.valid_until < scheduling.workshop_today():
        raise HTTPException(status_code=422, detail="Teklif geçerlilik tarihi geçmişte olamaz")
    part_ids: set[uuid.UUID] = set()
    for item in payload.line_items:
        if item.inventory_part_id is None:
            continue
        if item.item_type != "part":
            raise HTTPException(
                status_code=422,
                detail="Stok kartı yalnızca parça türündeki teklif kalemine bağlanabilir",
            )
        part_ids.add(item.inventory_part_id)
    if part_ids:
        owned_part_ids = set(
            db.scalars(
                select(models.InventoryPart.id).where(
                    models.InventoryPart.owner_id == user_id,
                    models.InventoryPart.active.is_(True),
                    models.InventoryPart.id.in_(part_ids),
                )
            ).all()
        )
        if owned_part_ids != part_ids:
            raise HTTPException(status_code=404, detail="Teklif kalemlerindeki stok parçası bulunamadı")
    try:
        return finance.calculate_invoice(
            payload.line_items,
            payload.discount_amount,
            payload.tax_rate,
        )
    except finance.FinanceValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def apply_estimate_payload(
    estimate_record: models.Estimate,
    payload: schemas.EstimateCreate,
    user_id: uuid.UUID,
    db: Session,
) -> None:
    line_totals, subtotal, tax_amount, total_amount = validate_estimate_payload(
        payload, user_id, db
    )
    estimate_record.subtotal = subtotal
    estimate_record.discount_amount = finance.money(payload.discount_amount)
    estimate_record.tax_rate = payload.tax_rate
    estimate_record.tax_amount = tax_amount
    estimate_record.total_amount = total_amount
    if payload.deposit_mode == "percent":
        if not 0 < payload.deposit_value <= 100:
            raise HTTPException(status_code=422, detail="Kapora oranı 0 ile 100 arasında olmalıdır")
        required = finance.money(total_amount * payload.deposit_value / 100)
        if total_amount > 0:
            required = max(finance.MONEY, required)
    elif payload.deposit_mode == "fixed":
        required = finance.money(payload.deposit_value)
        if not 0 < required <= total_amount:
            raise HTTPException(status_code=422, detail="Sabit kapora teklif toplamını aşamaz ve sıfırdan büyük olmalıdır")
    else:
        required = total_amount
    estimate_record.deposit_mode = payload.deposit_mode
    estimate_record.deposit_value = payload.deposit_value
    estimate_record.deposit_required = required
    estimate_record.notes = payload.notes.strip() if payload.notes else None
    estimate_record.valid_until = payload.valid_until
    estimate_record.line_items = [
        models.EstimateLineItem(
            inventory_part_id=item.inventory_part_id,
            item_type=item.item_type,
            description=item.description.strip(),
            quantity=item.quantity,
            unit_price=item.unit_price,
            line_total=line_totals[index],
            tax_rate=item.tax_rate,
            position=index + 1,
        )
        for index, item in enumerate(payload.line_items)
    ]


def get_card_challenge_or_404(
    challenge_id: uuid.UUID,
    token: str,
    user_id: uuid.UUID,
    db: Session,
    *,
    lock_for_update: bool = False,
) -> models.CardPaymentChallenge:
    query = (
        select(models.CardPaymentChallenge)
        .where(
            models.CardPaymentChallenge.id == challenge_id,
            models.CardPaymentChallenge.owner_id == user_id,
            models.CardPaymentChallenge.estimate_id.is_(None),
        )
    )
    if lock_for_update:
        query = query.with_for_update()
    challenge = db.scalar(query)
    if challenge is None or not test_bank.token_matches(token, challenge.token_hash):
        raise HTTPException(status_code=404, detail="3D Secure işlemi bulunamadı")
    return challenge


def evaluation_run_to_read(run: models.EvaluationRun) -> schemas.EvaluationRunRead:
    return schemas.EvaluationRunRead(
        id=run.id,
        modes=run.modes,
        top_k=run.top_k,
        query_count=run.query_count,
        metrics=[schemas.EvaluationModeMetrics.model_validate(item) for item in run.metrics_json],
        details=[schemas.EvaluationDetail.model_validate(item) for item in run.details_json],
        best_mode=run.best_mode,
        created_at=run.created_at,
    )


@app.get(f"{settings.api_prefix}/health")
def health(db: Session = Depends(get_db)) -> dict[str, str]:
    db.execute(text("SELECT 1"))
    return {"status": "ok", "service": settings.app_name}


@app.post(
    f"{settings.api_prefix}/auth/register",
    response_model=schemas.AuthResponse,
    status_code=status.HTTP_201_CREATED,
)
def register(
    payload: schemas.RegistrationRequest,
    db: Session = Depends(get_db),
) -> schemas.AuthResponse:
    try:
        user = auth.register_user(db, payload)
    except auth.RegistrationConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return auth.account_response(db, user)


@app.post(
    f"{settings.api_prefix}/auth/request-otp",
    response_model=schemas.AuthMessage,
    status_code=status.HTTP_202_ACCEPTED,
)
def request_login_otp(
    payload: schemas.OTPRequest,
    response: Response,
    db: Session = Depends(get_db),
) -> schemas.AuthMessage:
    try:
        email = str(payload.email)
        password = payload.password.get_secret_value()
        reviewer_session = auth.sign_in_play_reviewer(db, email, password, payload.language)
        if reviewer_session:
            user, token = reviewer_session
            set_auth_cookie(response, token)
            return schemas.AuthMessage(
                message="Signed in" if payload.language == "en" else "Giriş yapıldı",
                user=auth.account_response(db, user).user,
            )
        needs_password_setup = auth.request_otp(db, email, password, payload.language)
    except auth.UserNotRegisteredError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except auth.InvalidPasswordError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    except auth.PasswordRateLimitError as exc:
        raise HTTPException(status_code=429, detail="Parola deneme sınırına ulaşıldı. Birkaç dakika sonra tekrar deneyin",
                            headers={"Retry-After": str(exc.retry_after)}) from exc
    except auth.OTPRateLimitError as exc:
        raise HTTPException(
            status_code=429,
            detail=f"Yeni kod için {exc.retry_after} saniye bekleyin",
            headers={"Retry-After": str(exc.retry_after)},
        ) from exc
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Giriş kodu hazırlanamadı") from exc

    if settings.local_auth_enabled:
        message = "Local login code is ready" if payload.language == "en" else "Yerel giriş kodu hazır"
    else:
        message = (
            "Login code sent to your email"
            if payload.language == "en"
            else "Giriş kodu e-posta adresinize gönderildi"
        )
    return schemas.AuthMessage(
        message=message,
        mailpit_url=(settings.mailpit_public_url if not settings.local_auth_enabled and settings.smtp_host == "mailpit" else None),
        local_code=settings.local_login_code if settings.local_auth_enabled else None,
        needs_password_setup=needs_password_setup,
    )


@app.post(f"{settings.api_prefix}/auth/verify", response_model=schemas.AuthResponse)
def verify_login_otp(
    payload: schemas.OTPVerify,
    response: Response,
    db: Session = Depends(get_db),
) -> schemas.AuthResponse:
    try:
        user, token = auth.verify_otp(db, str(payload.email), payload.password.get_secret_value(), payload.code, payload.language)
    except auth.UserNotRegisteredError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (auth.OTPInvalidError, auth.InvalidPasswordError) as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    except auth.PasswordRateLimitError as exc:
        raise HTTPException(status_code=429, detail="Parola deneme sınırına ulaşıldı. Birkaç dakika sonra tekrar deneyin",
                            headers={"Retry-After": str(exc.retry_after)}) from exc

    set_auth_cookie(response, token)
    return auth.account_response(db, user)


@app.post(f"{settings.api_prefix}/auth/password-reset/request", status_code=status.HTTP_202_ACCEPTED)
def request_password_reset(
    payload: schemas.PasswordResetRequest,
    background: BackgroundTasks,
) -> dict[str, str]:
    background.add_task(auth.send_password_reset_email, str(payload.email), payload.language)
    return {
        "message": (
            "If the address is registered, a reset code will be sent."
            if payload.language == "en" else "Adres kayıtlıysa parola sıfırlama kodu gönderilecek."
        ),
    }


@app.post(f"{settings.api_prefix}/auth/password-reset/confirm", status_code=status.HTTP_204_NO_CONTENT)
def confirm_password_reset(
    payload: schemas.PasswordResetConfirm,
    db: Session = Depends(get_db),
) -> None:
    try:
        auth.reset_password(db, str(payload.email), payload.code, payload.password.get_secret_value())
    except auth.OTPInvalidError as exc:
        detail = "Invalid or expired code" if payload.language == "en" else str(exc)
        raise HTTPException(status_code=400, detail=detail) from exc
    except auth.InvalidPasswordError as exc:
        detail = "The review account requires at least 15 characters" if payload.language == "en" else str(exc)
        raise HTTPException(status_code=400, detail=detail) from exc


def set_auth_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=settings.auth_cookie_name,
        value=token,
        max_age=settings.session_expiry_days * 24 * 60 * 60,
        httponly=True,
        secure=settings.auth_cookie_secure,
        samesite="lax",
        path="/",
    )


@app.get(f"{settings.api_prefix}/auth/me", response_model=schemas.AuthResponse)
def current_user(request: Request, db: Session = Depends(get_db)) -> schemas.AuthResponse:
    return auth.account_response(db, request.state.user)


@app.get(MOBILE_WEB_SESSION_PATH, include_in_schema=False)
def mobile_web_session(request: Request, page: str = "/") -> Response:
    if page not in MOBILE_WEB_PAGES:
        raise HTTPException(status_code=400, detail="Geçersiz uygulama sayfası")
    response = RedirectResponse(page, status_code=303, headers={"Cache-Control": "private, no-store"})
    set_auth_cookie(response, request.state.mobile_web_token)
    return response


@app.post(f"{settings.api_prefix}/auth/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(request: Request, response: Response, db: Session = Depends(get_db)) -> Response:
    auth.delete_session(
        db,
        request.cookies.get(settings.auth_cookie_name),
        request.state.user.id,
    )
    response.delete_cookie(settings.auth_cookie_name, path="/")
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@app.patch(f"{settings.api_prefix}/auth/preferences", response_model=schemas.AuthResponse)
def update_user_preferences(
    payload: schemas.UserPreferencesUpdate,
    request: Request,
    db: Session = Depends(get_db),
) -> schemas.AuthResponse:
    user = db.get(models.User, request.state.user.id)
    if user is None:
        raise HTTPException(status_code=401, detail="Oturum geçersiz")
    user.preferred_language = payload.preferred_language
    auth.add_audit_event(
        db,
        user.id,
        "account.language_updated",
        entity_type="user",
        entity_id=user.id,
        event_data={"language": payload.preferred_language},
    )
    db.commit()
    db.refresh(user)
    return auth.account_response(db, user)


@app.patch(f"{settings.api_prefix}/auth/profile", response_model=schemas.AuthResponse)
def update_profile(
    payload: schemas.UserProfileUpdate,
    request: Request,
    db: Session = Depends(get_db),
) -> schemas.AuthResponse:
    user = db.get(models.User, request.state.user.id)
    if user is None:
        raise HTTPException(status_code=401, detail="Oturum geçersiz")
    if request.state.role != "owner":
        payload = payload.model_copy(update={"workshop_name": user.workshop_name})
    try:
        updated = auth.update_profile(db, user, payload)
    except auth.RegistrationConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return auth.account_response(db, updated)


@app.get(
    f"{settings.api_prefix}/auth/activity",
    response_model=list[schemas.AuditEventRead],
)
def account_activity(
    request: Request,
    db: Session = Depends(get_db),
) -> list[schemas.AuditEventRead]:
    query = (
        select(models.AuditEvent, models.User.full_name)
        .outerjoin(models.User, models.User.id == models.AuditEvent.actor_id)
        .order_by(models.AuditEvent.created_at.desc())
        .limit(50)
    )
    if request.state.role == "owner":
        query = query.where(models.AuditEvent.user_id == request.state.owner_id)
    else:
        query = query.where(models.AuditEvent.actor_id == request.state.user.id)
    events = []
    for event, actor_name in db.execute(query):
        data = schemas.AuditEventRead.model_validate(event)
        data.actor_name = actor_name
        events.append(data)
    return events


@app.get(f"{settings.api_prefix}/team/members", response_model=list[schemas.TeamMemberRead])
def list_team_members(request: Request, db: Session = Depends(get_db)):
    return [
        schemas.TeamMemberRead(id=user.id, full_name=user.full_name, email=user.email, role=member.role)
        for member, user in db.execute(
            select(models.TeamMembership, models.User)
            .join(models.User, models.User.id == models.TeamMembership.member_id)
            .where(models.TeamMembership.owner_id == request.state.owner_id, models.TeamMembership.active.is_(True))
            .order_by(models.User.full_name)
        )
    ]


@app.get(f"{settings.api_prefix}/team/invitations", response_model=list[schemas.TeamInviteRead])
def list_team_invitations(request: Request, db: Session = Depends(get_db)):
    return [
        schemas.TeamInviteRead(id=row.id, email=row.email, role=row.role, expires_at=row.expires_at)
        for row in db.scalars(
            select(models.TeamInvitation).where(
                models.TeamInvitation.owner_id == request.state.owner_id,
                models.TeamInvitation.closed_at.is_(None),
                models.TeamInvitation.expires_at > datetime.now(timezone.utc),
            ).order_by(models.TeamInvitation.expires_at.desc())
        )
    ]


@app.post(f"{settings.api_prefix}/team/invitations", response_model=schemas.TeamInviteCreated, status_code=201)
def create_team_invitation(payload: schemas.TeamInviteCreate, request: Request, db: Session = Depends(get_db)):
    owner_id = request.state.owner_id
    email = auth.normalize_email(str(payload.email))
    if email == request.state.user.email:
        raise HTTPException(status_code=422, detail="Kendi hesabınıza davet oluşturamazsınız")
    db.scalar(select(models.User.id).where(models.User.id == owner_id).with_for_update())
    existing_id = db.scalar(select(models.User.id).where(models.User.email == email))
    if existing_id and auth.active_team_membership(db, existing_id):
        raise HTTPException(status_code=409, detail="Bu hesap zaten bir atölye ekibinde")
    now = datetime.now(timezone.utc)
    db.execute(update(models.TeamInvitation).where(
        models.TeamInvitation.owner_id == owner_id, models.TeamInvitation.email == email,
        models.TeamInvitation.closed_at.is_(None),
    ).values(closed_at=now))
    token, digest = test_bank.create_token()
    invitation = models.TeamInvitation(
        owner_id=owner_id, email=email, role=payload.role, token_hash=digest, expires_at=now + timedelta(days=3),
    )
    db.add(invitation)
    db.flush()
    auth.add_audit_event(db, owner_id, "team.invited", entity_type="team_invitation", entity_id=invitation.id)
    db.commit()
    return schemas.TeamInviteCreated(
        id=invitation.id, email=email, role=invitation.role, expires_at=invitation.expires_at,
        url=f"{settings.frontend_public_url.rstrip('/')}/team/join#token={token}",
    )


@app.post(f"{settings.api_prefix}/team/accept", response_model=schemas.AuthResponse)
def accept_team_invitation(payload: schemas.TeamInviteAccept, request: Request, db: Session = Depends(get_db)):
    actor = request.state.user
    if actor.id == settings.play_review_account_id:
        raise HTTPException(status_code=403, detail="İnceleme hesabı yalnızca kendi atölyesinde kullanılabilir")
    digest = test_bank.token_hash(payload.token)
    target = db.scalar(select(models.TeamInvitation.owner_id).where(models.TeamInvitation.token_hash == digest))
    if target is None or target == actor.id:
        raise HTTPException(status_code=404, detail="Davet bağlantısı geçersiz")
    # Both accounts are locked in a stable order to serialize simultaneous invitations.
    db.scalars(select(models.User.id).where(models.User.id.in_((actor.id, target))).order_by(models.User.id).with_for_update()).all()
    invitation = db.scalar(select(models.TeamInvitation).where(
        models.TeamInvitation.token_hash == digest, models.TeamInvitation.owner_id == target,
    ).with_for_update())
    if invitation is None or invitation.closed_at or test_bank.is_expired(invitation.expires_at):
        raise HTTPException(status_code=404, detail="Davet bağlantısı geçersiz veya süresi doldu")
    if invitation.email != actor.email:
        raise HTTPException(status_code=403, detail="Bu davet için davet edilen e-posta hesabıyla giriş yapın")
    if auth.active_team_membership(db, actor.id) or auth.active_team_membership(db, target):
        raise HTTPException(status_code=409, detail="Bir hesap aynı anda yalnızca bir atölye ekibinde olabilir")
    has_staff = db.scalar(select(models.TeamMembership.member_id).where(
        models.TeamMembership.owner_id == actor.id, models.TeamMembership.active.is_(True),
    ).limit(1))
    if has_staff:
        raise HTTPException(status_code=409, detail="Ekibi olan işletme sahibi başka bir ekibe katılamaz")
    member = db.get(models.TeamMembership, actor.id)
    if member:
        member.owner_id, member.role, member.active = target, invitation.role, True
    else:
        db.add(models.TeamMembership(member_id=actor.id, owner_id=target, role=invitation.role, active=True))
    invitation.closed_at = datetime.now(timezone.utc)
    auth.add_audit_event(db, target, "team.joined", entity_type="user", entity_id=actor.id)
    db.commit()
    return auth.account_response(db, actor)


@app.delete(f"{settings.api_prefix}/team/invitations/{{invite_id}}", status_code=204)
def revoke_team_invitation(invite_id: uuid.UUID, request: Request, db: Session = Depends(get_db)):
    invitation = db.scalar(select(models.TeamInvitation).where(
        models.TeamInvitation.id == invite_id, models.TeamInvitation.owner_id == request.state.owner_id,
    ).with_for_update())
    if invitation is None:
        raise HTTPException(status_code=404, detail="Davet bulunamadı")
    if invitation.closed_at is None:
        invitation.closed_at = datetime.now(timezone.utc)
        auth.add_audit_event(db, request.state.owner_id, "team.invite_revoked", entity_type="team_invitation", entity_id=invite_id)
        db.commit()
    return Response(status_code=204)


def get_active_team_member(member_id: uuid.UUID, owner_id: uuid.UUID, db: Session) -> models.TeamMembership:
    member = db.scalar(select(models.TeamMembership).where(
        models.TeamMembership.member_id == member_id, models.TeamMembership.owner_id == owner_id,
        models.TeamMembership.active.is_(True),
    ).with_for_update())
    if not member:
        raise HTTPException(status_code=404, detail="Ekip üyesi bulunamadı")
    return member


@app.patch(f"{settings.api_prefix}/team/members/{{member_id}}", status_code=204)
def change_team_role(member_id: uuid.UUID, payload: schemas.TeamRoleChange, request: Request, db: Session = Depends(get_db)):
    owner_id = request.state.owner_id
    member = get_active_team_member(member_id, owner_id, db)
    if member.role != payload.role:
        member.role = payload.role
        auth.add_audit_event(db, owner_id, "team.role_changed", entity_type="user", entity_id=member_id,
                             event_data={"role": payload.role})
        db.commit()
    return Response(status_code=204)


@app.delete(f"{settings.api_prefix}/team/members/{{member_id}}", status_code=204)
def remove_team_member(member_id: uuid.UUID, request: Request, db: Session = Depends(get_db)):
    owner_id = request.state.owner_id
    member = get_active_team_member(member_id, owner_id, db)
    member.active = False
    auth.add_audit_event(db, owner_id, "team.removed", entity_type="user", entity_id=member_id)
    db.commit()
    return Response(status_code=204)


@app.post(
    f"{settings.api_prefix}/vehicles",
    response_model=schemas.VehicleRead,
    status_code=status.HTTP_201_CREATED,
)
def create_vehicle(
    payload: schemas.VehicleCreate,
    request: Request,
    db: Session = Depends(get_db),
) -> models.Vehicle:
    vehicle = models.Vehicle(owner_id=request.state.owner_id, **payload.model_dump())
    db.add(vehicle)
    try:
        db.flush()
        auth.add_audit_event(
            db,
            request.state.owner_id,
            "vehicle.created",
            entity_type="vehicle",
            entity_id=vehicle.id,
            event_data={"anonymous_code": vehicle.anonymous_code},
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Anonim araç kodu zaten kullanılıyor") from exc
    db.refresh(vehicle)
    return vehicle


@app.get(f"{settings.api_prefix}/vehicles", response_model=list[schemas.VehicleRead])
def list_vehicles(request: Request, db: Session = Depends(get_db)) -> list[schemas.VehicleRead]:
    query = (
        select(models.Vehicle, vehicle_has_history(models.Vehicle.id))
        .where(models.Vehicle.owner_id == request.state.owner_id)
        .order_by(models.Vehicle.created_at.desc())
    )
    return [
        schemas.VehicleRead.model_validate(vehicle).model_copy(update={"has_history": bool(has_history)})
        for vehicle, has_history in db.execute(query)
    ]


@app.get(f"{settings.api_prefix}/vehicles/{{vehicle_id}}", response_model=schemas.VehicleRead)
def get_vehicle(
    vehicle_id: uuid.UUID,
    request: Request,
    db: Session = Depends(get_db),
) -> schemas.VehicleRead:
    return vehicle_read(ensure_owned_vehicle(vehicle_id, request.state.owner_id, db), db)


def read_vehicle_history(
    vehicle_id: uuid.UUID, request: Request, db: Session, date_range: DateRange,
) -> schemas.VehicleHistoryRead:
    owner_id = request.state.owner_id
    vehicle = vehicle_read(ensure_owned_vehicle(vehicle_id, owner_id, db), db)
    return vehicle_history.read(
        db, vehicle, owner_id, include_administration=request.state.role != "mechanic", date_range=date_range,
    )


@app.get(f"{settings.api_prefix}/vehicles/{{vehicle_id}}/history", response_model=schemas.VehicleHistoryRead)
def get_vehicle_history(
    vehicle_id: uuid.UUID, request: Request, db: Session = Depends(get_db),
    date_range: DateRange = Depends(read_date_range),
) -> schemas.VehicleHistoryRead:
    return read_vehicle_history(vehicle_id, request, db, date_range)


@app.get(f"{settings.api_prefix}/vehicles/{{vehicle_id}}/intake-history", response_model=schemas.IntakeVehicleHistory)
def get_vehicle_intake_history(vehicle_id: uuid.UUID, request: Request, db: Session = Depends(get_db)):
    vehicle = ensure_owned_vehicle(vehicle_id, request.state.owner_id, db)
    return vehicle_history.intake_summaries(db, [vehicle], include_maintenance=request.state.role != "mechanic")[0]


@app.get(f"{settings.api_prefix}/vehicles/{{vehicle_id}}/history/pdf")
def download_vehicle_history_pdf(
    vehicle_id: uuid.UUID, request: Request, language: schemas.Language = "tr", db: Session = Depends(get_db),
    date_range: DateRange = Depends(read_date_range),
) -> Response:
    data = read_vehicle_history(vehicle_id, request, db, date_range)
    workshop = workshop_name(db, request.state.owner_id)
    db.rollback()
    code = re.sub(r"[^A-Za-z0-9_-]+", "-", data.vehicle.anonymous_code).strip("-_") or vehicle_id.hex[:8]
    return pdf_response(vehicle_history_pdf.render(data, workshop, language, date_range=date_range), f"vehicle-history-{code}")


@app.patch(f"{settings.api_prefix}/vehicles/{{vehicle_id}}", response_model=schemas.VehicleRead)
def update_vehicle(
    vehicle_id: uuid.UUID,
    payload: schemas.VehicleUpdate,
    request: Request,
    db: Session = Depends(get_db),
) -> schemas.VehicleRead:
    vehicle = ensure_owned_vehicle(vehicle_id, request.state.owner_id, db, lock_for_update=True)

    changes = {
        field: value for field, value in payload.model_dump(exclude_unset=True).items()
        if getattr(vehicle, field) != value
    }
    if not changes:
        return vehicle_read(vehicle, db)
    for field, value in changes.items():
        setattr(vehicle, field, value)
    auth.add_audit_event(
        db,
        request.state.owner_id,
        "vehicle.updated",
        entity_type="vehicle",
        entity_id=vehicle.id,
        event_data={"fields": sorted(changes)},
    )
    db.commit()
    db.refresh(vehicle)
    return vehicle_read(vehicle, db)


@app.patch(f"{settings.api_prefix}/vehicles/{{vehicle_id}}/archive", response_model=schemas.VehicleRead)
def set_vehicle_archived(
    vehicle_id: uuid.UUID, payload: schemas.VehicleArchiveUpdate, request: Request, db: Session = Depends(get_db),
) -> schemas.VehicleRead:
    owner_id = request.state.owner_id
    vehicle = ensure_owned_vehicle(vehicle_id, owner_id, db, lock_for_update=True)
    if payload.archived != bool(vehicle.archived_at):
        vehicle.archived_at = datetime.now(timezone.utc) if payload.archived else None
        auth.add_audit_event(
            db, owner_id, "vehicle.archived" if payload.archived else "vehicle.restored",
            entity_type="vehicle", entity_id=vehicle.id,
        )
        db.commit()
        db.refresh(vehicle)
    return vehicle_read(vehicle, db)


@app.delete(f"{settings.api_prefix}/vehicles/{{vehicle_id}}", status_code=204)
def delete_vehicle(vehicle_id: uuid.UUID, request: Request, db: Session = Depends(get_db)) -> Response:
    owner_id = request.state.owner_id
    vehicle = ensure_owned_vehicle(vehicle_id, owner_id, db, lock_for_update=True)
    if db.scalar(select(vehicle_has_history(vehicle.id))):
        raise HTTPException(status_code=409, detail="Bu araca bağlı servis kaydı var. Aracı arşive alabilirsiniz")
    auth.add_audit_event(
        db, owner_id, "vehicle.deleted", entity_type="vehicle", entity_id=vehicle.id,
        event_data={"anonymous_code": vehicle.anonymous_code},
    )
    db.delete(vehicle)
    db.commit()
    return Response(status_code=204)


def replay_work_order_creation(
    db: Session, owner_id: uuid.UUID, request_id: uuid.UUID, payload_hash: str,
) -> models.WorkOrder | None:
    receipt = db.get(models.WorkOrderCreationRequest, (owner_id, request_id))
    if receipt is None:
        return None
    if receipt.payload_hash != payload_hash:
        raise HTTPException(status_code=409, detail="Bu gönderim kimliği farklı bir iş emri için kullanıldı")
    return get_work_order_or_404(receipt.work_order_id, owner_id, db)


def work_order_request_hash(payload: schemas.WorkOrderCreate, appointment_id: uuid.UUID | None = None) -> str:
    content = payload.model_dump(mode="json", exclude={"client_request_id"})
    if payload.customer_phone is None:
        # Keep hashes from before the optional phone field compatible with pending requests.
        content.pop("customer_phone")
    if payload.customer_email is None:
        content.pop("customer_email")
    if payload.planned_delivery_minutes is None:
        content.pop("planned_delivery_minutes")
    if appointment_id is not None:
        content["appointment_id"] = str(appointment_id)
    return sha256(json.dumps(content, sort_keys=True).encode("utf-8")).hexdigest()


@app.post(f"{settings.api_prefix}/work-orders/delivery-suggestion", response_model=schemas.DeliverySuggestion)
def suggest_delivery_duration(
    payload: schemas.DeliverySuggestionRequest, request: Request, db: Session = Depends(get_db),
) -> schemas.DeliverySuggestion:
    owner_id = request.state.owner_id
    vehicle = ensure_owned_vehicle(payload.vehicle_id, owner_id, db)
    if vehicle.archived_at:
        raise HTTPException(status_code=409, detail="Arşivdeki araç için yeni teslim planı oluşturulamaz")
    return delivery_suggestions.recommend(db, owner_id, payload, datetime.now(timezone.utc))


@app.post(
    f"{settings.api_prefix}/work-orders",
    response_model=schemas.WorkOrderRead,
    status_code=status.HTTP_201_CREATED,
)
def create_work_order(
    payload: schemas.WorkOrderCreate,
    request: Request,
    db: Session = Depends(get_db),
) -> models.WorkOrder:
    owner_id = request.state.owner_id
    enforce_work_order_role(request, payload)
    payload_hash = work_order_request_hash(payload) if payload.client_request_id else ""
    if payload.client_request_id:
        if existing := replay_work_order_creation(db, owner_id, payload.client_request_id, payload_hash):
            return existing
    return save_work_order(payload, request, db, payload_hash)


def save_work_order(
    payload: schemas.WorkOrderCreate, request: Request, db: Session, payload_hash: str,
    *, appointment: models.Appointment | None = None,
) -> models.WorkOrder:
    owner_id = request.state.owner_id
    request_id = payload.client_request_id
    ensure_owned_vehicle(payload.vehicle_id, owner_id, db, require_active=True)
    if payload.technician_id is not None:
        get_technician_or_404(
            payload.technician_id, request.state.owner_id, db, require_active=True
        )

    if payload.planned_delivery_minutes is not None and payload.status in {"completed", "cancelled"}:
        raise HTTPException(status_code=422, detail="Tamamlanan veya iptal edilen iş emrine ilk teslim planı eklenemez")

    data = payload.model_dump(exclude={"dtc_codes", "client_request_id", "planned_delivery_minutes"})
    if appointment is not None:
        data["technician_id"] = appointment.technician_id
    work_order = models.WorkOrder(**data, search_text=services.build_search_text(payload))
    work_order.dtc_codes = [
        models.DtcCode(
            code=item.code,
            description=item.description or services.dtc_description(item.code),
        )
        for item in payload.dtc_codes
    ]
    services.refresh_work_order_embedding(work_order)
    db.add(work_order)
    db.flush()
    if payload.status == "completed":
        work_order.completed_at = work_order.created_at
    if payload.planned_delivery_minutes is not None:
        created_at = schemas.to_utc(work_order.created_at)
        scheduled = (created_at + timedelta(minutes=payload.planned_delivery_minutes)).astimezone(scheduling.WORKSHOP_TIMEZONE)
        if scheduled.second or scheduled.microsecond:
            scheduled += timedelta(minutes=1)
        work_order.expected_delivery_on = work_order.initial_delivery_on = scheduled.date()
        work_order.expected_delivery_time = work_order.initial_delivery_time = scheduled.time().replace(second=0, microsecond=0)
        work_order.has_had_delivery_plan = True
        work_order.delivery_plan_revision = 1
        work_order.customer_show_delivery_date = False
        work_order.customer_updated_at = created_at
    auth.add_audit_event(
        db,
        request.state.owner_id,
        "work_order.created",
        entity_type="work_order",
        entity_id=work_order.id,
        event_data={"vehicle_id": str(payload.vehicle_id), "status": payload.status},
    )
    if payload.voice_transcript:
        preview = services.extract_preview(payload.voice_transcript)
        extraction = models.AIExtraction(
            work_order_id=work_order.id,
            provider=preview.provider,
            raw_text=payload.voice_transcript,
            extracted_json=preview.model_dump(mode="json"),
        )
        db.add(extraction)
        if work_order.approved_by_mechanic:
            db.flush()
            work_order_review.record_approval(db, work_order, extraction, request.state.user.id)
    if request_id is not None:
        db.add(models.WorkOrderCreationRequest(
            owner_id=owner_id, request_id=request_id, payload_hash=payload_hash, work_order_id=work_order.id,
        ))
    if appointment is not None:
        appointment.work_order_id = work_order.id
        if appointment.status in {"scheduled", "confirmed"}:
            appointment.status = "checked_in"
        auth.add_audit_event(
            db, owner_id, "appointment.checked_in", entity_type="appointment", entity_id=appointment.id,
            event_data={"work_order_id": str(work_order.id), "status": appointment.status},
        )
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        if request_id is not None:
            if existing := replay_work_order_creation(db, owner_id, request_id, payload_hash):
                return existing
        raise

    return db.scalar(
        select(models.WorkOrder)
        .options(selectinload(models.WorkOrder.dtc_codes))
        .where(models.WorkOrder.id == work_order.id)
    )


@app.get(f"{settings.api_prefix}/work-orders", response_model=list[schemas.WorkOrderRead])
def list_work_orders(request: Request, db: Session = Depends(get_db)) -> list[models.WorkOrder]:
    query = (
        select(models.WorkOrder)
        .join(models.WorkOrder.vehicle)
        .options(selectinload(models.WorkOrder.dtc_codes))
        .where(models.Vehicle.owner_id == request.state.owner_id)
        .order_by(models.WorkOrder.created_at.desc())
    )
    return list(db.scalars(query).unique().all())


@app.get(f"{settings.api_prefix}/work-orders/reviews/export.csv")
def export_work_order_reviews(request: Request, db: Session = Depends(get_db)) -> Response:
    return Response(
        content=work_order_review.export_reviews(db, request.state.owner_id),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="usta-duzeltmeleri.csv"',
            "Cache-Control": "no-store",
        },
    )


def workshop_action(
    order: models.WorkOrder, record: models.Estimate | None, invoice: models.Invoice | None,
    balance: Decimal | None, ordered_parts: int, received_parts: int, parts_ready: bool, pending_extra: bool,
) -> schemas.WorkshopAction:
    if order.delivered_at:
        return "delivered"
    if record:
        status = estimate_display_status(record)
        if status == "draft":
            return "send_estimate"
        if status in {"expired", "rejected"}:
            return "renew_estimate"
        if status == "sent":
            return "await_approval"
        if status == "approved":
            deposit = deposit_state(record)
            if deposit == "expired":
                return "renew_deposit"
            if deposit == "awaiting_payment":
                return "await_deposit"
        if has_pending_extra(record):
            return "await_extra_approval"
    if pending_extra:
        return "await_extra_approval"
    if ordered_parts:
        return "waiting_parts"
    if order.status == "waiting_parts":
        return "parts_received" if received_parts else "waiting_parts"
    if parts_ready and order.status in {"inspection", "repairing"}:
        return "parts_received"
    if order.status == "completed":
        if invoice is None or invoice.status == "cancelled":
            return "create_invoice"
        if balance is not None and balance > 0:
            return "await_balance"
        return "ready_for_pickup"
    return "in_workshop"


def pending_part_orders(
    db: Session, owner_id: uuid.UUID, *, work_order_id: uuid.UUID | None = None,
) -> dict[uuid.UUID, list[schemas.PendingPartOrder]]:
    part_order, part, job, vehicle = models.PartOrder, models.InventoryPart, models.WorkOrder, models.Vehicle
    query = (
        select(part_order.work_order_id, part_order.id, part.name, part.sku, part_order.previous_expected_on,
               part_order.expected_on, part_order.quantity, part_order.unit)
        .select_from(part_order).join(part, part.id == part_order.part_id)
        .join(job, job.id == part_order.work_order_id).join(vehicle, vehicle.id == job.vehicle_id)
        .where(
            vehicle.owner_id == owner_id, part.owner_id == owner_id, part_order.status == "ordered",
            job.delivered_at.is_(None), job.status != "cancelled",
        )
        .order_by(part_order.expected_on.desc(), part.sku, part_order.id)
    )
    if work_order_id is not None:
        query = query.where(part_order.work_order_id == work_order_id)
    result: dict[uuid.UUID, list[schemas.PendingPartOrder]] = {}
    for order_id, part_order_id, name, sku, previous, expected, quantity, unit in db.execute(query):
        result.setdefault(order_id, []).append(schemas.PendingPartOrder(
            id=part_order_id, part_name=name, sku=sku, previous_expected_on=previous, expected_on=expected,
            quantity=quantity, unit=unit,
        ))
    return result


def parts_affecting_delivery(
    pending: list[schemas.PendingPartOrder], expected_delivery_on: date | None,
) -> list[schemas.AffectedPartOrder]:
    return [
        part for part in pending if part.previous_expected_on is not None
        or (expected_delivery_on is not None and part.expected_on > expected_delivery_on)
    ]


def latest_part_arrival(db: Session, work_order_id: uuid.UUID) -> date | None:
    part_order = models.PartOrder
    return db.scalar(select(func.max(part_order.expected_on)).where(
        part_order.work_order_id == work_order_id, part_order.status == "ordered",
    ))


@app.get(
    f"{settings.api_prefix}/work-orders/{{work_order_id}}/part-delivery-impact",
    response_model=schemas.PartDeliveryImpact,
)
def get_part_delivery_impact(
    work_order_id: uuid.UUID, request: Request, db: Session = Depends(get_db),
) -> schemas.PartDeliveryImpact:
    owner_id = request.state.owner_id
    job = get_work_order_or_404(work_order_id, owner_id, db)
    pending = pending_part_orders(db, owner_id, work_order_id=job.id).get(job.id, [])
    return schemas.PartDeliveryImpact(
        affected_parts=parts_affecting_delivery(pending, job.expected_delivery_on),
        latest_arrival=pending[0].expected_on if pending else None,
    )


def part_notification_status(
    notice: models.PartReadyNotification, job: models.WorkOrder, recipient_available: bool,
) -> schemas.PartNotificationStatus:
    if notice.read_at:
        state = "read"
    elif not notice.is_current:
        state = "superseded"
    elif job.delivered_at or job.status in {"completed", "cancelled"}:
        state = "closed"
    else:
        state = "unread" if recipient_available else "unassigned"
    return schemas.PartNotificationStatus(
        receipt_id=notice.receipt_id, created_at=notice.created_at, state=state,
        read_at=notice.read_at, read_by_name=notice.read_by_name,
    )


def part_notification_recipient(owner_id: uuid.UUID):
    technician, member = models.Technician, models.TeamMembership
    return technician.active.is_(True) & or_(
        technician.notification_user_id == owner_id,
        select(member.member_id).where(
            member.member_id == technician.notification_user_id, member.owner_id == owner_id,
            member.active.is_(True), member.role == "mechanic",
        ).exists().correlate(technician),
    )


@app.get(f"{settings.api_prefix}/workshop-queue", response_model=schemas.WorkshopQueueRead)
def list_workshop_queue(request: Request, db: Session = Depends(get_db)) -> schemas.WorkshopQueueRead:
    order, vehicle, technician = models.WorkOrder, models.Vehicle, models.Technician
    record, invoice = models.Estimate, models.Invoice
    owner_id = request.state.owner_id
    local_now = datetime.now(scheduling.WORKSHOP_TIMEZONE)
    today = local_now.date()
    part_order, part_notice = models.PartOrder, models.PartReadyNotification
    part_summary = select(
        part_order.work_order_id,
        func.count().label("received"),
    ).where(part_order.status == "received").group_by(part_order.work_order_id).subquery()
    pending_by_job = pending_part_orders(db, owner_id)
    current_estimate = (
        work_order_estimate_query(order.id)
        .with_only_columns(record.id)
        .where(record.owner_id == owner_id)
        .correlate(order)
        .scalar_subquery()
    )
    event = models.AuditEvent
    notifications = select(
        event.entity_id.label("order_id"),
        func.max(event.created_at).label("last_at"),
        func.max(func.coalesce(event.event_data["delivery_plan_revision"].as_integer(), 0)).label("revision"),
    ).where(
        event.user_id == owner_id, event.entity_type == "work_order", event.event_type == CUSTOMER_NOTIFICATION_EVENT,
    ).group_by(event.entity_id).subquery()
    reminder_receipt = event.event_data["receipt_id"].as_string()
    ranked_reminders = select(
        event.id, event.entity_id.label("work_order_id"), event.created_at,
        event.event_data["actor_name"].as_string().label("actor_name"),
        func.row_number().over(
            partition_by=event.entity_id, order_by=(event.created_at.desc(), event.id.desc()),
        ).label("position"),
    ).join(part_notice, (part_notice.work_order_id == event.entity_id) & (
        reminder_receipt == func.replace(part_notice.receipt_id.cast(String), "-", "")
    )).where(
        event.user_id == owner_id, event.entity_type == "work_order",
        event.event_type == PART_NOTIFICATION_REMINDER_EVENT, part_notice.is_current.is_(True),
    ).subquery()
    query = (
        select(
            order, vehicle.anonymous_code, vehicle.brand, vehicle.model, technician.id, technician.full_name, record, invoice,
            part_summary.c.received, part_notice, part_notification_recipient(owner_id),
            finance.invoice_pending_extra(invoice.id),
            notifications.c.last_at, notifications.c.revision,
            ranked_reminders.c.id, ranked_reminders.c.actor_name, ranked_reminders.c.created_at,
        )
        .join(vehicle, vehicle.id == order.vehicle_id)
        .outerjoin(technician, (technician.id == order.technician_id) & (technician.owner_id == owner_id))
        .outerjoin(record, (record.id == current_estimate) & order.delivered_at.is_(None))
        .outerjoin(invoice, (invoice.work_order_id == order.id) & (invoice.owner_id == owner_id) & order.delivered_at.is_(None))
        .outerjoin(part_summary, part_summary.c.work_order_id == order.id)
        .outerjoin(part_notice, (part_notice.work_order_id == order.id) & part_notice.is_current.is_(True))
        .outerjoin(notifications, (notifications.c.order_id == order.id) & order.delivered_at.is_(None))
        .outerjoin(ranked_reminders, (ranked_reminders.c.work_order_id == order.id) & (ranked_reminders.c.position == 1))
        .options(
            load_only(order.id, order.status, order.expected_delivery_on, order.expected_delivery_time, order.delivery_delay_reason,
                      order.initial_delivery_on, order.initial_delivery_time, order.completed_at, order.repair_delay_reason,
                      order.repair_timer_revision, order.repair_timer_since, order.repair_timer_wait_reason,
                      order.active_repair_ms, order.repair_wait_ms, order.delivery_plan_revision, order.delivered_at, order.delivered_by_name),
            selectinload(invoice.payments),
        )
        .where(vehicle.owner_id == owner_id, order.status != "cancelled")
        .order_by(
            order.delivered_at.desc().nulls_first(),
            order.expected_delivery_on.asc().nulls_last(), order.expected_delivery_time.asc().nulls_last(),
            order.created_at, order.id,
        )
    )
    jobs = []
    delivered = []
    for (job, code, brand, model, technician_id, technician_name, active_estimate, current_invoice,
         received, notice, recipient_available, pending_extra, notified_at, notified_revision,
         reminder_id, reminder_actor, reminded_at) in db.execute(query):
        pending = pending_by_job.get(job.id, []) if not job.delivered_at else []
        affected = parts_affecting_delivery(pending, job.expected_delivery_on)
        balance = (
            finance.balance_due(current_invoice)
            if current_invoice is not None and current_invoice.status != "cancelled" else None
        )
        rows = delivered if job.delivered_at else jobs
        delivery_state = "unscheduled" if job.delivered_at else scheduling.delivery_state(
            job.expected_delivery_on, job.expected_delivery_time, local_now,
        )
        notification_state = None
        if not job.delivered_at and (job.delivery_delay_reason or delivery_state == "overdue" or notified_at is not None):
            if notified_at is None:
                notification_state = "pending"
            else:
                notification_state = "notified" if (notified_revision or 0) == job.delivery_plan_revision else "renotify"
        rows.append(schemas.WorkshopQueueItem(
            work_order_id=job.id,
            vehicle_code=code,
            vehicle_description=f"{brand} {model}",
            technician_id=technician_id,
            technician_name=technician_name,
            status=job.status,
            action=workshop_action(
                job, active_estimate, current_invoice, balance, len(pending), received or 0,
                notice is not None and notice.read_at is None, pending_extra,
            ),
            expected_delivery_on=job.expected_delivery_on,
            expected_delivery_time=job.expected_delivery_time,
            initial_delivery_on=job.initial_delivery_on,
            initial_delivery_time=job.initial_delivery_time,
            completed_at=job.completed_at,
            repair_vs_initial_seconds=scheduling.delivery_plan_variance(job.completed_at, job.initial_delivery_on, job.initial_delivery_time),
            repair_vs_current_seconds=scheduling.delivery_plan_variance(job.completed_at, job.expected_delivery_on, job.expected_delivery_time),
            handover_vs_current_seconds=scheduling.delivery_plan_variance(job.delivered_at, job.expected_delivery_on, job.expected_delivery_time),
            delivery_delay_reason=job.delivery_delay_reason,
            repair_delay_reason=job.repair_delay_reason,
            repair_timer=repair_timer.read(job, local_now) if job.repair_timer_revision else None,
            delivery_state=delivery_state,
            customer_notification_state=notification_state,
            customer_notified_at=notified_at if notification_state else None,
            invoice_id=current_invoice.id if current_invoice else None,
            has_estimate=active_estimate is not None,
            balance_due=balance,
            ordered_parts_count=len(pending),
            parts_expected_on=pending[-1].expected_on if pending else None,
            pending_parts=pending,
            affected_parts=affected,
            parts_delivery_conflict=bool(pending and job.expected_delivery_on and pending[0].expected_on > job.expected_delivery_on),
            part_notification=part_notification_status(notice, job, bool(recipient_available)) if notice and not pending else None,
            last_part_reminder=schemas.WorkshopPartReminder(
                id=reminder_id, actor_name=reminder_actor, reminded_at=reminded_at,
                can_remind_at=reminded_at + PART_NOTIFICATION_REMINDER_INTERVAL,
            ) if reminded_at and not pending else None,
            delivered_at=job.delivered_at,
            delivered_by_name=job.delivered_by_name,
        ))
    return schemas.WorkshopQueueRead(workshop_date=today, orders=jobs, delivered_orders=delivered)


@app.get(
    f"{settings.api_prefix}/vehicles/{{vehicle_id}}/obd/{{code}}/history",
    response_model=list[schemas.WorkOrderRead],
)
def vehicle_obd_history(
    vehicle_id: uuid.UUID, code: str, request: Request, db: Session = Depends(get_db)
) -> list[models.WorkOrder]:
    ensure_owned_vehicle(vehicle_id, request.state.owner_id, db)
    try:
        normalized_code = schemas.DtcCodeCreate(code=code.strip()).code
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Geçerli bir OBD-II kodu girin") from exc
    return list(db.scalars(
        select(models.WorkOrder)
        .options(selectinload(models.WorkOrder.dtc_codes))
        .where(
            models.WorkOrder.vehicle_id == vehicle_id,
            models.WorkOrder.dtc_codes.any(models.DtcCode.code == normalized_code),
        )
        .order_by(models.WorkOrder.created_at.desc(), models.WorkOrder.id.desc())
    ).all())


@app.get(f"{settings.api_prefix}/work-orders/{{work_order_id}}", response_model=schemas.WorkOrderRead)
def get_work_order(
    work_order_id: uuid.UUID,
    request: Request,
    db: Session = Depends(get_db),
) -> models.WorkOrder:
    return get_work_order_or_404(work_order_id, request.state.owner_id, db)


@app.get(f"{settings.api_prefix}/work-orders/{{work_order_id}}/repair-timer", response_model=schemas.RepairTimerRead)
def get_repair_timer(work_order_id: uuid.UUID, request: Request, db: Session = Depends(get_db)) -> schemas.RepairTimerRead:
    order = get_work_order_or_404(work_order_id, request.state.owner_id, db)
    return repair_timer.read(order, datetime.now(timezone.utc))


def profit_invoice(db: Session, work_order_id: uuid.UUID, owner_id: uuid.UUID) -> models.Invoice | None:
    return db.execute(select(models.Invoice).options(joinedload(models.Invoice.line_items)).where(
        models.Invoice.work_order_id == work_order_id, models.Invoice.owner_id == owner_id,
    )).unique().scalar_one_or_none()


@app.get(f"{settings.api_prefix}/work-orders/{{work_order_id}}/profit", response_model=schemas.WorkOrderProfitRead)
def get_work_order_profit(
    work_order_id: uuid.UUID, request: Request, db: Session = Depends(get_db),
) -> schemas.WorkOrderProfitRead:
    owner_id = request.state.owner_id
    order = get_work_order_or_404(work_order_id, owner_id, db)
    return work_order_profit.read(order, profit_invoice(db, order.id, owner_id), datetime.now(timezone.utc))


@app.patch(f"{settings.api_prefix}/work-orders/{{work_order_id}}/costs", response_model=schemas.WorkOrderProfitRead)
def update_work_order_costs(
    work_order_id: uuid.UUID, payload: schemas.WorkOrderCostsUpdate, request: Request, db: Session = Depends(get_db),
) -> schemas.WorkOrderProfitRead:
    owner_id = request.state.owner_id
    order = get_work_order_or_404(work_order_id, owner_id, db, lock_for_update=True)
    invoice = profit_invoice(db, order.id, owner_id)
    rate_changed = "hourly_labor_cost" in payload.model_fields_set and payload.hourly_labor_cost != order.hourly_labor_cost
    if rate_changed and payload.previous_hourly_labor_cost != order.hourly_labor_cost:
        raise HTTPException(status_code=409, detail="Saatlik maliyet değişti. Güncel kaydı açıp tekrar deneyin")
    if payload.part_costs and (invoice is None or invoice.status == "cancelled"):
        raise HTTPException(status_code=409, detail="Parça maliyeti için geçerli fatura gerekiyor")
    lines = {line.id: line for line in invoice.line_items if line.item_type == "part"} if invoice else {}
    changed_lines = []
    for item in payload.part_costs:
        line = lines.get(item.line_id)
        if line is None:
            raise HTTPException(status_code=422, detail="Parça kalemi iş emrinin faturasına ait olmalı")
        if line.part_unit_cost == item.unit_cost:
            continue
        if line.part_unit_cost != item.previous_unit_cost:
            raise HTTPException(status_code=409, detail="Parçanın maliyeti değişti. Güncel kaydı açıp tekrar deneyin")
        line.part_unit_cost = item.unit_cost
        changed_lines.append(str(line.id))
    if rate_changed:
        order.hourly_labor_cost = payload.hourly_labor_cost
    if rate_changed or changed_lines:
        auth.add_audit_event(
            db, owner_id, "work_order.costs_updated", entity_type="work_order", entity_id=order.id,
            event_data={"hourly_rate_changed": rate_changed, "part_line_ids": changed_lines},
        )
        db.commit()
    return work_order_profit.read(order, invoice, datetime.now(timezone.utc))


@app.post(f"{settings.api_prefix}/work-orders/{{work_order_id}}/repair-timer", response_model=schemas.RepairTimerRead)
def change_repair_timer(
    work_order_id: uuid.UUID, payload: schemas.RepairTimerChange, request: Request, db: Session = Depends(get_db),
) -> schemas.RepairTimerRead:
    order = get_work_order_or_404(work_order_id, request.state.owner_id, db, lock_for_update=True)
    now = datetime.now(timezone.utc)
    timer = repair_timer.read(order, now)
    allowed = {
        "idle": {"start"},
        "active": {"pause", "finish"},
        "waiting": {"resume", "finish"},
    }
    if payload.revision != timer.revision:
        raise HTTPException(status_code=409, detail="Süre takibi değişti. Güncel durumu kontrol edip tekrar deneyin")
    if not timer.can_change or payload.action not in allowed[timer.state]:
        raise HTTPException(status_code=409, detail="Onarımın mevcut durumunda bu işlem yapılamaz")
    if payload.action != "pause":
        require_repair_clearance(work_order_estimate(order.id, db))
    previous_status = customer_portal.order_status(order)
    if payload.action == "finish":
        require_no_open_part_orders(db, order.id)
        order.status = "completed"
        order.completed_at = now
    elif payload.action == "pause" and payload.reason == "parts":
        order.status = "waiting_parts"
    elif payload.action in {"start", "resume"}:
        order.status = "repairing"
    repair_timer.move(db, order, now, payload.action, payload.reason)
    customer_portal.notify_service_status_change(db, order, previous_status)
    if order.status == "completed":
        customer_portal.sync_pickup_notification(db, order)
    db.commit()
    return repair_timer.read(order, now)


def part_order_read(order: models.PartOrder, part: models.InventoryPart) -> schemas.PartOrderRead:
    return schemas.PartOrderRead(
        id=order.id, work_order_id=order.work_order_id, part_id=part.id,
        sku=part.sku, part_name=part.name, unit=order.unit, supplier=order.supplier,
        expected_on=order.expected_on, quantity=order.quantity, status=order.status,
        created_at=order.created_at, received_at=order.received_at,
        previous_expected_on=order.previous_expected_on, schedule_version=order.schedule_version,
    )


@app.get(f"{settings.api_prefix}/work-orders/{{work_order_id}}/part-orders", response_model=list[schemas.PartOrderRead])
def list_part_orders(work_order_id: uuid.UUID, request: Request, db: Session = Depends(get_db)):
    get_work_order_or_404(work_order_id, request.state.owner_id, db)
    order, part = models.PartOrder, models.InventoryPart
    return [
        part_order_read(item, inventory_part)
        for item, inventory_part in db.execute(
            select(order, part).join(part, part.id == order.part_id)
            .where(order.work_order_id == work_order_id)
            .order_by(order.created_at.desc(), order.id)
        )
    ]


@app.post(f"{settings.api_prefix}/work-orders/{{work_order_id}}/part-orders", response_model=schemas.PartOrderRead, status_code=201)
def create_part_order(
    work_order_id: uuid.UUID, payload: schemas.PartOrderCreate, request: Request, db: Session = Depends(get_db),
):
    owner_id = request.state.owner_id
    job = get_work_order_or_404(work_order_id, owner_id, db, lock_for_update=True)
    if job.status in {"completed", "cancelled"} or job.delivered_at:
        raise HTTPException(status_code=409, detail="Bu iş emri için parça siparişi açılamaz")
    if payload.expected_on < scheduling.workshop_today():
        raise HTTPException(status_code=422, detail="Beklenen parça tarihi geçmişte olamaz")
    part = get_inventory_part_or_404(payload.part_id, owner_id, db, lock_for_update=True)
    if not part.active:
        raise HTTPException(status_code=409, detail="Yalnızca aktif parçalar sipariş edilebilir")
    order = models.PartOrder(**payload.model_dump(), work_order_id=job.id, unit=part.unit)
    db.add(order)
    notice = models.PartReadyNotification
    db.execute(update(notice).where(notice.work_order_id == job.id, notice.is_current.is_(True)).values(is_current=False))
    db.flush()
    auth.add_audit_event(db, owner_id, "part_order.created", entity_type="part_order", entity_id=order.id)
    db.commit()
    return part_order_read(order, part)


@app.patch(f"{settings.api_prefix}/work-orders/{{work_order_id}}/part-orders/{{part_order_id}}", response_model=schemas.PartOrderRead)
def update_part_order(
    work_order_id: uuid.UUID, part_order_id: uuid.UUID, payload: schemas.PartOrderUpdate,
    request: Request, db: Session = Depends(get_db),
):
    owner_id = request.state.owner_id
    job = get_work_order_or_404(work_order_id, owner_id, db, lock_for_update=True)
    order = db.scalar(select(models.PartOrder).where(
        models.PartOrder.id == part_order_id, models.PartOrder.work_order_id == job.id,
    ))
    if order is None:
        raise HTTPException(status_code=404, detail="Parça siparişi bulunamadı")
    part = get_inventory_part_or_404(order.part_id, owner_id, db, lock_for_update=True)
    if order.status == payload.status:
        return part_order_read(order, part)
    if order.status != "ordered":
        raise HTTPException(status_code=409, detail="Sonuçlanmış sipariş değiştirilemez")
    if payload.status == "received":
        if not part.active or part.unit != order.unit:
            raise HTTPException(status_code=409, detail="Stok kartı artık siparişle uyumlu değil")
        delta, balance = inventory.apply_movement(part.stock_quantity, "stock_in", order.quantity)
        if balance >= Decimal("10000000000"):
            raise HTTPException(status_code=422, detail="Stok miktarı izin verilen sınırı aşıyor")
        part.stock_quantity = balance
        order.received_at = datetime.now(timezone.utc)
        db.add(models.StockMovement(
            part_id=part.id, created_by_id=request.state.user.id, movement_type="stock_in",
            quantity_delta=delta, balance_after=balance, reference_type="part_order", reference_id=order.id,
        ))
    order.status = payload.status
    if order.status == "received" and not job.delivered_at and job.status not in {"completed", "cancelled"} and not db.scalar(select(
        select(models.PartOrder.id).where(
            models.PartOrder.work_order_id == job.id, models.PartOrder.status == "ordered", models.PartOrder.id != order.id,
        ).exists()
    )):
        if job.status == "waiting_parts":
            previous_status = customer_portal.order_status(job)
            record = work_order_estimate(job.id, db)
            cleared = record is None or (
                record.status in {"approved", "converted"} and deposit_state(record) in {"not_required", "paid"}
            )
            job.status = "repairing" if cleared else "inspection"
            customer_portal.notify_service_status_change(db, job, previous_status)
        notice = models.PartReadyNotification
        db.add(notice(work_order_id=job.id, receipt_id=order.id, created_at=order.received_at))
    auth.add_audit_event(db, owner_id, f"part_order.{payload.status}", entity_type="part_order", entity_id=order.id)
    db.commit()
    return part_order_read(order, part)


def assigned_orders_for_part_notices(request: Request):
    job, vehicle, technician = models.WorkOrder, models.Vehicle, models.Technician
    return (
        select(job.id).join(vehicle, vehicle.id == job.vehicle_id)
        .join(technician, technician.id == job.technician_id)
        .where(
            vehicle.owner_id == request.state.owner_id, technician.owner_id == request.state.owner_id,
            technician.active.is_(True), technician.notification_user_id == request.state.user.id,
            job.status.not_in(("completed", "cancelled")), job.delivered_at.is_(None),
        )
    )


def part_notification_reminder_events(owner_id: uuid.UUID, work_order_id: uuid.UUID):
    event = models.AuditEvent
    return select(event).where(
        event.user_id == owner_id, event.entity_type == "work_order", event.entity_id == work_order_id,
        event.event_type == PART_NOTIFICATION_REMINDER_EVENT,
    )


def part_notification_reminder_read(event: models.AuditEvent) -> schemas.PartNotificationReminderRead:
    return schemas.PartNotificationReminderRead(
        id=event.id, actor_name=event.event_data["actor_name"], reminded_at=event.created_at,
    )


def workshop_part_reminder(event: models.AuditEvent) -> schemas.WorkshopPartReminder:
    return schemas.WorkshopPartReminder(
        id=event.id, actor_name=event.event_data["actor_name"], reminded_at=event.created_at,
        can_remind_at=event.created_at + PART_NOTIFICATION_REMINDER_INTERVAL,
    )


@app.get(f"{settings.api_prefix}/part-ready-notifications", response_model=list[schemas.PartReadyNotificationRead])
def list_part_ready_notifications(request: Request, response: Response, db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "private, no-store"
    if request.state.role not in {"owner", "mechanic"}:
        return []
    notice, job, vehicle = models.PartReadyNotification, models.WorkOrder, models.Vehicle
    event = models.AuditEvent
    receipt_key = event.event_data["receipt_id"].as_string()
    reminders = (
        select(receipt_key.label("receipt_id"), event.entity_id.label("work_order_id"),
               func.max(event.created_at).label("reminded_at"))
        .where(
            event.user_id == request.state.owner_id, event.entity_type == "work_order",
            event.event_type == PART_NOTIFICATION_REMINDER_EVENT,
            event.event_data["recipient_id"].as_string() == str(request.state.user.id),
        )
        .group_by(receipt_key, event.entity_id).subquery()
    )
    rows = db.execute(
        select(notice, vehicle.anonymous_code, vehicle.brand, vehicle.model, reminders.c.reminded_at)
        .join(job, job.id == notice.work_order_id).join(vehicle, vehicle.id == job.vehicle_id)
        .outerjoin(reminders, (reminders.c.work_order_id == job.id) & (
            reminders.c.receipt_id == func.replace(notice.receipt_id.cast(String), "-", "")
        ))
        .where(notice.is_current.is_(True), notice.read_at.is_(None),
               notice.work_order_id.in_(assigned_orders_for_part_notices(request)))
        .order_by(func.coalesce(reminders.c.reminded_at, notice.created_at).desc(), notice.work_order_id)
    )
    return [
        schemas.PartReadyNotificationRead(
            receipt_id=item.receipt_id, work_order_id=item.work_order_id, vehicle_code=code,
            vehicle_description=f"{brand} {model}", created_at=item.created_at, reminded_at=reminded_at,
        )
        for item, code, brand, model, reminded_at in rows
    ]


@app.patch(f"{settings.api_prefix}/part-ready-notifications/{{receipt_id}}/read", status_code=204)
def read_part_ready_notification(receipt_id: uuid.UUID, request: Request, db: Session = Depends(get_db)):
    notice = models.PartReadyNotification
    if request.state.role not in {"owner", "mechanic"}:
        raise HTTPException(status_code=404, detail="Bildirim bulunamadı")
    matched = db.execute(
        update(notice).where(
            notice.receipt_id == receipt_id, notice.is_current.is_(True), notice.read_at.is_(None),
            notice.work_order_id.in_(assigned_orders_for_part_notices(request)),
        ).values(
            read_at=datetime.now(timezone.utc), read_by_id=request.state.user.id,
            read_by_name=request.state.user.full_name,
        ).returning(notice.work_order_id)
    ).scalar_one_or_none()
    if matched is None and db.scalar(select(notice.receipt_id).where(
        notice.receipt_id == receipt_id, notice.is_current.is_(True), notice.read_at.is_not(None),
        notice.work_order_id.in_(assigned_orders_for_part_notices(request)),
    )) is None:
        raise HTTPException(status_code=404, detail="Bildirim bulunamadı")
    db.commit()
    return Response(status_code=204)


@app.get(
    f"{settings.api_prefix}/work-orders/{{work_order_id}}/part-notifications",
    response_model=list[schemas.PartNotificationStatus],
)
def list_work_order_part_notifications(
    work_order_id: uuid.UUID, request: Request, response: Response, db: Session = Depends(get_db),
):
    owner_id = request.state.owner_id
    job = get_work_order_or_404(work_order_id, owner_id, db)
    response.headers["Cache-Control"] = "private, no-store"
    notice = models.PartReadyNotification
    rows = list(db.scalars(select(notice).where(notice.work_order_id == job.id)
                           .order_by(notice.created_at.desc(), notice.receipt_id)))
    if not rows:
        return []
    technician = models.Technician
    recipient_available = db.scalar(select(part_notification_recipient(owner_id)).where(
        technician.id == job.technician_id, technician.owner_id == owner_id,
    ))
    event = models.AuditEvent
    reminders: dict[str, list[schemas.PartNotificationReminderRead]] = {}
    for reminder in db.scalars(part_notification_reminder_events(owner_id, job.id).order_by(event.created_at.desc(), event.id)):
        reminders.setdefault(reminder.event_data["receipt_id"], []).append(part_notification_reminder_read(reminder))
    result = [part_notification_status(row, job, bool(recipient_available)) for row in rows]
    for item in result:
        item.reminders = reminders.get(item.receipt_id.hex, [])
    return result


def record_part_ready_reminder(
    db: Session, job: models.WorkOrder, receipt_id: uuid.UUID, payload: schemas.PartNotificationReminderCreate,
    owner_id: uuid.UUID, actor: models.User, batch_result: schemas.PartReminderBatchResult | None = None,
) -> models.AuditEvent:
    event = models.AuditEvent
    reminders = part_notification_reminder_events(owner_id, job.id).where(
        event.event_data["receipt_id"].as_string() == receipt_id.hex,
    )
    match = reminders.where(
        event.event_data["request_id"].as_string() == str(payload.request_id), event.actor_id == actor.id,
    )
    if existing := db.scalar(match):
        return existing
    technician = models.Technician
    assigned = db.execute(select(
        technician.id, technician.full_name, technician.notification_user_id, part_notification_recipient(owner_id),
    ).where(technician.id == job.technician_id, technician.owner_id == owner_id).with_for_update(
        read=True, of=technician,
    )).one_or_none()
    if assigned and batch_result is not None:
        batch_result.technician_id = assigned.id
        batch_result.technician_name = assigned.full_name
    notice = models.PartReadyNotification
    current_notice = db.execute(select(notice.is_current, notice.read_at).where(
        notice.work_order_id == job.id, notice.receipt_id == receipt_id,
    ).with_for_update()).one_or_none()
    if job.delivered_at or job.status in {"completed", "cancelled"}:
        raise HTTPException(status_code=409, detail={"code": "part_reminder_closed", "message": "İş emri kapandı"})
    if current_notice is None or not current_notice.is_current:
        raise HTTPException(status_code=409, detail={"code": "part_reminder_changed", "message": "Parça bildirimi artık güncel değil"})
    if current_notice.read_at is not None:
        raise HTTPException(status_code=409, detail={"code": "part_reminder_read", "message": "Parça bildirimi zaten okundu"})
    recipient_id = assigned.notification_user_id if assigned and assigned[3] else None
    if recipient_id is None:
        raise HTTPException(status_code=409, detail={"code": "part_reminder_no_recipient", "message": "Sorumlu ustanın aktif bir bildirim hesabı yok"})
    now = datetime.now(timezone.utc)
    latest = db.scalar(reminders.order_by(event.created_at.desc(), event.id.desc()).limit(1))
    if latest is not None:
        last_reminder = workshop_part_reminder(latest)
        if last_reminder.can_remind_at > now:
            retry_after = ceil((last_reminder.can_remind_at - now).total_seconds())
            raise HTTPException(
                status_code=429,
                detail={"code": "part_reminder_cooldown", "message": "Yeni hatırlatma için bekleyin",
                        "last_reminder": last_reminder.model_dump(mode="json")},
                headers={"Retry-After": str(retry_after)},
            )
    if payload.overdue_only and (latest is None or schemas.to_utc(latest.created_at) + PART_NOTIFICATION_OVERDUE_AGE > now):
        raise HTTPException(status_code=409, detail={
            "code": "part_reminder_not_overdue", "message": "Son hatırlatmanın üzerinden henüz bir saat geçmedi",
        })
    auth.add_audit_event(
        db, owner_id, PART_NOTIFICATION_REMINDER_EVENT, entity_type="work_order", entity_id=job.id,
        event_data={
            "receipt_id": receipt_id.hex, "recipient_id": str(recipient_id),
            "request_id": str(payload.request_id), "actor_name": actor.full_name,
            "technician_id": str(assigned.id), "technician_name": assigned.full_name,
        },
        created_at=now,
    )
    db.flush()
    return db.scalars(match).one()


@app.post(
    f"{settings.api_prefix}/work-orders/{{work_order_id}}/part-notifications/{{receipt_id}}/reminders",
    response_model=schemas.WorkshopPartReminder, status_code=201,
)
def remind_part_ready_notification(
    work_order_id: uuid.UUID, receipt_id: uuid.UUID, payload: schemas.PartNotificationReminderCreate,
    request: Request, response: Response, db: Session = Depends(get_db),
):
    owner_id = request.state.owner_id
    job = get_work_order_or_404(work_order_id, owner_id, db, lock_for_update=True)
    response.headers["Cache-Control"] = "private, no-store"
    reminder = workshop_part_reminder(record_part_ready_reminder(db, job, receipt_id, payload, owner_id, request.state.user))
    db.commit()
    return reminder


def part_reminder_batch_events(owner_id: uuid.UUID):
    event = models.AuditEvent
    return select(event).where(event.user_id == owner_id, event.event_type == PART_REMINDER_BATCH_EVENT)


def part_reminder_batch_has_retry(owner_id: uuid.UUID):
    retry = aliased(models.AuditEvent)
    return select(retry.id).where(
        retry.user_id == owner_id, retry.event_type == PART_REMINDER_BATCH_EVENT,
        retry.entity_id == models.AuditEvent.id,
    ).exists()


def part_reminder_batch_read(
    event: models.AuditEvent, has_retry: bool = False, search: str = "", technician_id: uuid.UUID | None = None,
    read_receipts=None, read_state: schemas.PartReminderReadFilter | None = None,
    read_delay_seconds: int | None = None,
    duration_range: part_reminder_report.ReadDelayRange | None = None,
) -> schemas.PartReminderBatchRead:
    results = [
        schemas.PartReminderBatchResultRead.model_validate({**row, **receipt})
        for row, receipt in part_reminder_report.results_with_read_details(
            event, search, technician_id, read_receipts or {}, read_state, read_delay_seconds, duration_range,
        )
    ]
    return schemas.PartReminderBatchRead(
        id=event.id, actor_name=event.event_data["actor_name"], created_at=event.created_at,
        retry_of=event.entity_id, can_retry=not has_retry and any(row.status == "failed" for row in results),
        results=results,
    )


def filtered_part_reminder_batches(
    db: Session, owner_id: uuid.UUID, date_range: DateRange, sender_id: uuid.UUID | None,
    outcome: schemas.PartReminderResultStatus | None, search: str = "", technician_id: uuid.UUID | None = None,
    read_state: schemas.PartReminderReadFilter | None = None,
    duration_range: part_reminder_report.ReadDelayRange | None = None,
):
    event = models.AuditEvent
    query = part_reminder_batch_events(owner_id).where(
        *date_range.conditions(event.created_at),
    ).order_by(event.created_at.desc(), event.id.desc())
    if sender_id is not None:
        query = query.where(event.actor_id == sender_id)
    if outcome is not None or search or technician_id is not None or read_state is not None or (
        duration_range and duration_range.active
    ):
        # Inspect the stored result rows so batches recorded before the filters also match.
        results = part_reminder_result_rows(db, event.event_data)
        matching = select(1).select_from(results)
        matching = matching.where(*part_reminder_result_filters(
            db, event.id, results.c.value, owner_id, search, technician_id, read_state, duration_range,
        ))
        if outcome is not None:
            matching = matching.where(part_reminder_result_field(db, results.c.value, "status") == outcome)
        query = query.where(matching.exists())
    return query


def part_reminder_result_rows(db: Session, event_data):
    if db.get_bind().dialect.name == "sqlite":
        return func.json_each(event_data, "$.results").table_valued("value")
    return func.json_array_elements(event_data["results"]).table_valued("value")


def part_reminder_result_field(db: Session, row, field: str):
    if db.get_bind().dialect.name == "sqlite":
        return func.json_extract(row, f"$.{field}")
    return row.cast(JSON)[field].as_string()


def part_reminder_order_matches(db: Session, row, search: str):
    order_id = part_reminder_result_field(db, row, "work_order_id")
    vehicle_code = part_reminder_result_field(db, row, "vehicle_code")
    # Apply the same Turkish case folding with or without a database Unicode collation.
    vehicle_code = func.lower(func.replace(vehicle_code, "İ", "i"))
    for upper, lower in zip("ÇĞÖŞÜ", "çğöşü"):
        vehicle_code = func.replace(vehicle_code, upper, lower)
    return or_(
        (literal("se-") + func.lower(func.substr(order_id, 1, 6))).contains(search, autoescape=True),
        vehicle_code.contains(search, autoescape=True),
    )


def part_reminder_result_filters(
    db: Session, batch_id, row, owner_id: uuid.UUID, search: str, technician_id: uuid.UUID | None,
    read_state: schemas.PartReminderReadFilter | None,
    duration_range: part_reminder_report.ReadDelayRange | None = None,
):
    if search:
        yield part_reminder_order_matches(db, row, search)
    if technician_id is not None:
        yield part_reminder_result_field(db, row, "technician_id") == str(technician_id)
    if read_state is not None:
        yield part_reminder_read_matches(db, batch_id, row, owner_id, read_state)
    if duration_range and duration_range.active:
        yield from duration_range.conditions(part_reminder_read_delay(db, batch_id, row, owner_id))


def part_reminder_receipt_query(db: Session, row, owner_id: uuid.UUID):
    notice, job, vehicle = models.PartReadyNotification, models.WorkOrder, models.Vehicle
    receipt_id = part_reminder_result_field(db, row, "receipt_id")
    job_id = part_reminder_result_field(db, row, "work_order_id")
    return (
        select(1).select_from(notice).join(job, job.id == notice.work_order_id)
        .join(vehicle, vehicle.id == job.vehicle_id).where(
            vehicle.owner_id == owner_id,
            func.replace(notice.work_order_id.cast(String), "-", "") == func.replace(job_id, "-", ""),
            func.replace(notice.receipt_id.cast(String), "-", "") == func.replace(receipt_id, "-", ""),
        ).correlate_except(notice, job, vehicle)
    )


def part_reminder_delivery_query(db: Session, batch_id, row, owner_id: uuid.UUID):
    receipt_id = part_reminder_result_field(db, row, "receipt_id")
    reminder = aliased(models.AuditEvent)
    delivery = select(reminder.created_at).where(
        reminder.user_id == owner_id, reminder.entity_type == "work_order",
        reminder.event_type == PART_NOTIFICATION_REMINDER_EVENT,
        reminder.entity_id == models.PartReadyNotification.work_order_id,
        func.replace(reminder.event_data["request_id"].as_string(), "-", "") == func.replace(batch_id.cast(String), "-", ""),
        reminder.event_data["receipt_id"].as_string() == func.replace(receipt_id, "-", ""),
    ).order_by(reminder.created_at.desc(), reminder.id.desc()).limit(1).correlate_except(reminder)
    recipient = func.coalesce(
        part_reminder_result_field(db, row, "recipient_id"),
        delivery.with_only_columns(reminder.event_data["recipient_id"].as_string()).scalar_subquery(),
    )
    read_by_recipient = (part_reminder_result_field(db, row, "status") == "sent") & (
        func.replace(models.PartReadyNotification.read_by_id.cast(String), "-", "") == func.replace(recipient, "-", "")
    )
    return delivery.scalar_subquery(), read_by_recipient


def part_reminder_read_matches(db: Session, batch_id, row, owner_id: uuid.UUID, read_state: schemas.PartReminderReadFilter):
    notice = models.PartReadyNotification
    receipt = part_reminder_receipt_query(db, row, owner_id)
    status = part_reminder_result_field(db, row, "status")
    already_read = part_reminder_result_field(db, row, "reason") == "part_reminder_read"
    if read_state == "unread":
        return receipt.where(notice.read_at.is_(None), or_(status == "sent", already_read)).exists()

    sent_at, read_by_recipient = part_reminder_delivery_query(db, batch_id, row, owner_id)
    if read_state == "read_late":
        threshold = part_reminder_report.LATE_READ_THRESHOLD
        if db.get_bind().dialect.name == "sqlite":
            # SQLite stores these timestamps as UTC strings. Preserve the fractional second when adding the interval.
            deadline = func.datetime(func.substr(sent_at, 1, 19), f"+{int(threshold.total_seconds())} seconds").concat(
                func.substr(sent_at, 20),
            )
        else:
            deadline = sent_at + threshold
        return receipt.where(read_by_recipient, notice.read_at > deadline).exists()
    return receipt.where(
        notice.read_at.is_not(None), or_(already_read, read_by_recipient),
    ).exists()


def part_reminder_read_delay(db: Session, batch_id, row, owner_id: uuid.UUID):
    sent_at, read_by_recipient = part_reminder_delivery_query(db, batch_id, row, owner_id)
    read_at = models.PartReadyNotification.read_at
    if db.get_bind().dialect.name == "sqlite":
        # Match the whole-second durations used in the history rows, without floating-point date rounding.
        read_second = func.strftime("%s", func.substr(read_at, 1, 19)).cast(BigInteger)
        sent_second = func.strftime("%s", func.substr(sent_at, 1, 19)).cast(BigInteger)
        borrow = case((func.substr(read_at, 20) < func.substr(sent_at, 20), 1), else_=0)
        duration = read_second - sent_second - borrow
    else:
        duration = func.floor(extract("epoch", read_at - sent_at)).cast(BigInteger)
    return part_reminder_receipt_query(db, row, owner_id).with_only_columns(duration).where(
        read_by_recipient, read_at >= sent_at,
    ).scalar_subquery()


def read_part_reminder_duration_range(
    min_read_seconds: int | None = Query(default=None, ge=0, le=315537897599),
    max_read_seconds: int | None = Query(default=None, ge=0, le=315537897599),
    min_read_unit: schemas.PartReminderReadUnit = "seconds",
    max_read_unit: schemas.PartReminderReadUnit = "seconds",
) -> part_reminder_report.ReadDelayRange:
    if min_read_seconds is not None and max_read_seconds is not None and min_read_seconds > max_read_seconds:
        raise HTTPException(status_code=422, detail="En az okunma süresi, en fazla okunma süresini aşamaz")
    return part_reminder_report.ReadDelayRange(min_read_seconds, max_read_seconds, min_read_unit, max_read_unit)


def part_reminder_duration_filter(
    db: Session, query, owner_id: uuid.UUID, search: str, technician_id: uuid.UUID | None,
    read_state: schemas.PartReminderReadFilter | None, read_duration: schemas.PartReminderDurationFilter | None,
    duration_range: part_reminder_report.ReadDelayRange,
):
    if read_duration is None:
        return query, None, None

    batches = query.with_only_columns(models.AuditEvent.id, models.AuditEvent.event_data).order_by(None).subquery()
    rows = part_reminder_result_rows(db, batches.c.event_data)
    duration = part_reminder_read_delay(db, batches.c.id, rows.c.value, owner_id)
    candidates = select(duration.label("seconds")).select_from(batches.join(rows, true())).where(
        *part_reminder_result_filters(db, batches.c.id, rows.c.value, owner_id, search, technician_id, read_state),
        *duration_range.conditions(duration),
    ).subquery()
    shortest, longest = db.execute(select(func.min(candidates.c.seconds), func.max(candidates.c.seconds))).one()
    options = schemas.PartReminderDurationRange(shortest=shortest, longest=longest)
    seconds = shortest if read_duration == "shortest" else longest
    if seconds is None:
        return query.where(literal(False)), options, None

    event = models.AuditEvent
    rows = part_reminder_result_rows(db, event.event_data)
    matching = select(1).select_from(rows).where(
        *part_reminder_result_filters(db, event.id, rows.c.value, owner_id, search, technician_id, read_state),
        part_reminder_read_delay(db, event.id, rows.c.value, owner_id) == seconds,
    )
    return query.where(matching.exists()), options, seconds


def ordered_part_reminder_results(
    db: Session, query, owner_id: uuid.UUID, search: str, technician_id: uuid.UUID | None,
    read_state: schemas.PartReminderReadFilter | None, seconds: int | None, sort: schemas.PartReminderReadSort,
    duration_range: part_reminder_report.ReadDelayRange,
):
    event = models.AuditEvent
    batches = query.with_only_columns(event.id, event.created_at, event.event_data).order_by(None).subquery()
    results = part_reminder_result_rows(db, batches.c.event_data)
    duration = part_reminder_read_delay(db, batches.c.id, results.c.value, owner_id)
    work_order = part_reminder_result_field(db, results.c.value, "work_order_id")
    matching = select(
        batches.c.id.label("batch_id"), batches.c.created_at, work_order.label("work_order_id"),
        duration.label("duration"),
    ).select_from(batches.join(results, true())).where(
        *part_reminder_result_filters(db, batches.c.id, results.c.value, owner_id, search, technician_id, read_state),
        *duration_range.conditions(duration),
    )
    if seconds is not None:
        matching = matching.where(duration == seconds)
    rows = matching.subquery()
    by_duration = rows.c.duration.asc() if sort == "read_asc" else rows.c.duration.desc()
    return select(
        rows.c.batch_id, rows.c.work_order_id,
        func.row_number().over(order_by=(
            by_duration.nulls_last(), rows.c.created_at.desc(), rows.c.batch_id.desc(), rows.c.work_order_id,
        )).label("position"),
    ).cte()


def sorted_part_reminder_source(ordered):
    event = models.AuditEvent
    return select(event, ordered.c.work_order_id).join(ordered, ordered.c.batch_id == event.id).order_by(ordered.c.position)


def part_reminder_sorted_page(
    db: Session, query, owner_id: uuid.UUID, search: str, technician_id: uuid.UUID | None,
    read_state: schemas.PartReminderReadFilter | None, seconds: int | None, sort: schemas.PartReminderReadSort,
    before: uuid.UUID | None, before_work_order: uuid.UUID | None, page_size: int,
    duration_range: part_reminder_report.ReadDelayRange,
) -> tuple[list[schemas.PartReminderBatchRead], tuple[uuid.UUID, str] | None]:
    ordered = ordered_part_reminder_results(db, query, owner_id, search, technician_id, read_state, seconds, sort, duration_range)
    source = sorted_part_reminder_source(ordered).add_columns(part_reminder_batch_has_retry(owner_id))
    if before is not None:
        if before_work_order is None:
            raise HTTPException(status_code=422, detail="Sıralı geçmiş için iş emri imleci gerekli")
        cursor = select(ordered.c.position).where(
            ordered.c.batch_id == before, ordered.c.work_order_id == str(before_work_order),
        ).scalar_subquery()
        source = source.where(ordered.c.position > cursor)
    page = db.execute(source.limit(page_size + 1)).all()
    rows = page[:page_size]
    batches = list(dict.fromkeys(batch for batch, _, _ in rows))
    keys = [(batch.id, work_order_id) for batch, work_order_id, _ in rows]
    retried = {batch.id for batch, _, has_retry in rows if has_retry}
    history = [
        schemas.PartReminderBatchRead(
            id=batch.id, actor_name=batch.event_data["actor_name"], created_at=batch.created_at,
            retry_of=batch.entity_id, can_retry=batch.id not in retried and item["status"] == "failed",
            results=[schemas.PartReminderBatchResultRead.model_validate({**item, **receipt})],
        )
        for batch, item, receipt in part_reminder_report.history_results(
            db, owner_id, batches, search, technician_id, read_state, seconds, keys, duration_range,
        )
    ]
    return history, keys[-1] if len(page) > page_size else None


def part_reminder_export_rows(
    db: Session, query, owner_id: uuid.UUID, language: schemas.Language, search: str, technician_id: uuid.UUID | None,
    read_state: schemas.PartReminderReadFilter | None, seconds: int | None, sort: schemas.PartReminderReadSort | None,
    duration_range: part_reminder_report.ReadDelayRange,
):
    if sort is None:
        for page in db.scalars(query.execution_options(yield_per=100)).partitions():
            yield part_reminder_report.report_rows(
                db, owner_id, page, language, search, technician_id, read_state, seconds, duration_range=duration_range,
            )
        return

    ordered = ordered_part_reminder_results(db, query, owner_id, search, technician_id, read_state, seconds, sort, duration_range)
    source = sorted_part_reminder_source(ordered)
    for page in db.execute(source.execution_options(yield_per=100)).partitions():
        batches = list(dict.fromkeys(batch for batch, _ in page))
        keys = [(batch.id, work_order_id) for batch, work_order_id in page]
        yield part_reminder_report.report_rows(
            db, owner_id, batches, language, search, technician_id, read_state, seconds, keys, duration_range,
        )


def part_reminder_history_summary(
    db: Session, query, owner_id: uuid.UUID, search: str, technician_id: uuid.UUID | None,
    read_state: schemas.PartReminderReadFilter | None,
    read_delay_seconds: int | None = None,
    duration_range: part_reminder_report.ReadDelayRange | None = None,
) -> schemas.PartReminderSummary:
    batches = query.with_only_columns(models.AuditEvent.id, models.AuditEvent.event_data).order_by(None).subquery()
    results = part_reminder_result_rows(db, batches.c.event_data)
    result_status = part_reminder_result_field(db, results.c.value, "status")
    if read_state in ("read_late", "unread"):
        read_status = literal(read_state)
    else:
        late = (part_reminder_read_matches(db, batches.c.id, results.c.value, owner_id, "read_late"), "read_late")
        if read_state == "read":
            read_status = case(late, else_="read")
        else:
            read_status = case(
                late,
                (part_reminder_read_matches(db, batches.c.id, results.c.value, owner_id, "unread"), "unread"),
                (part_reminder_read_matches(db, batches.c.id, results.c.value, owner_id, "read"), "read"),
            )
    duration = (
        literal(None).cast(BigInteger) if read_state == "unread"
        else part_reminder_read_delay(db, batches.c.id, results.c.value, owner_id)
    )
    matching = select(
        result_status.label("status"), read_status.label("read_status"), duration.label("duration"),
    ).select_from(
        batches.join(results, true()),
    ).where(*part_reminder_result_filters(
        db, batches.c.id, results.c.value, owner_id, search, technician_id, read_state,
    ))
    if read_delay_seconds is not None:
        matching = matching.where(duration == read_delay_seconds)
    if duration_range is not None:
        matching = matching.where(*duration_range.conditions(duration))
    matching_results = matching.subquery()
    duration = matching_results.c.duration
    totals = select(
        matching_results.c.status, matching_results.c.read_status, func.count(), func.sum(duration),
        func.count(duration), func.min(duration), func.max(duration),
    ).group_by(matching_results.c.status, matching_results.c.read_status)
    counts: Counter[str] = Counter()
    durations = part_reminder_report.ReadDelayStats()
    for status, read, count, total, timed_count, shortest, longest in db.execute(totals):
        counts[status] += count
        if read:
            counts[read] += count
        if read == "read_late":
            counts["read"] += count
        durations.add_group(int(total or 0), timed_count, shortest, longest)
    return schemas.PartReminderSummary(
        **counts, average_read_delay_seconds=durations.average,
        shortest_read_delay_seconds=durations.shortest, longest_read_delay_seconds=durations.longest,
    )


@app.get(f"{settings.api_prefix}/workshop-queue/part-reminder-batches", response_model=schemas.PartReminderBatchHistory)
def list_part_reminder_batches(
    request: Request, response: Response, before: uuid.UUID | None = None, db: Session = Depends(get_db),
    date_range: DateRange = Depends(read_date_range), sender_id: uuid.UUID | None = None,
    outcome: schemas.PartReminderResultStatus | None = None,
    search: str = Query(default="", max_length=120),
    technician_id: uuid.UUID | None = None,
    read_state: schemas.PartReminderReadFilter | None = None,
    read_duration: schemas.PartReminderDurationFilter | None = None,
    sort: schemas.PartReminderReadSort | None = None, before_work_order: uuid.UUID | None = None,
    duration_range: part_reminder_report.ReadDelayRange = Depends(read_part_reminder_duration_range),
):
    response.headers["Cache-Control"] = "private, no-store"
    owner_id = request.state.owner_id
    event = models.AuditEvent
    search = part_reminder_report.normalize_search(search)
    filtered = filtered_part_reminder_batches(
        db, owner_id, date_range, sender_id, outcome, search, technician_id, read_state, duration_range,
    )
    filtered, duration_options, seconds = part_reminder_duration_filter(
        db, filtered, owner_id, search, technician_id, read_state, read_duration, duration_range,
    )
    page_size = 10
    next_before_work_order = None
    if sort is not None:
        batches, cursor = part_reminder_sorted_page(
            db, filtered, owner_id, search, technician_id, read_state, seconds, sort, before, before_work_order, page_size,
            duration_range,
        )
        next_before, next_before_work_order = cursor or (None, None)
    else:
        query = filtered.add_columns(part_reminder_batch_has_retry(owner_id))
        if before is not None:
            cursor_batch = db.scalar(part_reminder_batch_events(owner_id).where(event.id == before))
            if cursor_batch is None:
                raise HTTPException(status_code=404, detail="Toplu hatırlatma bulunamadı")
            query = query.where(or_(
                event.created_at < cursor_batch.created_at,
                (event.created_at == cursor_batch.created_at) & (event.id < cursor_batch.id),
            ))
        rows = db.execute(query.limit(page_size + 1)).all()
        page = rows[:page_size]
        receipts = part_reminder_report.read_receipts(db, owner_id, [batch for batch, _ in page], search, technician_id)
        batches = [
            part_reminder_batch_read(batch, has_retry, search, technician_id, receipts, read_state, seconds, duration_range)
            for batch, has_retry in page
        ]
        next_before = rows[page_size - 1][0].id if len(rows) > page_size else None
    return schemas.PartReminderBatchHistory(
        batches=batches, next_before=next_before, next_before_work_order=next_before_work_order,
        senders=part_reminder_batch_senders(db, owner_id) if before is None else [],
        technicians=part_reminder_batch_technicians(db, owner_id) if before is None else [],
        summary=part_reminder_history_summary(db, filtered, owner_id, search, technician_id, read_state, seconds, duration_range)
        if before is None else None,
        duration_filter_options=duration_options if before is None else None,
    )


PART_REMINDER_SAVED_FILTER_PATH = f"{settings.api_prefix}/workshop-queue/part-reminder-batches/saved-filters"


def shared_part_reminder_filters(owner_id: uuid.UUID):
    saved_filter, member = models.PartReminderSavedFilter, models.TeamMembership
    is_advisor = select(member.member_id).where(
        member.member_id == saved_filter.user_id, member.owner_id == owner_id,
        member.active.is_(True), member.role == "advisor",
    ).exists()
    return and_(
        saved_filter.owner_id == owner_id, saved_filter.is_shared.is_(True),
        or_(saved_filter.user_id == owner_id, is_advisor),
    )


def part_reminder_source_details(
    copy: models.PartReminderSavedFilter, source: models.PartReminderSavedFilter | None,
) -> schemas.PartReminderFilterSourceRead | None:
    if source is not None:
        return schemas.PartReminderFilterSourceRead(
            name=source.name, status="current" if source.revision == copy.source_revision else "updated",
        )
    if copy.source_name is not None:
        return schemas.PartReminderFilterSourceRead(name=copy.source_name, status="unavailable")
    return None


@app.get(
    PART_REMINDER_SAVED_FILTER_PATH, response_model=list[schemas.PartReminderSavedFilterRead],
    response_model_exclude_none=True,
)
def list_part_reminder_saved_filters(request: Request, response: Response, db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "private, no-store"
    user_id, owner_id = request.state.user.id, request.state.owner_id
    saved_filter = models.PartReminderSavedFilter
    rows = db.execute(
        select(saved_filter, models.User.full_name).join(models.User, models.User.id == saved_filter.user_id)
        .where(or_(
            and_(saved_filter.user_id == user_id, saved_filter.owner_id == owner_id),
            shared_part_reminder_filters(owner_id),
        )).order_by(saved_filter.name, saved_filter.id)
    ).all()
    sources = {row.id: row for row, _ in rows if row.user_id != user_id}
    return [
        schemas.PartReminderSavedFilterRead.model_validate(row).model_copy(update={
            "is_owned": row.user_id == user_id,
            "is_default": row.user_id == user_id and row.is_default,
            "shared_by": name if row.user_id != user_id else None,
            "source": part_reminder_source_details(row, sources.get(row.source_filter_id)) if row.user_id == user_id else None,
        })
        for row, name in rows
    ]


def get_shared_part_reminder_filter(
    db: Session, source_id: uuid.UUID | None, owner_id: uuid.UUID, user_id: uuid.UUID, *, lock: bool = False,
) -> models.PartReminderSavedFilter | None:
    if source_id is None:
        return None
    model = models.PartReminderSavedFilter
    query = select(model).where(model.id == source_id, model.user_id != user_id, shared_part_reminder_filters(owner_id))
    return db.scalar(query.with_for_update(read=True) if lock else query)


def check_part_reminder_source_revision(source: models.PartReminderSavedFilter, revision: int) -> None:
    if source.revision != revision:
        raise HTTPException(status_code=409, detail={
            "code": "reminder_filter_source_changed", "message": "Kaynak filtre değişti. Yenileyip tekrar deneyin.",
        })


def normalize_part_reminder_saved_criteria(criteria: schemas.PartReminderSavedCriteria) -> dict:
    read_date_range(criteria.start_date, criteria.end_date)
    read_part_reminder_duration_range(
        criteria.min_read_seconds, criteria.max_read_seconds,
        criteria.min_read_unit or "seconds", criteria.max_read_unit or "seconds",
    )
    filters = criteria.model_dump(mode="json", exclude_none=True, exclude={"min_read_unit", "max_read_unit"})
    if not criteria.search:
        filters.pop("search", None)
    if not filters:
        raise HTTPException(status_code=422, detail="Önce bir filtre uygulayın")
    if criteria.min_read_seconds is not None and criteria.min_read_unit:
        filters["min_read_unit"] = criteria.min_read_unit
    if criteria.max_read_seconds is not None and criteria.max_read_unit:
        filters["max_read_unit"] = criteria.max_read_unit
    return filters


def commit_part_reminder_saved_filter(db: Session) -> None:
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Bu adla kayıtlı bir filtre var") from exc


@app.post(
    PART_REMINDER_SAVED_FILTER_PATH, status_code=201, response_model=schemas.PartReminderSavedFilterRead,
    response_model_exclude_none=True,
)
def create_part_reminder_saved_filter(
    payload: schemas.PartReminderSavedFilterSave, request: Request, db: Session = Depends(get_db),
):
    saved_filter = models.PartReminderSavedFilter(
        user_id=request.state.user.id, owner_id=request.state.owner_id, name=payload.name,
        filters=normalize_part_reminder_saved_criteria(payload.filters),
    )
    source = None
    if payload.source is not None:
        source = get_shared_part_reminder_filter(db, payload.source.id, saved_filter.owner_id, saved_filter.user_id, lock=True)
        if source is None:
            raise HTTPException(status_code=404, detail="Kaynak filtre bulunamadı")
        check_part_reminder_source_revision(source, payload.source.revision)
        saved_filter.source_filter_id = source.id
        saved_filter.source_name = source.name
        saved_filter.source_revision = source.revision
    db.add(saved_filter)
    commit_part_reminder_saved_filter(db)
    return schemas.PartReminderSavedFilterRead.model_validate(saved_filter).model_copy(update={
        "source": part_reminder_source_details(saved_filter, source),
    })


@app.put(
    PART_REMINDER_SAVED_FILTER_PATH + "/{filter_id}", response_model=schemas.PartReminderSavedFilterRead,
    response_model_exclude_none=True,
)
def update_part_reminder_saved_filter(
    filter_id: uuid.UUID, payload: schemas.PartReminderSavedFilterCreate, request: Request, db: Session = Depends(get_db),
):
    model = models.PartReminderSavedFilter
    saved_filter = db.scalar(select(model).where(
        model.id == filter_id, model.user_id == request.state.user.id, model.owner_id == request.state.owner_id,
    ).with_for_update())
    if saved_filter is None:
        raise HTTPException(status_code=404, detail="Kayıtlı filtre bulunamadı")
    criteria = normalize_part_reminder_saved_criteria(payload.filters)
    if saved_filter.filters != criteria or saved_filter.name != payload.name:
        saved_filter.revision += 1
    saved_filter.filters = criteria
    saved_filter.name = payload.name
    commit_part_reminder_saved_filter(db)
    source = get_shared_part_reminder_filter(db, saved_filter.source_filter_id, saved_filter.owner_id, saved_filter.user_id)
    return schemas.PartReminderSavedFilterRead.model_validate(saved_filter).model_copy(update={
        "source": part_reminder_source_details(saved_filter, source),
    })


@app.delete(PART_REMINDER_SAVED_FILTER_PATH + "/{filter_id}", status_code=204)
def delete_part_reminder_saved_filter(filter_id: uuid.UUID, request: Request, db: Session = Depends(get_db)):
    saved_filter = models.PartReminderSavedFilter
    result = db.execute(delete(saved_filter).where(
        saved_filter.id == filter_id,
        saved_filter.user_id == request.state.user.id,
        saved_filter.owner_id == request.state.owner_id,
    ))
    if result.rowcount == 0:
        raise HTTPException(status_code=404, detail="Kayıtlı filtre bulunamadı")
    db.commit()


@app.put(PART_REMINDER_SAVED_FILTER_PATH + "/{filter_id}/default", status_code=204)
def set_part_reminder_default_filter(
    filter_id: uuid.UUID, payload: schemas.PartReminderSavedFilterDefault, request: Request, db: Session = Depends(get_db),
):
    user_id = request.state.user.id
    owner_id = request.state.owner_id
    # Serialize default changes even when two requests select different filters.
    db.scalar(select(models.User.id).where(models.User.id == user_id).with_for_update())
    model = models.PartReminderSavedFilter
    scope = (model.user_id == user_id, model.owner_id == owner_id)
    chosen = db.scalar(select(model).where(*scope, model.id == filter_id).with_for_update())
    if chosen is None:
        raise HTTPException(status_code=404, detail="Kayıtlı filtre bulunamadı")
    if payload.is_default and not chosen.is_default:
        db.execute(update(model).where(*scope, model.is_default.is_(True)).values(is_default=False))
    chosen.is_default = payload.is_default
    db.commit()


@app.put(PART_REMINDER_SAVED_FILTER_PATH + "/{filter_id}/sharing", status_code=204)
def set_part_reminder_saved_filter_sharing(
    filter_id: uuid.UUID, payload: schemas.PartReminderSavedFilterSharing, request: Request, db: Session = Depends(get_db),
):
    model = models.PartReminderSavedFilter
    result = db.execute(update(model).where(
        model.id == filter_id, model.user_id == request.state.user.id, model.owner_id == request.state.owner_id,
    ).values(is_shared=payload.is_shared))
    if result.rowcount == 0:
        raise HTTPException(status_code=404, detail="Kayıtlı filtre bulunamadı")
    db.commit()


def part_reminder_copy_and_source(db: Session, filter_id: uuid.UUID, request: Request, *, lock: bool = False):
    model = models.PartReminderSavedFilter
    scope = (model.id == filter_id, model.user_id == request.state.user.id, model.owner_id == request.state.owner_id)
    query = select(model).where(*scope)
    copy = db.scalar(query.with_for_update() if lock else query)
    if copy is None:
        raise HTTPException(status_code=404, detail="Kayıtlı filtre bulunamadı")
    source = get_shared_part_reminder_filter(db, copy.source_filter_id, copy.owner_id, copy.user_id, lock=lock)
    if source is None:
        raise HTTPException(status_code=404, detail="Kaynak filtre bulunamadı")
    return copy, source


@app.get(
    PART_REMINDER_SAVED_FILTER_PATH + "/{filter_id}/source", response_model=schemas.PartReminderFilterComparison,
    response_model_exclude_none=True,
)
def preview_part_reminder_saved_filter_source(
    filter_id: uuid.UUID, request: Request, response: Response, db: Session = Depends(get_db),
):
    copy, source = part_reminder_copy_and_source(db, filter_id, request)
    response.headers["Cache-Control"] = "private, no-store"
    return {"personal": copy, "source": source}


@app.put(
    PART_REMINDER_SAVED_FILTER_PATH + "/{filter_id}/source", response_model=schemas.PartReminderSavedFilterRead,
    response_model_exclude_none=True,
)
def refresh_part_reminder_saved_filter(
    filter_id: uuid.UUID, payload: schemas.PartReminderFilterRefresh, request: Request, db: Session = Depends(get_db),
):
    copy, source = part_reminder_copy_and_source(db, filter_id, request, lock=True)
    if copy.revision != payload.copy_revision:
        raise HTTPException(status_code=409, detail="Kopya karşılaştırma açıldıktan sonra değişti")
    check_part_reminder_source_revision(source, payload.source_revision)
    if copy.source_revision != source.revision:
        criteria = source.filters
        if payload.fields is not None:
            if not payload.fields and copy.filters != source.filters:
                raise HTTPException(status_code=422, detail="Güncellenecek en az bir filtre koşulu seçin")
            keys = payload.fields | {
                unit for bound, unit in (("min_read_seconds", "min_read_unit"), ("max_read_seconds", "max_read_unit"))
                if bound in payload.fields
            }
            merged = {key: value for key, value in copy.filters.items() if key not in keys}
            merged.update({key: source.filters[key] for key in keys if key in source.filters})
            criteria = normalize_part_reminder_saved_criteria(schemas.PartReminderSavedCriteria.model_validate(merged))
        copy.revision += 1
        copy.filters = criteria
        copy.source_revision = source.revision
        copy.source_name = source.name
    db.commit()
    return schemas.PartReminderSavedFilterRead.model_validate(copy).model_copy(update={
        "source": part_reminder_source_details(copy, source),
    })


def part_reminder_export_filters(
    db: Session, owner_id: uuid.UUID, date_range: DateRange, sender_id: uuid.UUID | None,
    technician_id: uuid.UUID | None, outcome: schemas.PartReminderResultStatus | None,
    read_state: schemas.PartReminderReadFilter | None, search: str, sort: schemas.PartReminderReadSort | None,
    read_duration: schemas.PartReminderDurationFilter | None, duration_range: part_reminder_report.ReadDelayRange,
    language: schemas.Language,
) -> list[tuple[str, str]]:
    unknown = "Adı bulunamadı" if language == "tr" else "Name unavailable"
    sender_name = None
    if sender_id is not None:
        sender_name = next((sender.name for sender in part_reminder_batch_senders(db, owner_id) if sender.id == sender_id), unknown)
    technician_name = None
    if technician_id is not None:
        technician_name = next(
            (technician.name for technician in part_reminder_batch_technicians(db, owner_id) if technician.id == technician_id), unknown,
        )
    return part_reminder_report.filter_summary(
        date_range, sender_name, technician_name, outcome, read_state, search, sort, read_duration, duration_range, language,
    )


@app.get(f"{settings.api_prefix}/workshop-queue/part-reminder-batches/export.csv")
def export_part_reminder_batches(
    request: Request, date_range: DateRange = Depends(read_date_range), sender_id: uuid.UUID | None = None,
    outcome: schemas.PartReminderResultStatus | None = None, language: schemas.Language = "tr",
    search: str = Query(default="", max_length=120),
    technician_id: uuid.UUID | None = None,
    read_state: schemas.PartReminderReadFilter | None = None,
    read_duration: schemas.PartReminderDurationFilter | None = None,
    sort: schemas.PartReminderReadSort | None = None,
    duration_range: part_reminder_report.ReadDelayRange = Depends(read_part_reminder_duration_range),
) -> StreamingResponse:
    owner_id = request.state.owner_id
    search_term = part_reminder_report.normalize_search(search)

    def rows():
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(part_reminder_report.HEADERS[language])
        counts: Counter[str] = Counter()
        durations = part_reminder_report.ReadDelayStats()
        with SessionLocal() as db:
            filters = part_reminder_export_filters(
                db, owner_id, date_range, sender_id, technician_id, outcome, read_state, search, sort,
                read_duration, duration_range, language,
            )
            query = filtered_part_reminder_batches(
                db, owner_id, date_range, sender_id, outcome, search_term, technician_id, read_state, duration_range,
            )
            query, _, seconds = part_reminder_duration_filter(
                db, query, owner_id, search_term, technician_id, read_state, read_duration, duration_range,
            )
            yield "\ufeff" + output.getvalue()
            for entries in part_reminder_export_rows(
                db, query, owner_id, language, search_term, technician_id, read_state, seconds, sort, duration_range,
            ):
                output.seek(0)
                output.truncate(0)
                for entry in entries:
                    counts[entry.status] += 1
                    counts[entry.read_state] += 1
                    counts["read_late"] += entry.read_late
                    durations.add(entry.read_delay_seconds)
                    writer.writerow([
                        csv_cell(entry.actor), entry.sent_at, entry.order_code, part_reminder_report.result_label(entry.status, language),
                        csv_cell(entry.reason), csv_cell(entry.technician), part_reminder_report.read_state_label(entry.read_state, language),
                        entry.read_at, part_reminder_report.format_read_delay(entry.read_delay_seconds, language),
                    ])
                yield output.getvalue()
        output.seek(0)
        output.truncate(0)
        writer.writerow([])
        empty_cells = [""] * (len(part_reminder_report.HEADERS[language]) - 2)
        writer.writerow([part_reminder_report.SUMMARY_TITLE[language], "Adet" if language == "tr" else "Count", *empty_cells])
        for label, value in part_reminder_report.summary_values(counts, durations, language):
            writer.writerow([label, value, *empty_cells])
        writer.writerow([part_reminder_report.FILTERS_TITLE[language], "", *empty_cells])
        for label, value in filters:
            writer.writerow([label, csv_cell(value), *empty_cells])
        yield output.getvalue()

    return StreamingResponse(rows(), media_type="text/csv", headers={
        "Content-Disposition": 'attachment; filename="toplu-hatirlatma-gecmisi.csv"',
        "Cache-Control": "private, no-store",
    })


@app.get(f"{settings.api_prefix}/workshop-queue/part-reminder-batches/export.pdf")
def download_part_reminder_batches_pdf(
    request: Request, date_range: DateRange = Depends(read_date_range), sender_id: uuid.UUID | None = None,
    outcome: schemas.PartReminderResultStatus | None = None, language: schemas.Language = "tr",
    search: str = Query(default="", max_length=120),
    technician_id: uuid.UUID | None = None,
    read_state: schemas.PartReminderReadFilter | None = None,
    read_duration: schemas.PartReminderDurationFilter | None = None,
    sort: schemas.PartReminderReadSort | None = None,
    duration_range: part_reminder_report.ReadDelayRange = Depends(read_part_reminder_duration_range),
    db: Session = Depends(get_db),
) -> Response:
    owner_id = request.state.owner_id
    workshop = workshop_name(db, owner_id)
    filters = part_reminder_export_filters(
        db, owner_id, date_range, sender_id, technician_id, outcome, read_state, search, sort,
        read_duration, duration_range, language,
    )
    search = part_reminder_report.normalize_search(search)
    query = filtered_part_reminder_batches(db, owner_id, date_range, sender_id, outcome, search, technician_id, read_state, duration_range)
    query, _, seconds = part_reminder_duration_filter(
        db, query, owner_id, search, technician_id, read_state, read_duration, duration_range,
    )
    entries = [
        entry
        for page in part_reminder_export_rows(
            db, query, owner_id, language, search, technician_id, read_state, seconds, sort, duration_range,
        )
        for entry in page
    ]
    db.rollback()
    return pdf_response(
        part_reminder_report.render_pdf(entries, workshop, language, filters), "toplu-hatirlatma-gecmisi",
    )


def part_reminder_batch_senders(db: Session, owner_id: uuid.UUID) -> list[schemas.PartReminderSender]:
    event, user = models.AuditEvent, models.User
    actor_name = event.event_data["actor_name"].as_string()
    # Keep the last recorded name available for former team members.
    names = part_reminder_batch_events(owner_id).where(event.actor_id.is_not(None)).with_only_columns(
        event.actor_id.label("actor_id"), actor_name.label("actor_name"),
        func.row_number().over(partition_by=event.actor_id, order_by=(event.created_at.desc(), event.id.desc())).label("latest"),
    ).subquery()
    display_name = func.coalesce(user.full_name, names.c.actor_name)
    return [
        schemas.PartReminderSender(id=actor_id, name=name)
        for actor_id, name in db.execute(
            select(names.c.actor_id, display_name).outerjoin(user, user.id == names.c.actor_id)
            .where(names.c.latest == 1).order_by(display_name, names.c.actor_id)
        )
    ]


def part_reminder_batch_technicians(db: Session, owner_id: uuid.UUID) -> list[schemas.PartReminderSender]:
    event = models.AuditEvent
    batches = part_reminder_batch_events(owner_id).with_only_columns(event.created_at, event.id, event.event_data).subquery()
    results = part_reminder_result_rows(db, batches.c.event_data)
    technician_id = part_reminder_result_field(db, results.c.value, "technician_id")
    name = part_reminder_result_field(db, results.c.value, "technician_name")
    names = select(
        technician_id.label("id"), name.label("name"),
        func.row_number().over(partition_by=technician_id, order_by=(batches.c.created_at.desc(), batches.c.id.desc())).label("latest"),
    ).select_from(batches.join(results, true())).where(technician_id.is_not(None), name.is_not(None)).subquery()
    return [
        schemas.PartReminderSender(id=identifier, name=full_name)
        for identifier, full_name in db.execute(
            select(names.c.id, names.c.name).where(names.c.latest == 1).order_by(names.c.name, names.c.id),
        )
    ]


@app.post(f"{settings.api_prefix}/workshop-queue/part-reminder-batches", response_model=schemas.PartReminderBatchRead, status_code=201)
def send_part_reminder_batch(
    payload: schemas.PartReminderBatchCreate, request: Request, response: Response, db: Session = Depends(get_db),
):
    response.headers["Cache-Control"] = "private, no-store"
    owner_id, actor = request.state.owner_id, request.state.user
    event = models.AuditEvent
    events = part_reminder_batch_events(owner_id)
    has_retry = part_reminder_batch_has_retry(owner_id)
    replay = events.where(
        event.id == payload.request_id, event.actor_id == actor.id, event.entity_id == payload.retry_of,
    ).add_columns(has_retry)

    def batch_response(batch: models.AuditEvent, retried: bool = False):
        receipts = part_reminder_report.read_receipts(db, owner_id, [batch], "", None)
        return part_reminder_batch_read(batch, retried, read_receipts=receipts)

    if existing := db.execute(replay).one_or_none():
        return batch_response(*existing)

    targets = payload.targets or []
    previous_results = {}
    if payload.retry_of is not None:
        previous = db.scalar(events.where(event.id == payload.retry_of).with_for_update())
        if previous is None:
            raise HTTPException(status_code=404, detail="Toplu hatırlatma bulunamadı")
        if existing := db.execute(replay).one_or_none():
            return batch_response(*existing)
        if db.scalar(events.where(event.entity_id == previous.id).with_only_columns(event.id).limit(1)):
            raise HTTPException(status_code=409, detail="Bu toplu hatırlatma zaten tekrar denendi")
        for result in part_reminder_batch_read(previous).results:
            if result.status == "failed":
                previous_results[result.work_order_id] = result
                targets.append(result)
        if not targets:
            raise HTTPException(status_code=409, detail="Tekrar denenecek iş emri yok")

    batch = event(
        id=payload.request_id, user_id=owner_id, actor_id=actor.id, event_type=PART_REMINDER_BATCH_EVENT,
        entity_type="part_reminder_batch", entity_id=payload.retry_of, created_at=datetime.now(timezone.utc),
        event_data={"actor_name": actor.full_name},
    )
    try:
        db.add(batch)
        db.flush()
    except IntegrityError:
        db.rollback()
        if existing := db.execute(replay).one_or_none():
            return batch_response(*existing)
        raise HTTPException(status_code=409, detail="Toplu hatırlatma isteği zaten kullanıldı") from None

    results = {}
    recipients = {}
    # Lock work orders in the same order in concurrent batches.
    for target in sorted(targets, key=lambda item: item.work_order_id):
        prior = previous_results.get(target.work_order_id)
        result = schemas.PartReminderBatchResult(
            work_order_id=target.work_order_id, receipt_id=target.receipt_id, status="sent",
            vehicle_code=prior.vehicle_code if prior else None,
            vehicle_description=prior.vehicle_description if prior else None,
        )
        try:
            with db.begin_nested():
                job = get_work_order_or_404(target.work_order_id, owner_id, db, lock_for_update=True)
                vehicle = job.vehicle
                result.vehicle_code = vehicle.anonymous_code
                result.vehicle_description = f"{vehicle.brand} {vehicle.model}"
                recorded = record_part_ready_reminder(db, job, target.receipt_id, schemas.PartNotificationReminderCreate(
                    request_id=batch.id, overdue_only=True,
                ), owner_id, actor, result)
                if recipient_technician := recorded.event_data.get("technician_id"):
                    result.technician_id = uuid.UUID(recipient_technician)
                    result.technician_name = recorded.event_data["technician_name"]
                recipients[target.work_order_id] = recorded.event_data.get("recipient_id")
        except HTTPException as exc:
            result.status = "skipped"
            result.reason = exc.detail["code"] if isinstance(exc.detail, dict) else "notFound"
        except SQLAlchemyError:
            logger.exception("Could not record part reminder for work order %s", target.work_order_id)
            result.status = "failed"
            result.reason = "unconfirmed"
        results[target.work_order_id] = result

    batch.event_data = {
        "actor_name": actor.full_name,
        "results": [
            {**results[target.work_order_id].model_dump(mode="json"), "recipient_id": recipients.get(target.work_order_id)}
            for target in targets
        ],
    }
    result = batch_response(batch)
    db.commit()
    return result


@app.patch(
    f"{settings.api_prefix}/work-orders/{{work_order_id}}/part-orders/{{part_order_id}}/schedule",
    response_model=schemas.PartOrderRead,
)
def reschedule_part_order(
    work_order_id: uuid.UUID, part_order_id: uuid.UUID, payload: schemas.PartOrderReschedule,
    request: Request, db: Session = Depends(get_db),
) -> schemas.PartOrderRead:
    owner_id = request.state.owner_id
    job = get_work_order_or_404(work_order_id, owner_id, db, lock_for_update=True)
    order = db.scalar(select(models.PartOrder).where(
        models.PartOrder.id == part_order_id, models.PartOrder.work_order_id == job.id,
    ))
    if order is None:
        raise HTTPException(status_code=404, detail="Parça siparişi bulunamadı")
    if order.status != "ordered" or job.delivered_at or job.status in {"completed", "cancelled"}:
        raise HTTPException(status_code=409, detail="Yalnızca açık işlerde bekleyen parça siparişlerinin tarihi değiştirilebilir")
    part = get_inventory_part_or_404(order.part_id, owner_id, db)
    if order.expected_on == payload.expected_on:
        return part_order_read(order, part)
    if payload.version != order.schedule_version:
        raise HTTPException(status_code=409, detail="Parçanın geliş tarihi değişti. Güncel siparişi kontrol edin")
    if payload.expected_on < scheduling.workshop_today():
        raise HTTPException(status_code=422, detail="Beklenen parça tarihi geçmişte olamaz")
    previous = order.expected_on
    order.previous_expected_on = previous
    order.expected_on = payload.expected_on
    order.schedule_version += 1
    auth.add_audit_event(
        db, owner_id, "part_order.rescheduled", entity_type="part_order", entity_id=order.id,
        event_data={"work_order_id": str(job.id), "previous_expected_on": str(previous), "expected_on": str(order.expected_on)},
    )
    db.commit()
    return part_order_read(order, part)


@app.get(
    f"{settings.api_prefix}/work-orders/{{work_order_id}}/reserved-parts",
    response_model=list[schemas.ReservedWorkOrderPart],
)
def list_work_order_reserved_parts(
    work_order_id: uuid.UUID, request: Request, response: Response, db: Session = Depends(get_db),
) -> list[schemas.ReservedWorkOrderPart]:
    owner_id = request.state.owner_id
    get_work_order_or_404(work_order_id, owner_id, db)
    response.headers["Cache-Control"] = "private, no-store"
    return stock_allocation.list_for_work_order(db, work_order_id, owner_id)


def read_reason_recorded_date_range(
    recorded_start_date: date | None = None, recorded_end_date: date | None = None,
) -> DateRange:
    return read_date_range(recorded_start_date, recorded_end_date)


@app.get(f"{settings.api_prefix}/quality/repeat-repairs", response_model=schemas.RepeatRepairQualityPage)
def list_repeat_repair_quality(
    request: Request, response: Response, date_range: DateRange = Depends(read_date_range),
    recorded_dates: DateRange = Depends(read_reason_recorded_date_range),
    vehicle_id: uuid.UUID | None = None, reason: str = Query(default="", max_length=repeat_faults.REASON_SEARCH_LIMIT),
    reason_status: schemas.RepeatRepairReasonStatus | None = None,
    warranty_status: schemas.WarrantyStatusFilter | None = None,
    reviewer_id: uuid.UUID | None = None, offset: int = Query(default=0, ge=0),
    limit: int = Query(default=25, ge=1, le=100), db: Session = Depends(get_db),
) -> schemas.RepeatRepairQualityPage:
    response.headers["Cache-Control"] = "private, no-store"
    return repeat_faults.quality_page(
        db, request.state.owner_id, offset, limit, date_range, vehicle_id, reason.strip(), reviewer_id,
        recorded_dates=recorded_dates, reason_status=reason_status, warranty_status=warranty_status,
    )


@app.get(f"{settings.api_prefix}/quality/repeat-repairs/reviewers", response_model=list[schemas.RepeatRepairQualityReviewer])
def list_repeat_repair_quality_reviewers(request: Request, response: Response, db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "private, no-store"
    return repeat_faults.quality_reviewers(db, request.state.owner_id)


@app.get(f"{settings.api_prefix}/work-orders/{{work_order_id}}/warranty-terms", response_model=schemas.RepairWarrantyTerms)
def get_repair_warranty(
    work_order_id: uuid.UUID, request: Request, response: Response, db: Session = Depends(get_db),
) -> schemas.RepairWarrantyTerms:
    response.headers["Cache-Control"] = "private, no-store"
    order = get_work_order_or_404(work_order_id, request.state.owner_id, db)
    terms = db.get(models.RepairWarrantyTerms, order.id)
    return schemas.RepairWarrantyTerms.model_validate(terms) if terms else schemas.RepairWarrantyTerms()


@app.put(f"{settings.api_prefix}/work-orders/{{work_order_id}}/warranty-terms", response_model=schemas.RepairWarrantyTerms)
def save_repair_warranty(
    work_order_id: uuid.UUID, payload: schemas.RepairWarrantyTerms, request: Request, db: Session = Depends(get_db),
) -> models.RepairWarrantyTerms | schemas.RepairWarrantyTerms:
    owner_id = request.state.owner_id
    order = get_work_order_or_404(work_order_id, owner_id, db, lock_for_update=True)
    if order.status != "completed":
        raise HTTPException(status_code=409, detail="Garanti koşulları tamamlanmış onarıma kaydedilebilir")
    terms = db.get(models.RepairWarrantyTerms, order.id)
    revision = terms.revision if terms else 0
    if payload.revision != revision:
        raise HTTPException(status_code=409, detail="Garanti koşulları değişti. Güncel kaydı açıp tekrar deneyin")
    fields = payload.model_dump(exclude={"revision"})
    for key in ("part_terms", "labor_terms"):
        fields[key] = fields[key] or None
    if terms is not None and all(getattr(terms, key) == value for key, value in fields.items()):
        return terms
    if terms is None and not any(fields.values()):
        return schemas.RepairWarrantyTerms()
    if terms is None:
        terms = models.RepairWarrantyTerms(work_order_id=order.id)
        db.add(terms)
    for key, value in fields.items():
        setattr(terms, key, value)
    terms.revision = revision + 1
    auth.add_audit_event(
        db, owner_id, "work_order.repair_warranty_updated", entity_type="work_order", entity_id=order.id,
        event_data={"revision": terms.revision},
    )
    db.commit()
    return terms


@app.put(f"{settings.api_prefix}/quality/repeat-repairs/{{work_order_id}}/warranty", response_model=schemas.ReturnWarrantyRead)
def save_return_warranty(
    work_order_id: uuid.UUID, payload: schemas.ReturnWarrantyInput, request: Request, db: Session = Depends(get_db),
) -> models.ReturnWarrantyDecision:
    owner_id = request.state.owner_id
    order = get_work_order_or_404(work_order_id, owner_id, db, lock_for_update=True)
    review = db.get(models.RepeatFaultReview, order.id)
    if order.status == "cancelled" or review is None or review.decision != "confirmed":
        raise HTTPException(status_code=409, detail="Garanti kararı için doğrulanmış bir tekrar onarım kaydı gerekiyor")
    if review.previous_order_id != payload.previous_order_id or schemas.to_utc(review.reviewed_at) != payload.repeat_review_version:
        raise HTTPException(status_code=409, detail="Önceki onarım bağlantısı değişti. Kalite ekranını yenileyin")
    previous = repeat_faults.previous_repair(db, order, review.previous_order_id)
    if previous is None:
        raise HTTPException(status_code=409, detail="Önceki onarım artık tamamlanmış bir onarım olarak kayıtlı değil")
    terms = db.get(models.RepairWarrantyTerms, previous.id)
    terms_revision = terms.revision if terms else 0
    if terms_revision != payload.terms_revision:
        raise HTTPException(status_code=409, detail="Önceki onarımın garanti koşulları değişti. Kalite ekranını yenileyin")
    decision = db.get(models.ReturnWarrantyDecision, order.id)
    revision = decision.revision if decision else 0
    if revision != payload.revision:
        raise HTTPException(status_code=409, detail="Garanti kararı değişti. Kalite ekranını yenileyin")
    if decision is not None and (decision.terms_revision, decision.status, decision.reason) == (
        terms_revision, payload.status, payload.reason,
    ):
        return decision
    if decision is None:
        decision = models.ReturnWarrantyDecision(work_order_id=order.id, previous_order_id=previous.id)
        db.add(decision)
    decision.status = payload.status
    decision.reason = payload.reason
    decision.decided_at = datetime.now(timezone.utc)
    decision.decided_by_name = request.state.user.full_name
    decision.terms_revision = terms_revision
    decision.revision = revision + 1
    auth.add_audit_event(
        db, owner_id, "work_order.return_warranty_decided", entity_type="work_order", entity_id=order.id,
        event_data={"status": decision.status, "reason": decision.reason, "previous_order_id": str(previous.id),
                    "terms_revision": terms_revision, "revision": decision.revision},
    )
    db.commit()
    return decision


@app.get(f"{settings.api_prefix}/quality/repeat-repairs/export.{{file_type}}")
def export_repeat_repair_quality(
    request: Request, file_type: Literal["pdf", "csv"], date_range: DateRange = Depends(read_date_range),
    recorded_dates: DateRange = Depends(read_reason_recorded_date_range),
    vehicle_id: uuid.UUID | None = None, reason: str = Query(default="", max_length=repeat_faults.REASON_SEARCH_LIMIT),
    reason_status: schemas.RepeatRepairReasonStatus | None = None,
    warranty_status: schemas.WarrantyStatusFilter | None = None,
    reviewer_id: uuid.UUID | None = None, language: schemas.Language = "tr", db: Session = Depends(get_db),
) -> Response:
    owner_id = request.state.owner_id
    vehicle_description = None
    vehicle_filename_code = None
    if vehicle_id is not None:
        vehicle = models.Vehicle
        selected = db.execute(select(vehicle.anonymous_code, vehicle.brand, vehicle.model).where(
            vehicle.id == vehicle_id, vehicle.owner_id == owner_id,
        )).one_or_none()
        vehicle_description = (
            f"{selected.anonymous_code} · {selected.brand} {selected.model}"
            if selected else quality_report.label("unknown_vehicle", language)
        )
        if selected is not None:
            vehicle_filename_code = quality_report.filename_component(selected.anonymous_code, vehicle_id)
    reason = reason.strip()
    selected_reviewer = None
    reviewer_filename_name = None
    if reviewer_id is not None:
        reviewers = repeat_faults.quality_reviewers(db, owner_id, reviewer_id)
        selected_reviewer = reviewers[0].name if reviewers else quality_report.label("unknown_reviewer", language)
        if reviewers:
            reviewer_filename_name = quality_report.filename_component(selected_reviewer, reviewer_id)
    data = repeat_faults.quality_export(
        db, owner_id, date_range, vehicle_id, reason, reviewer_id,
        recorded_dates=recorded_dates, reason_status=reason_status, warranty_status=warranty_status,
    )
    workshop = workshop_name(db, owner_id) if file_type == "pdf" else None
    db.rollback()
    filename = quality_report.export_filename(
        date_range, recorded_dates, reason_status, warranty_status=warranty_status, vehicle_filename_code=vehicle_filename_code,
        reviewer_filename_name=reviewer_filename_name, reason=reason,
    )
    if workshop is not None:
        return pdf_response(quality_report.render_pdf(
            data, date_range, vehicle_description, workshop, language,
            reason=reason, selected_reviewer=selected_reviewer, recorded_dates=recorded_dates,
            reason_status=reason_status, warranty_status=warranty_status,
        ), filename)
    return Response(
        quality_report.render_csv(
            data, date_range, vehicle_description, language,
            reason=reason, selected_reviewer=selected_reviewer, recorded_dates=recorded_dates,
            reason_status=reason_status, warranty_status=warranty_status,
        ),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}.csv"', "Cache-Control": "private, no-store"},
    )


@app.get(f"{settings.api_prefix}/vehicles/{{vehicle_id}}/repeat-faults", response_model=list[schemas.RepeatFaultCandidate])
def preview_repeat_faults(
    vehicle_id: uuid.UUID, request: Request, codes: list[str] = Query(max_length=50), db: Session = Depends(get_db),
) -> list[schemas.RepeatFaultCandidate]:
    ensure_owned_vehicle(vehicle_id, request.state.owner_id, db, require_active=True)
    try:
        normalized = {schemas.DtcCodeCreate(code=code).code for code in codes}
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Geçerli bir OBD-II kodu girin") from exc
    return repeat_faults.candidates(db, vehicle_id, normalized, datetime.now(timezone.utc))


@app.get(f"{settings.api_prefix}/work-orders/{{work_order_id}}/repeat-fault", response_model=schemas.RepeatFaultRead)
def get_repeat_fault(
    work_order_id: uuid.UUID, request: Request, db: Session = Depends(get_db),
) -> schemas.RepeatFaultRead:
    order = get_work_order_or_404(work_order_id, request.state.owner_id, db)
    review = db.get(models.RepeatFaultReview, order.id)
    return schemas.RepeatFaultRead(
        candidates=repeat_faults.candidates(db, order.vehicle_id, (item.code for item in order.dtc_codes), order.created_at),
        review=schemas.RepeatFaultReviewRead.model_validate(review) if review else None,
    )


@app.put(f"{settings.api_prefix}/work-orders/{{work_order_id}}/repeat-fault", response_model=schemas.RepeatFaultReviewRead)
def save_repeat_fault_review(
    work_order_id: uuid.UUID, payload: schemas.RepeatFaultReviewInput, request: Request, db: Session = Depends(get_db),
) -> models.RepeatFaultReview:
    owner_id = request.state.owner_id
    order = get_work_order_or_404(work_order_id, owner_id, db, lock_for_update=True)
    if order.status == "cancelled":
        raise HTTPException(status_code=409, detail="İptal edilen iş emrine tekrar arıza kararı eklenemez")

    review = db.get(models.RepeatFaultReview, order.id)
    reason = (payload.repeat_reason or "").strip() or None
    if reason is not None and payload.decision != "confirmed":
        raise HTTPException(status_code=422, detail="Tekrar nedeni yalnızca doğrulanmış tekrar arızaya eklenebilir")
    same_decision = review is not None and (
        review.previous_order_id == payload.previous_order_id and review.decision == payload.decision
    )
    if same_decision and ("repeat_reason" not in payload.model_fields_set or review.repeat_reason == reason):
        return review
    version = schemas.to_utc(review.reviewed_at) if review else None
    if payload.version != version:
        raise HTTPException(status_code=409, detail="Tekrar arıza kararı değişti. Güncel kaydı yükleyip tekrar deneyin")
    codes = {item.code for item in order.dtc_codes}
    if same_decision and reason is not None:
        matched_codes = review.matched_codes
    elif reason is not None:
        previous = repeat_faults.previous_repair(db, order, payload.previous_order_id)
        if previous is None:
            raise HTTPException(status_code=422, detail="Aynı aracın daha önce tamamlanmış bir onarımını seçin")
        matched_codes = sorted(codes.intersection(item.code for item in previous.dtc_codes))
    else:
        matches = repeat_faults.candidates(db, order.vehicle_id, codes, order.created_at, previous_order_id=payload.previous_order_id)
        if not matches:
            raise HTTPException(status_code=422, detail="Seçilen iş emri güncel tekrar arıza önerileri arasında bulunamadı")
        matched_codes = matches[0].matched_codes

    if review is None:
        review = models.RepeatFaultReview(work_order_id=order.id)
        db.add(review)
    elif not same_decision:
        db.execute(delete(models.ReturnWarrantyDecision).where(models.ReturnWarrantyDecision.work_order_id == order.id))
    review.previous_order_id = payload.previous_order_id
    review.decision = payload.decision
    review.matched_codes = matched_codes
    review.repeat_reason = reason
    review.reviewed_at = datetime.now(timezone.utc)
    review.reviewer_id = request.state.user.id
    auth.add_audit_event(
        db, owner_id, "work_order.repeat_fault_reviewed", entity_type="work_order", entity_id=order.id,
        event_data={
            "decision": review.decision, "previous_order_id": str(review.previous_order_id),
            "matched_codes": review.matched_codes, "repeat_reason_recorded": reason is not None,
        },
    )
    db.commit()
    return review


@app.get(f"{settings.api_prefix}/work-orders/{{work_order_id}}/review", response_model=schemas.WorkOrderReviewRead)
def get_work_order_review(
    work_order_id: uuid.UUID, request: Request, db: Session = Depends(get_db)
) -> schemas.WorkOrderReviewRead:
    get_work_order_or_404(work_order_id, request.state.owner_id, db)
    extraction = work_order_review.first_extraction(db, work_order_id)
    if extraction is None:
        return schemas.WorkOrderReviewRead(draft=None, revisions=[])
    revisions = db.scalars(work_order_review.revision_query(extraction.id)).all()
    return schemas.WorkOrderReviewRead(
        draft=work_order_review.draft_fields(extraction.extracted_json),
        revisions=[schemas.WorkOrderReviewRevision.model_validate(item) for item in revisions],
    )


@app.patch(f"{settings.api_prefix}/work-orders/{{work_order_id}}", response_model=schemas.WorkOrderRead)
def update_work_order(
    work_order_id: uuid.UUID,
    payload: schemas.WorkOrderUpdate,
    request: Request,
    db: Session = Depends(get_db),
) -> models.WorkOrder:
    enforce_work_order_role(request, payload)
    work_order = get_work_order_or_404(
        work_order_id, request.state.owner_id, db, lock_for_update=True
    )
    if payload.review_version is not None and payload.review_version != work_order.updated_at:
        raise HTTPException(status_code=409, detail="İş emri değişti. Güncel kaydı açıp tekrar deneyin")
    update_data = payload.model_dump(exclude_unset=True, exclude={"dtc_codes", "review_version"})

    if update_data.get("customer_complaint", "not-set") is None:
        raise HTTPException(status_code=422, detail="Müşteri şikâyeti boş bırakılamaz")
    if update_data.get("status", "not-set") is None:
        raise HTTPException(status_code=422, detail="İş emri durumu boş bırakılamaz")
    if update_data.get("approved_by_mechanic", "not-set") is None:
        raise HTTPException(status_code=422, detail="Usta onayı boş bırakılamaz")
    new_status = update_data.get("status", work_order.status)
    if new_status == "completed" and new_status != work_order.status:
        require_no_open_part_orders(db, work_order.id)
    if (request.state.role == "advisor" and work_order.status in {"repairing", "waiting_parts", "completed"}
            and new_status not in {work_order.status, "cancelled"}):
        raise HTTPException(status_code=403, detail="Devam eden onarımın durumunu yalnızca usta değiştirebilir")
    if work_order.delivered_at and new_status != work_order.status:
        raise HTTPException(status_code=409, detail="Teslim edilen iş emrinin durumu değiştirilemez")
    if work_order.status == "cancelled" and new_status != "cancelled":
        previous_estimate = work_order_estimate(work_order.id, db)
        if previous_estimate and previous_estimate.deposit and previous_estimate.deposit.refund:
            raise HTTPException(status_code=409, detail="Kapora iadesiyle iptal edilen iş emri yeniden açılamaz")
        if previous_estimate and previous_estimate.status == "approved":
            stock_allocation.reserve(db, previous_estimate)
    starts_work = new_status != work_order.status and new_status in {"repairing", "waiting_parts", "completed"}
    assigns_technician = (
        update_data.get("technician_id") is not None
        and update_data["technician_id"] != work_order.technician_id
    )
    if starts_work or assigns_technician:
        require_repair_clearance(work_order_estimate(work_order.id, db))
    if new_status == "cancelled" and new_status != work_order.status:
        record = work_order_estimate(work_order.id, db)
        if record and record.deposit is not None:
            raise HTTPException(status_code=409, detail="Kapora tahsil edilmiş iş emri iptal edilemez")
        stock_allocation.release(db, select(models.Estimate.id).where(models.Estimate.work_order_id == work_order.id))
    if "technician_id" in update_data and update_data["technician_id"] is not None:
        get_technician_or_404(
            update_data["technician_id"], request.state.owner_id, db, require_active=True
        )

    previous_status = work_order.status
    previous_customer_status = customer_portal.order_status(work_order)
    previous_review = work_order_review.order_fields(work_order)
    for field, value in update_data.items():
        setattr(work_order, field, value)

    if work_order.status != previous_status:
        changed_at = datetime.now(timezone.utc)
        if work_order.repair_timer_since and work_order.status != "repairing":
            repair_timer.move(db, work_order, changed_at, "finish" if work_order.status == "completed" else "stop")
        if work_order.status == "completed":
            work_order.completed_at = changed_at
        elif previous_status == "completed":
            work_order.completed_at = None
            work_order.repair_delay_reason = None
        customer_portal.notify_service_status_change(db, work_order, previous_customer_status)
        if "completed" in {previous_status, work_order.status}:
            customer_portal.sync_pickup_notification(db, work_order)

    if payload.dtc_codes is not None:
        work_order.dtc_codes = [
            models.DtcCode(
                code=item.code,
                description=item.description or services.dtc_description(item.code),
            )
            for item in payload.dtc_codes
        ]

    technical_fields_changed = work_order_review.order_fields(work_order) != previous_review
    if technical_fields_changed and payload.approved_by_mechanic is None:
        work_order.approved_by_mechanic = False
    if technical_fields_changed or payload.approved_by_mechanic is not None:
        extraction = work_order_review.first_extraction(db, work_order.id)
        if extraction is None and payload.approved_by_mechanic is True and technical_fields_changed:
            extraction = work_order_review.capture_manual_draft(db, work_order, previous_review)
        if extraction is not None:
            if payload.approved_by_mechanic is True:
                work_order_review.record_approval(db, work_order, extraction, request.state.user.id)
            else:
                extraction.confirmed = False
        work_order.updated_at = datetime.now(timezone.utc)

    work_order.search_text = services.build_search_text_from_order(work_order)
    services.refresh_work_order_embedding(work_order)
    auth.add_audit_event(
        db,
        request.state.owner_id,
        "work_order.updated",
        entity_type="work_order",
        entity_id=work_order.id,
        event_data={"fields": sorted(payload.model_fields_set)},
    )
    db.commit()
    return get_work_order_or_404(work_order_id, request.state.owner_id, db)


@app.put(
    f"{settings.api_prefix}/work-orders/{{work_order_id}}/customer-progress",
    response_model=schemas.WorkOrderRead,
)
def update_customer_progress(
    work_order_id: uuid.UUID,
    payload: schemas.CustomerProgressUpdate,
    request: Request,
    db: Session = Depends(get_db),
) -> models.WorkOrder:
    owner_id = request.state.owner_id
    order = get_work_order_or_404(work_order_id, owner_id, db, lock_for_update=True)
    if order.delivered_at or order.status == "cancelled":
        raise HTTPException(status_code=409, detail="Teslim veya iptal sonrası müşteri bilgilendirmesi düzenlenemez")

    changes = {
        "expected_delivery_on": payload.expected_delivery_on,
        "customer_update_note": (payload.customer_update_note or "").strip() or None,
    }
    if "expected_delivery_time" in payload.model_fields_set or payload.expected_delivery_on != order.expected_delivery_on:
        changes["expected_delivery_time"] = payload.expected_delivery_time
    if "delivery_delay_reason" in payload.model_fields_set:
        changes["delivery_delay_reason"] = (payload.delivery_delay_reason or "").strip() or None
    for field in ("customer_show_delivery_date", "customer_show_delivery_time", "customer_show_note"):
        if field in payload.model_fields_set:
            changes[field] = getattr(payload, field)
    if not changes.get("customer_show_delivery_date", order.customer_show_delivery_date):
        changes["customer_show_delivery_time"] = False
    changes = {field: value for field, value in changes.items() if getattr(order, field) != value}
    if not changes:
        return order
    version = schemas.to_utc(order.customer_updated_at) if order.customer_updated_at else None
    if payload.version != version:
        raise HTTPException(status_code=409, detail="Bilgilendirme değişti. Güncel kaydı yükleyip tekrar deneyin")
    delivery_date_changed = "expected_delivery_on" in changes and payload.expected_delivery_on is not None
    if delivery_date_changed and payload.expected_delivery_on < scheduling.workshop_today():
        raise HTTPException(status_code=422, detail="Tahmini teslim tarihi geçmişte olamaz")
    if payload.expected_delivery_on is not None:
        latest = latest_part_arrival(db, order.id)
        if latest and payload.expected_delivery_on < latest:
            raise HTTPException(status_code=422, detail="Teslim tarihi beklenen son parçanın gelişinden önce olamaz")
    if ("expected_delivery_time" in changes or delivery_date_changed) and payload.expected_delivery_time is not None and scheduling.delivery_state(
        payload.expected_delivery_on, payload.expected_delivery_time, datetime.now(scheduling.WORKSHOP_TIMEZONE),
    ) == "overdue":
        raise HTTPException(status_code=422, detail="Planlanan teslim saati geçmişte olamaz")

    previous_update = visible_customer_update(order)
    for field, value in changes.items():
        setattr(order, field, value)
    if {"expected_delivery_on", "expected_delivery_time"} & changes.keys():
        order.delivery_plan_revision += 1
        if not order.has_had_delivery_plan and order.expected_delivery_on is not None:
            order.initial_delivery_on = order.expected_delivery_on
            order.initial_delivery_time = order.expected_delivery_time
            order.has_had_delivery_plan = True
    order.customer_updated_at = datetime.now(timezone.utc)
    current_update = visible_customer_update(order)
    if current_update != previous_update:
        order.customer_visible_updated_at = order.customer_updated_at
    if current_update[:2] != previous_update[:2]:
        customer_portal.notify_delivery_plan_change(
            db, order, shared=current_update[0] is not None, changed_at=order.customer_updated_at,
        )
    auth.add_audit_event(
        db, owner_id, "work_order.customer_progress_updated",
        entity_type="work_order", entity_id=order.id, event_data={"fields": sorted(changes)},
    )
    db.commit()
    return get_work_order_or_404(work_order_id, owner_id, db)


@app.patch(f"{settings.api_prefix}/work-orders/{{work_order_id}}/repair-delay", response_model=schemas.WorkOrderRead)
def update_repair_delay(
    work_order_id: uuid.UUID, payload: schemas.RepairDelayUpdate, request: Request, db: Session = Depends(get_db),
) -> models.WorkOrder:
    owner_id = request.state.owner_id
    order = get_work_order_or_404(work_order_id, owner_id, db, lock_for_update=True)
    if order.status != "completed" or order.completed_at is None:
        raise HTTPException(status_code=409, detail="Gecikme nedeni için önce onarımı tamamlayın")
    if payload.completed_at != schemas.to_utc(order.completed_at):
        raise HTTPException(status_code=409, detail="Onarım bitişi değişti. Panoyu yenileyip tekrar deneyin")
    reason = (payload.reason or "").strip() or None
    if reason == order.repair_delay_reason:
        return order
    if payload.previous_reason != order.repair_delay_reason:
        raise HTTPException(status_code=409, detail="Gecikme nedeni değişti. Panoyu yenileyip tekrar deneyin")
    if reason is not None and order.repair_delay_reason is None:
        delays = (
            scheduling.delivery_plan_variance(order.completed_at, order.initial_delivery_on, order.initial_delivery_time),
            scheduling.delivery_plan_variance(order.completed_at, order.expected_delivery_on, order.expected_delivery_time),
        )
        if not any(delay is not None and delay > 0 for delay in delays):
            raise HTTPException(status_code=409, detail="Bu iş emrinde hesaplanabilir onarım gecikmesi yok")
    order.repair_delay_reason = reason
    auth.add_audit_event(
        db, owner_id, "work_order.repair_delay_updated", entity_type="work_order", entity_id=order.id,
    )
    db.commit()
    return order


@app.get(
    f"{settings.api_prefix}/work-orders/{{work_order_id}}/customer-phone", response_model=schemas.WorkOrderCustomerPhone,
)
def get_work_order_customer_phone(work_order_id: uuid.UUID, request: Request, response: Response, db: Session = Depends(get_db)):
    order = get_work_order_or_404(work_order_id, request.state.owner_id, db)
    response.headers["Cache-Control"] = "private, no-store"
    return schemas.WorkOrderCustomerPhone(customer_phone=order.customer_phone)


@app.get(f"{settings.api_prefix}/work-orders/{{work_order_id}}/customer-email", response_model=schemas.WorkOrderCustomerEmail)
def get_work_order_customer_email(work_order_id: uuid.UUID, request: Request, response: Response, db: Session = Depends(get_db)):
    order = get_work_order_or_404(work_order_id, request.state.owner_id, db)
    response.headers["Cache-Control"] = "private, no-store"
    return schemas.WorkOrderCustomerEmail(customer_email=order.customer_email)


@app.patch(f"{settings.api_prefix}/work-orders/{{work_order_id}}/customer-email", response_model=schemas.WorkOrderCustomerEmail)
def update_work_order_customer_email(
    work_order_id: uuid.UUID, payload: schemas.WorkOrderCustomerEmailUpdate, request: Request, response: Response,
    db: Session = Depends(get_db),
):
    owner_id = request.state.owner_id
    order = get_work_order_or_404(work_order_id, owner_id, db, lock_for_update=True)
    if payload.customer_email != order.customer_email:
        if payload.previous_email != order.customer_email:
            raise HTTPException(status_code=409, detail="Müşteri e-postası değişti. Güncel kaydı yeniden yükleyin")
        order.customer_email = payload.customer_email
        if order.status == "completed" and not order.delivered_at:
            customer_portal.sync_pickup_notification(db, order)
        auth.add_audit_event(db, owner_id, "work_order.customer_email_updated", entity_type="work_order", entity_id=order.id)
        db.commit()
    response.headers["Cache-Control"] = "private, no-store"
    return schemas.WorkOrderCustomerEmail(customer_email=order.customer_email)


@app.patch(
    f"{settings.api_prefix}/work-orders/{{work_order_id}}/customer-phone", response_model=schemas.WorkOrderCustomerPhone,
)
def update_work_order_customer_phone(
    work_order_id: uuid.UUID, payload: schemas.WorkOrderCustomerPhoneUpdate, request: Request, response: Response,
    db: Session = Depends(get_db),
):
    owner_id = request.state.owner_id
    order = get_work_order_or_404(work_order_id, owner_id, db, lock_for_update=True)
    response.headers["Cache-Control"] = "private, no-store"
    if payload.customer_phone != order.customer_phone:
        if payload.previous_phone != order.customer_phone:
            raise HTTPException(status_code=409, detail="Müşteri telefonu değişti. Güncel numarayı yeniden yükleyin")
        order.customer_phone = payload.customer_phone
        auth.add_audit_event(
            db, owner_id, "work_order.customer_phone_updated", entity_type="work_order", entity_id=order.id,
        )
        db.commit()
    return schemas.WorkOrderCustomerPhone(customer_phone=payload.customer_phone)


@app.get(f"{settings.api_prefix}/work-orders/{{work_order_id}}/delivery-share", response_model=schemas.DeliveryDelayShare)
def get_delivery_delay_share(work_order_id: uuid.UUID, request: Request, response: Response, db: Session = Depends(get_db)):
    order = get_work_order_or_404(work_order_id, request.state.owner_id, db)
    if not order.delivery_delay_reason or order.delivered_at or order.status == "cancelled":
        raise HTTPException(status_code=409, detail="Paylaşılabilir bir teslim gecikmesi kaydı yok")
    latest = latest_part_arrival(db, order.id)
    if latest and (order.expected_delivery_on is None or order.expected_delivery_on < latest):
        raise HTTPException(status_code=409, detail="Paylaşmadan önce teslim planını parça geliş tarihine göre güncelleyin")
    response.headers["Cache-Control"] = "private, no-store"
    return schemas.DeliveryDelayShare(
        **customer_delivery_update(order).model_dump(), tracking_url=customer_tracking.create_url(order.id),
        whatsapp_recipient=order.customer_phone[1:] if order.customer_phone else None,
    )


def customer_notification_events(owner_id: uuid.UUID, order_id: uuid.UUID):
    event = models.AuditEvent
    return select(event).where(
        event.user_id == owner_id, event.entity_type == "work_order", event.entity_id == order_id,
        event.event_type == CUSTOMER_NOTIFICATION_EVENT,
    )


def customer_notification_read(event: models.AuditEvent) -> schemas.CustomerNotificationRead:
    return schemas.CustomerNotificationRead(
        id=event.id, actor_name=event.event_data["actor_name"], notified_at=event.created_at,
    )


@app.get(
    f"{settings.api_prefix}/work-orders/{{work_order_id}}/customer-notifications",
    response_model=list[schemas.CustomerNotificationRead],
)
def list_work_order_customer_notifications(
    work_order_id: uuid.UUID, request: Request, response: Response, db: Session = Depends(get_db),
):
    owner_id = request.state.owner_id
    get_work_order_or_404(work_order_id, owner_id, db)
    response.headers["Cache-Control"] = "private, no-store"
    events = db.scalars(customer_notification_events(owner_id, work_order_id).order_by(
        models.AuditEvent.created_at.desc(), models.AuditEvent.id.desc(),
    ))
    return [customer_notification_read(event) for event in events]


@app.post(
    f"{settings.api_prefix}/work-orders/{{work_order_id}}/customer-notifications",
    response_model=schemas.CustomerNotificationRead, status_code=201,
)
def record_work_order_customer_notification(
    work_order_id: uuid.UUID, payload: schemas.CustomerNotificationCreate, request: Request, response: Response,
    db: Session = Depends(get_db),
):
    owner_id = request.state.owner_id
    order = get_work_order_or_404(work_order_id, owner_id, db, lock_for_update=True)
    if not order.delivery_delay_reason:
        raise HTTPException(status_code=409, detail="Bu iş emrinde teslim gecikmesi kaydı yok")
    response.headers["Cache-Control"] = "private, no-store"
    events = customer_notification_events(owner_id, order.id)
    # Retries for the same confirmation reuse its original actor and timestamp.
    request_match = models.AuditEvent.event_data["request_id"].as_string() == str(payload.request_id)
    if event := db.scalar(events.where(request_match)):
        return customer_notification_read(event)
    if payload.delivery_plan_revision is not None and payload.delivery_plan_revision != order.delivery_plan_revision:
        raise HTTPException(status_code=409, detail="Teslim planı değişti. Güncel planı kontrol edip tekrar bildirin")
    auth.add_audit_event(
        db, owner_id, CUSTOMER_NOTIFICATION_EVENT,
        entity_type="work_order", entity_id=order.id,
        event_data={
            "request_id": str(payload.request_id), "actor_name": request.state.user.full_name,
            "delivery_plan_revision": order.delivery_plan_revision,
        },
        created_at=datetime.now(timezone.utc),
    )
    db.commit()
    return customer_notification_read(db.scalars(events.where(request_match)).one())


def tracking_order_or_404(work_order_id: uuid.UUID, token: str | None, db: Session, request: Request) -> models.WorkOrder:
    if token is None:
        return customer_portal.portal_order(db, request, work_order_id)
    if not customer_tracking.accepts_token(work_order_id, token):
        raise HTTPException(status_code=404, detail="Takip bağlantısı geçersiz veya süresi dolmuş")
    order = db.get(models.WorkOrder, work_order_id)
    if order is None:
        raise HTTPException(status_code=404, detail="Takip bağlantısı geçersiz veya süresi dolmuş")
    return order


@app.post(f"{settings.api_prefix}/public/service-tracking/{{work_order_id}}/details", response_model=schemas.PublicWorkOrderTracking)
def public_work_order_tracking(work_order_id: uuid.UUID, payload: schemas.EstimatePublicAccess, request: Request, db: Session = Depends(get_db)):
    order = tracking_order_or_404(work_order_id, payload.token, db, request)
    delivered = customer_handover(order)
    pickup = None
    if order.status == "completed" and not order.delivered_at and db.scalar(select(models.WorkOrder.id).where(
        models.WorkOrder.id == order.id, finance.pickup_ready_condition(),
    )):
        pickup = schemas.CustomerPickupDetails(
            work_order_code=vehicle_history_pdf.order_code(order.id),
            vehicle_description=f"{order.vehicle.brand} {order.vehicle.model}",
        )
    workshop_name = db.scalar(
        select(models.User.workshop_name).join(models.Vehicle, models.Vehicle.owner_id == models.User.id)
        .where(models.Vehicle.id == order.vehicle_id)
    ) or "Akıllı Oto Servis"
    return schemas.PublicWorkOrderTracking(
        workshop_name=workshop_name, service_progress=service_tracking_progress(order, closed=order.status == "cancelled"),
        pickup=pickup, handover=delivered, photos=photo_list(db, order.id, shared_only=True) if delivered else [],
    )


def enforce_work_order_role(request: Request, payload: schemas.WorkOrderCreate | schemas.WorkOrderUpdate) -> None:
    role = request.state.role
    if role == "owner":
        return
    fields = payload.model_fields_set
    if role == "mechanic":
        if isinstance(payload, schemas.WorkOrderCreate) and payload.customer_email is not None:
            raise HTTPException(status_code=403, detail="Müşteri e-postası için danışman veya işletme sahibi gerekir")
        if isinstance(payload, schemas.WorkOrderCreate) and payload.customer_phone is not None:
            raise HTTPException(status_code=403, detail="Müşteri telefonu için danışman veya işletme sahibi gerekir")
        if isinstance(payload, schemas.WorkOrderCreate) and payload.planned_delivery_minutes is not None:
            raise HTTPException(status_code=403, detail="Teslim planı için danışman veya işletme sahibi gerekir")
        if "technician_id" in fields or payload.status == "cancelled":
            raise HTTPException(status_code=403, detail="Usta ataması ve iptal için danışman veya işletme sahibi gerekir")
    elif isinstance(payload, schemas.WorkOrderUpdate) and fields & {"mileage", "symptoms", "dtc_codes", "voice_transcript"}:
        raise HTTPException(status_code=403, detail="Teknik alanları açılıştan sonra usta veya işletme sahibi düzenleyebilir")
    elif fields & {"diagnosis", "actions", "result", "approved_by_mechanic", "actual_labor_hours", "review_version"}:
        raise HTTPException(status_code=403, detail="Teknik sonuç ve usta onayı için usta veya işletme sahibi gerekir")
    elif payload.status in {"repairing", "waiting_parts", "completed"}:
        raise HTTPException(status_code=403, detail="Onarım durumunu yalnızca usta veya işletme sahibi güncelleyebilir")


def read_photo(photo: models.WorkOrderPhoto, label: str | None = None) -> schemas.InternalWorkOrderPhotoRead:
    return schemas.InternalWorkOrderPhotoRead(
        id=photo.id, stage=photo.stage, caption=photo.caption, created_at=photo.created_at,
        inspection_item_id=photo.inspection_item_id, inspection_item_label=label,
        shared_with_customer=photo.shared_with_customer,
    )


def photo_list(db: Session, work_order_id: uuid.UUID, *, shared_only: bool = False):
    query = (
        select(models.WorkOrderPhoto, models.InspectionItem.label)
        .outerjoin(models.InspectionItem, models.InspectionItem.id == models.WorkOrderPhoto.inspection_item_id)
        .where(models.WorkOrderPhoto.work_order_id == work_order_id)
        .order_by(models.WorkOrderPhoto.created_at, models.WorkOrderPhoto.id)
    )
    if shared_only:
        query = query.where(models.WorkOrderPhoto.shared_with_customer.is_(True))
    return [read_photo(photo, label) for photo, label in db.execute(query)]


def find_photo(db: Session, work_order_id: uuid.UUID, photo_id: uuid.UUID, *, shared_only: bool = False):
    query = select(models.WorkOrderPhoto).where(
        models.WorkOrderPhoto.work_order_id == work_order_id, models.WorkOrderPhoto.id == photo_id,
    )
    if shared_only:
        query = query.where(models.WorkOrderPhoto.shared_with_customer.is_(True))
    photo = db.scalar(query)
    if photo is None:
        raise HTTPException(status_code=404, detail="Fotoğraf bulunamadı")
    return photo


def image_response(photo: models.WorkOrderPhoto) -> Response:
    return Response(photo.image, media_type="image/jpeg", headers={
        "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
    })


@app.get(f"{settings.api_prefix}/work-orders/{{work_order_id}}/photos", response_model=list[schemas.InternalWorkOrderPhotoRead])
def list_work_order_photos(work_order_id: uuid.UUID, request: Request, db: Session = Depends(get_db)):
    get_work_order_or_404(work_order_id, request.state.owner_id, db)
    return photo_list(db, work_order_id)


@app.post(
    f"{settings.api_prefix}/work-orders/{{work_order_id}}/photos",
    response_model=schemas.InternalWorkOrderPhotoRead, status_code=201,
)
def upload_work_order_photo(
    work_order_id: uuid.UUID, request: Request, image: UploadFile = File(...),
    stage: str = Form(...), caption: str | None = Form(None, max_length=240),
    inspection_item_id: uuid.UUID | None = Form(None), client_photo_id: uuid.UUID | None = Form(None),
    db: Session = Depends(get_db),
):
    owner_id = request.state.owner_id
    get_work_order_or_404(work_order_id, owner_id, db, lock_for_update=True)
    if stage not in {"before", "after"}:
        raise HTTPException(status_code=422, detail="Fotoğraf için önce veya sonra seçin")
    existing = db.get(models.WorkOrderPhoto, client_photo_id) if client_photo_id else None
    count = db.scalar(select(func.count()).select_from(models.WorkOrderPhoto).where(
        models.WorkOrderPhoto.work_order_id == work_order_id
    ))
    if existing is None and count >= photo_processing.MAX_PHOTOS:
        raise HTTPException(status_code=409, detail="Bir iş emrine en fazla 12 fotoğraf eklenebilir")
    label = None
    if inspection_item_id:
        label = db.scalar(select(models.InspectionItem.label).join(models.InspectionItem.report).where(
            models.InspectionItem.id == inspection_item_id, models.InspectionReport.work_order_id == work_order_id,
            models.InspectionReport.owner_id == owner_id,
        ))
        if label is None:
            raise HTTPException(status_code=422, detail="Bu kontrol maddesi iş emrine ait değil")
    try:
        content = photo_processing.normalize_photo(image.file.read(photo_processing.MAX_BYTES + 1))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    finally:
        image.file.close()
    caption = (caption or "").strip() or None

    def replay(photo: models.WorkOrderPhoto) -> schemas.InternalWorkOrderPhotoRead:
        if (photo.work_order_id, photo.stage, photo.caption, photo.inspection_item_id, photo.image) != (
            work_order_id, stage, caption, inspection_item_id, content,
        ):
            raise HTTPException(status_code=409, detail="Fotoğraf kimliği başka bir yüklemede kullanılmış")
        return read_photo(photo, label)

    if existing is not None:
        return replay(existing)
    photo = models.WorkOrderPhoto(
        id=client_photo_id, work_order_id=work_order_id, stage=stage, caption=caption, image=content,
        uploader_id=request.state.user.id, inspection_item_id=inspection_item_id, shared_with_customer=False,
    )
    db.add(photo)
    try:
        db.flush()
        auth.add_audit_event(db, owner_id, "photo.uploaded", entity_type="work_order_photo", entity_id=photo.id)
        db.commit()
    except IntegrityError:
        db.rollback()
        if client_photo_id and (existing := db.get(models.WorkOrderPhoto, client_photo_id)) is not None:
            return replay(existing)
        raise
    return read_photo(photo, label)


@app.get(f"{settings.api_prefix}/work-orders/{{work_order_id}}/photos/{{photo_id}}")
def get_work_order_photo(work_order_id: uuid.UUID, photo_id: uuid.UUID, request: Request, db: Session = Depends(get_db)):
    get_work_order_or_404(work_order_id, request.state.owner_id, db)
    return image_response(find_photo(db, work_order_id, photo_id))


@app.patch(f"{settings.api_prefix}/work-orders/{{work_order_id}}/photos/{{photo_id}}", status_code=204)
def set_work_order_photo_visibility(
    work_order_id: uuid.UUID, photo_id: uuid.UUID, payload: schemas.PhotoVisibilityUpdate,
    request: Request, db: Session = Depends(get_db),
):
    owner_id = request.state.owner_id
    get_work_order_or_404(work_order_id, owner_id, db, lock_for_update=True)
    photo = find_photo(db, work_order_id, photo_id)
    if photo.shared_with_customer != payload.shared_with_customer:
        photo.shared_with_customer = payload.shared_with_customer
        auth.add_audit_event(db, owner_id, "photo.visibility_updated", entity_type="work_order_photo",
                             entity_id=photo.id, event_data={"shared": photo.shared_with_customer})
        db.commit()
    return Response(status_code=204)


@app.delete(f"{settings.api_prefix}/work-orders/{{work_order_id}}/photos/{{photo_id}}", status_code=204)
def delete_work_order_photo(work_order_id: uuid.UUID, photo_id: uuid.UUID, request: Request, db: Session = Depends(get_db)):
    owner_id = request.state.owner_id
    get_work_order_or_404(work_order_id, owner_id, db, lock_for_update=True)
    db.delete(find_photo(db, work_order_id, photo_id))
    auth.add_audit_event(db, owner_id, "photo.deleted", entity_type="work_order_photo", entity_id=photo_id)
    db.commit()
    return Response(status_code=204)


@app.post(
    f"{settings.api_prefix}/public/estimates/{{estimate_id}}/photos",
    response_model=list[schemas.WorkOrderPhotoRead],
)
def list_public_work_order_photos(estimate_id: uuid.UUID, payload: schemas.EstimatePublicAccess, request: Request, db: Session = Depends(get_db)):
    record = public_estimate_or_404(estimate_id, payload.token, db, request)
    if estimate_display_status(record) not in {"sent", "approved", "converted"}:
        return []
    return photo_list(db, record.work_order_id, shared_only=True)


@app.post(f"{settings.api_prefix}/public/estimates/{{estimate_id}}/photos/{{photo_id}}")
def get_public_work_order_photo(
    estimate_id: uuid.UUID, photo_id: uuid.UUID, payload: schemas.EstimatePublicAccess, request: Request, db: Session = Depends(get_db),
):
    record = public_estimate_or_404(estimate_id, payload.token, db, request)
    if estimate_display_status(record) not in {"sent", "approved", "converted"}:
        raise HTTPException(status_code=404, detail="Fotoğraf bulunamadı")
    return image_response(find_photo(db, record.work_order_id, photo_id, shared_only=True))


@app.post(f"{settings.api_prefix}/public/service-tracking/{{work_order_id}}/photos/{{photo_id}}")
def get_tracking_photo(
    work_order_id: uuid.UUID, photo_id: uuid.UUID, payload: schemas.EstimatePublicAccess, request: Request, db: Session = Depends(get_db),
):
    order = tracking_order_or_404(work_order_id, payload.token, db, request)
    if not customer_handover(order):
        raise HTTPException(status_code=404, detail="Fotoğraf bulunamadı")
    return image_response(find_photo(db, order.id, photo_id, shared_only=True))


def customer_handover(order: models.WorkOrder) -> schemas.CustomerHandover | None:
    if order.delivered_at is None or order.status == "cancelled":
        return None
    details = schemas.HandoverDetails.model_validate(order.handover_details or {})
    return schemas.CustomerHandover(
        **details.model_dump(),
        work_order_code=vehicle_history_pdf.order_code(order.id),
        vehicle_description=f"{order.vehicle.brand} {order.vehicle.model}",
        delivered_at=order.delivered_at,
    )


def handover_receipt(order: models.WorkOrder, db: Session, language: schemas.Language) -> Response:
    receipt = customer_handover(order)
    if receipt is None:
        raise HTTPException(status_code=409, detail="Teslim fişi, araç teslim edildikten sonra hazırlanır")
    name = workshop_name(db, order.vehicle.owner_id)
    return pdf_response(handover_pdf.render(receipt, name, language), f"{receipt.work_order_code}-teslim")


@app.get(f"{settings.api_prefix}/work-orders/{{work_order_id}}/handover/pdf")
def download_handover_receipt(
    work_order_id: uuid.UUID, request: Request, language: schemas.Language = "tr", db: Session = Depends(get_db),
) -> Response:
    return handover_receipt(get_work_order_or_404(work_order_id, request.state.owner_id, db), db, language)


@app.post(f"{settings.api_prefix}/public/service-tracking/{{work_order_id}}/handover/pdf")
def download_tracking_receipt(
    work_order_id: uuid.UUID, payload: schemas.EstimatePublicAccess, request: Request, language: schemas.Language = "tr",
    db: Session = Depends(get_db),
) -> Response:
    order = tracking_order_or_404(work_order_id, payload.token, db, request)
    return handover_receipt(order, db, language)


@app.post(f"{settings.api_prefix}/public/estimates/{{estimate_id}}/handover/pdf")
def download_estimate_handover_receipt(
    estimate_id: uuid.UUID, payload: schemas.EstimatePublicAccess, request: Request, language: schemas.Language = "tr",
    db: Session = Depends(get_db),
) -> Response:
    record = public_estimate_or_404(estimate_id, payload.token, db, request)
    if estimate_display_status(record) != "converted":
        raise HTTPException(status_code=404, detail="Teslim fişi bulunamadı")
    return handover_receipt(record.work_order, db, language)


@app.get(f"{settings.api_prefix}/work-orders/{{work_order_id}}/handover/tracking-link")
def handover_tracking_link(work_order_id: uuid.UUID, request: Request, db: Session = Depends(get_db)) -> dict[str, str]:
    order = get_work_order_or_404(work_order_id, request.state.owner_id, db)
    if customer_handover(order) is None:
        raise HTTPException(status_code=409, detail="Takip bağlantısını paylaşmadan önce araç teslimini kaydedin")
    return {"tracking_url": customer_tracking.create_url(order.id)}


def handover_state(
    order: models.WorkOrder, invoice: models.Invoice | None, balance: Decimal | None, pending_extra: bool,
) -> schemas.HandoverState:
    if order.delivered_at:
        return "delivered"
    if order.status != "completed":
        return "await_repair"
    if invoice is None or invoice.status == "cancelled":
        return "await_invoice"
    if pending_extra:
        return "await_extra_approval"
    if balance is not None and balance > 0:
        return "await_balance"
    return "ready_for_pickup"


@app.get(f"{settings.api_prefix}/work-orders/{{work_order_id}}/handover", response_model=schemas.WorkOrderHandoverRead)
def get_work_order_handover(
    work_order_id: uuid.UUID, request: Request, db: Session = Depends(get_db),
) -> schemas.WorkOrderHandoverRead:
    owner_id = request.state.owner_id
    order = get_work_order_or_404(work_order_id, owner_id, db)
    invoice = db.scalar(select(models.Invoice).options(selectinload(models.Invoice.payments)).where(
        models.Invoice.work_order_id == order.id, models.Invoice.owner_id == owner_id,
    ))
    balance = finance.balance_due(invoice) if invoice and invoice.status != "cancelled" else None
    pending_extra = bool(invoice and db.scalar(select(finance.invoice_pending_extra(invoice.id))))
    has_estimate = db.scalar(select(select(models.Estimate.id).where(
        models.Estimate.work_order_id == order.id, models.Estimate.owner_id == owner_id,
    ).exists()))
    return schemas.WorkOrderHandoverRead(
        work_order_id=order.id,
        vehicle_code=order.vehicle.anonymous_code,
        vehicle_description=f"{order.vehicle.brand} {order.vehicle.model}",
        state=handover_state(order, invoice, balance, pending_extra),
        invoice_id=invoice.id if invoice and invoice.status != "cancelled" else None,
        has_estimate=bool(has_estimate),
        balance_due=balance,
        currency=invoice.currency if balance is not None and invoice else None,
        actions=order.actions,
        delivered_at=order.delivered_at,
        delivered_by_name=order.delivered_by_name,
        photos=photo_list(db, order.id),
        inspection=inspection_read(order.inspection) if order.inspection else None,
        customer_handover=customer_handover(order),
    )


@app.post(f"{settings.api_prefix}/work-orders/{{work_order_id}}/deliver", response_model=schemas.WorkOrderRead)
def deliver_work_order(
    work_order_id: uuid.UUID,
    request: Request,
    payload: schemas.HandoverDetails | None = None,
    db: Session = Depends(get_db),
) -> models.WorkOrder:
    user_id = request.state.owner_id
    order = get_work_order_or_404(work_order_id, user_id, db, lock_for_update=True)
    if order.delivered_at:
        return order
    if order.status != "completed":
        raise HTTPException(status_code=409, detail="Teslimden önce onarımı tamamlayın")
    invoice_id = db.scalar(select(models.Invoice.id).where(models.Invoice.work_order_id == order.id))
    if invoice_id is None:
        raise HTTPException(status_code=409, detail="Teslimden önce faturayı oluşturun")
    invoice = get_invoice_or_404(invoice_id, user_id, db, lock_for_update=True)
    require_no_pending_extra(db, invoice.id)
    if invoice.status == "cancelled" or finance.balance_due(invoice) > 0:
        raise HTTPException(status_code=409, detail="Kalan fatura bakiyesi ödenmeden araç teslim edilemez")
    if payload is not None:
        order.handover_details = payload.model_dump(mode="json")
    delivered_at = datetime.now(timezone.utc)
    actor = request.state.user
    previous_status = customer_portal.order_status(order)
    order.delivered_at = delivered_at
    order.delivered_by_id = actor.id
    order.delivered_by_name = actor.full_name
    customer_portal.notify_service_status_change(db, order, previous_status)
    customer_portal.sync_pickup_notification(db, order)
    auth.add_audit_event(
        db, user_id, "work_order.delivered", entity_type="work_order", entity_id=order.id, created_at=delivered_at,
    )
    db.commit()
    return get_work_order_or_404(work_order_id, user_id, db)


@app.post(
    f"{settings.api_prefix}/inventory/parts",
    response_model=schemas.InventoryPartRead,
    status_code=status.HTTP_201_CREATED,
)
def create_inventory_part(
    payload: schemas.InventoryPartCreate,
    request: Request,
    db: Session = Depends(get_db),
) -> models.InventoryPart:
    data = payload.model_dump(exclude={"initial_quantity"})
    part = models.InventoryPart(
        owner_id=request.state.owner_id,
        stock_quantity=inventory.quantity(payload.initial_quantity),
        **data,
    )
    db.add(part)
    try:
        db.flush()
        if part.stock_quantity > Decimal("0"):
            db.add(
                models.StockMovement(
                    part_id=part.id,
                    created_by_id=request.state.user.id,
                    movement_type="initial",
                    quantity_delta=part.stock_quantity,
                    balance_after=part.stock_quantity,
                    notes="İlk stok",
                )
            )
        auth.add_audit_event(
            db,
            request.state.owner_id,
            "inventory.part_created",
            entity_type="inventory_part",
            entity_id=part.id,
            event_data={"sku": part.sku, "initial_quantity": str(part.stock_quantity)},
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Bu stok kodu zaten kullanılıyor") from exc
    db.refresh(part)
    return part


@app.get(
    f"{settings.api_prefix}/inventory/parts",
    response_model=list[schemas.InventoryPartRead],
)
def list_inventory_parts(
    request: Request,
    db: Session = Depends(get_db),
) -> list[models.InventoryPart]:
    query = (
        select(models.InventoryPart)
        .where(models.InventoryPart.owner_id == request.state.owner_id)
        .order_by(models.InventoryPart.active.desc(), models.InventoryPart.name)
    )
    return list(db.scalars(query).all())


@app.get(
    f"{settings.api_prefix}/inventory/parts/{{part_id}}/reservations",
    response_model=list[schemas.StockReservationRead],
)
def list_stock_reservations(
    part_id: uuid.UUID, request: Request, response: Response, db: Session = Depends(get_db),
) -> list[schemas.StockReservationRead]:
    owner_id = request.state.owner_id
    get_inventory_part_or_404(part_id, owner_id, db)
    response.headers["Cache-Control"] = "private, no-store"
    return stock_allocation.list_for_part(db, part_id, owner_id)


@app.patch(
    f"{settings.api_prefix}/inventory/parts/{{part_id}}",
    response_model=schemas.InventoryPartRead,
)
def update_inventory_part(
    part_id: uuid.UUID,
    payload: schemas.InventoryPartUpdate,
    request: Request,
    db: Session = Depends(get_db),
) -> models.InventoryPart:
    part = get_inventory_part_or_404(part_id, request.state.owner_id, db, lock_for_update=True)
    update_data = payload.model_dump(exclude_unset=True)
    required_fields = {
        "sku", "name", "unit", "low_stock_threshold", "purchase_price", "sale_price", "active"
    }
    if any(field in update_data and update_data[field] is None for field in required_fields):
        raise HTTPException(status_code=422, detail="Zorunlu parça alanları boş bırakılamaz")
    reserved = stock_allocation.reserved_amounts(db, [part.id]).get(part.id, Decimal("0"))
    changes_stock_identity = update_data.get("active") is False or update_data.get("unit", part.unit) != part.unit
    if changes_stock_identity and db.scalar(select(select(models.PartOrder.id).where(
        models.PartOrder.part_id == part.id, models.PartOrder.status == "ordered",
    ).exists())):
        raise HTTPException(status_code=409, detail="Açık parça siparişi bulunan stok kartı pasife alınamaz ve birimi değiştirilemez")
    if reserved and changes_stock_identity:
        raise HTTPException(status_code=409, detail="Parça için ayrılan stok varken kart pasife alınamaz veya birimi değiştirilemez")
    for field, value in update_data.items():
        setattr(part, field, value)
    try:
        auth.add_audit_event(
            db,
            request.state.owner_id,
            "inventory.part_updated",
            entity_type="inventory_part",
            entity_id=part.id,
            event_data={"fields": sorted(payload.model_fields_set)},
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Bu stok kodu zaten kullanılıyor") from exc
    db.refresh(part)
    return part


@app.post(
    f"{settings.api_prefix}/inventory/parts/{{part_id}}/movements",
    response_model=schemas.InventoryPartRead,
    status_code=status.HTTP_201_CREATED,
)
def record_stock_movement(
    part_id: uuid.UUID,
    payload: schemas.StockMovementCreate,
    request: Request,
    db: Session = Depends(get_db),
) -> models.InventoryPart:
    part = get_inventory_part_or_404(
        part_id,
        request.state.owner_id,
        db,
        lock_for_update=True,
    )
    reserved = stock_allocation.reserved_amounts(db, [part.id]).get(part.id, Decimal("0"))
    available = part.stock_quantity - reserved
    if payload.movement_type == "stock_out" and payload.quantity > available:
        raise HTTPException(status_code=409, detail=f"Yetersiz stok. Kullanılabilir miktar: {available} {part.unit}")
    try:
        delta, balance = inventory.apply_movement(
            part.stock_quantity,
            payload.movement_type,
            payload.quantity,
        )
    except inventory.InsufficientStockError as exc:
        raise HTTPException(
            status_code=409,
            detail=f"Yetersiz stok. Mevcut miktar: {part.stock_quantity} {part.unit}",
        ) from exc
    part.stock_quantity = balance
    movement = models.StockMovement(
        part_id=part.id,
        created_by_id=request.state.user.id,
        movement_type=payload.movement_type,
        quantity_delta=delta,
        balance_after=balance,
        reference_type="manual",
        notes=payload.notes.strip() if payload.notes else None,
    )
    db.add(movement)
    auth.add_audit_event(
        db,
        request.state.owner_id,
        "inventory.stock_moved",
        entity_type="inventory_part",
        entity_id=part.id,
        event_data={
            "movement_type": payload.movement_type,
            "quantity_delta": str(delta),
            "balance_after": str(balance),
        },
    )
    db.commit()
    db.refresh(part)
    return part


def stock_history_filters(
    part_id: uuid.UUID | None = None,
    movement_type: schemas.StockMovementFilterType | None = None,
    work_order_id: uuid.UUID | None = None,
    date_range: DateRange = Depends(read_date_range),
) -> stock_history.StockHistoryFilter:
    return stock_history.StockHistoryFilter(part_id, date_range, movement_type, work_order_id)


@app.get(f"{settings.api_prefix}/inventory/movements", response_model=list[schemas.StockMovementRead])
def list_stock_movements(
    request: Request, response: Response,
    filters: stock_history.StockHistoryFilter = Depends(stock_history_filters),
    db: Session = Depends(get_db),
) -> list[schemas.StockMovementRead]:
    response.headers["Cache-Control"] = "private, no-store"
    return stock_history.read_page(db, request.state.owner_id, filters, offset=0, limit=100).items


@app.get(f"{settings.api_prefix}/inventory/movements/page", response_model=schemas.StockMovementPage)
def list_stock_movement_page(
    request: Request, response: Response,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=12, ge=1, le=100),
    filters: stock_history.StockHistoryFilter = Depends(stock_history_filters),
    db: Session = Depends(get_db),
) -> schemas.StockMovementPage:
    response.headers["Cache-Control"] = "private, no-store"
    return stock_history.read_page(db, request.state.owner_id, filters, offset, limit)


@app.get(f"{settings.api_prefix}/inventory/movements/export.csv")
def export_stock_movements(
    request: Request, filters: stock_history.StockHistoryFilter = Depends(stock_history_filters),
) -> StreamingResponse:
    owner_id = request.state.owner_id

    def rows():
        with SessionLocal() as db:
            yield from stock_history.export_csv(db, owner_id, filters)

    return StreamingResponse(
        rows(), media_type="text/csv",
        headers={
            "Content-Disposition": 'attachment; filename="stok-hareketleri.csv"',
            "Cache-Control": "private, no-store",
        },
    )


@app.get(f"{settings.api_prefix}/inventory/movements/export.pdf")
def download_stock_movements_pdf(
    request: Request, language: schemas.Language = "tr",
    filters: stock_history.StockHistoryFilter = Depends(stock_history_filters),
    db: Session = Depends(get_db),
) -> Response:
    owner_id = request.state.owner_id
    workshop = workshop_name(db, owner_id)
    part = None
    if filters.part_id is not None:
        part = db.execute(select(models.InventoryPart.sku, models.InventoryPart.name).where(
            models.InventoryPart.id == filters.part_id, models.InventoryPart.owner_id == owner_id,
        )).one_or_none()
    part_description = f"{part.name} ({part.sku})" if part is not None else None
    movements = stock_history.read_all(db, owner_id, filters)
    db.rollback()
    content = stock_history_pdf.render(movements, filters, workshop, part_description, language)
    return pdf_response(content, "stok-hareketleri")


@app.get(
    f"{settings.api_prefix}/inventory/summary",
    response_model=schemas.InventorySummary,
)
def inventory_summary(
    request: Request,
    db: Session = Depends(get_db),
) -> schemas.InventorySummary:
    parts = list(
        db.scalars(
            select(models.InventoryPart).where(
                models.InventoryPart.owner_id == request.state.owner_id,
                models.InventoryPart.active.is_(True),
            )
        ).all()
    )
    cost_value, sale_value = inventory.inventory_values(parts)
    return schemas.InventorySummary(
        total_parts=len(parts),
        low_stock_parts=sum(part.is_low_stock for part in parts),
        out_of_stock_parts=sum(part.available_quantity == Decimal("0") for part in parts),
        inventory_cost_value=cost_value,
        inventory_sale_value=sale_value,
    )


@app.post(
    f"{settings.api_prefix}/work-orders/{{work_order_id}}/invoice",
    response_model=schemas.InvoiceRead,
    status_code=status.HTTP_201_CREATED,
)
def create_invoice(
    work_order_id: uuid.UUID,
    payload: schemas.InvoiceCreate,
    request: Request,
    db: Session = Depends(get_db),
) -> schemas.InvoiceRead:
    work_order = get_work_order_or_404(work_order_id, request.state.owner_id, db, lock_for_update=True)
    source_estimate = work_order_estimate(work_order_id, db)
    if source_estimate is not None:
        raise HTTPException(status_code=409, detail="Bu iş emri için faturayı Teklifler ekranından oluşturun")
    invoice, stock_part_count = build_invoice_record(
        work_order=work_order,
        payload=payload,
        user_id=request.state.owner_id,
        db=db,
    )
    try:
        if work_order.status == "completed":
            customer_portal.sync_pickup_notification(db, work_order)
        else:
            db.flush()
        auth.add_audit_event(
            db,
            request.state.owner_id,
            "invoice.created",
            entity_type="invoice",
            entity_id=invoice.id,
            event_data={
                "invoice_number": invoice.invoice_number,
                "total": str(invoice.total_amount),
                "stock_part_count": stock_part_count,
            },
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Bu iş emri için zaten fatura oluşturulmuş") from exc
    return finance.to_read(get_invoice_or_404(invoice.id, request.state.owner_id, db))


@app.get(f"{settings.api_prefix}/invoices", response_model=list[schemas.InvoiceRead])
def list_invoices(request: Request, db: Session = Depends(get_db)) -> list[schemas.InvoiceRead]:
    query = (
        select(models.Invoice)
        .options(
            selectinload(models.Invoice.line_items),
            selectinload(models.Invoice.payments),
        )
        .where(models.Invoice.owner_id == request.state.owner_id)
        .order_by(models.Invoice.created_at.desc())
    )
    return [finance.to_read(invoice) for invoice in db.scalars(query).unique().all()]


@app.get(f"{settings.api_prefix}/invoices/{{invoice_id}}", response_model=schemas.InvoiceRead)
def get_invoice(
    invoice_id: uuid.UUID,
    request: Request,
    db: Session = Depends(get_db),
) -> schemas.InvoiceRead:
    return finance.to_read(get_invoice_or_404(invoice_id, request.state.owner_id, db))


def pdf_response(content: bytes, name: str) -> Response:
    return Response(
        content=content,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{name}.pdf"', "Cache-Control": "private, no-store"},
    )


def workshop_name(db: Session, owner_id: uuid.UUID) -> str:
    return db.scalar(select(models.User.workshop_name).where(models.User.id == owner_id)) or "Akıllı Oto Servis"


def document_context(db: Session, owner_id: uuid.UUID, vehicle: models.Vehicle) -> tuple[str, str]:
    description = f"{vehicle.anonymous_code} · {vehicle.brand} {vehicle.model}"
    if vehicle.model_year:
        description += f" ({vehicle.model_year})"
    return workshop_name(db, owner_id), description


@app.get(f"{settings.api_prefix}/invoices/{{invoice_id}}/pdf")
def download_invoice_pdf(
    invoice_id: uuid.UUID,
    request: Request,
    language: Literal["tr", "en"] = "tr",
    db: Session = Depends(get_db),
) -> Response:
    owner_id = request.state.owner_id
    invoice = get_invoice_or_404(invoice_id, owner_id, db, lock_for_update=True)
    return render_invoice_pdf(invoice, language, db)


@app.get(f"{customer_portal.router.prefix}/invoices/{{invoice_id}}/pdf")
def download_customer_invoice_pdf(
    invoice_id: uuid.UUID,
    language: schemas.Language = "tr",
    account: models.CustomerAccount = Depends(customer_portal.require_customer),
    db: Session = Depends(get_db),
) -> Response:
    invoice = customer_portal.customer_invoice_or_404(db, account, invoice_id)
    return render_invoice_pdf(invoice, language, db)


def render_invoice_pdf(invoice: models.Invoice, language: schemas.Language, db: Session) -> Response:
    data = finance.to_read(invoice)
    workshop, vehicle = document_context(db, invoice.owner_id, invoice.work_order.vehicle)
    db.rollback()
    return pdf_response(financial_pdf.invoice(data, workshop, vehicle, language), data.invoice_number)


def lock_invoice_for_payment(invoice_id: uuid.UUID, owner_id: uuid.UUID, db: Session) -> models.Invoice:
    order, invoice = models.WorkOrder, models.Invoice
    work_order_id = db.scalar(select(order.id).join(invoice, invoice.work_order_id == order.id).where(
        invoice.id == invoice_id, invoice.owner_id == owner_id,
    ).with_for_update(of=order))
    if work_order_id is None:
        raise HTTPException(status_code=404, detail="Fatura bulunamadı")
    return get_invoice_or_404(invoice_id, owner_id, db, lock_for_update=True)


def apply_invoice_payment(db: Session, invoice: models.Invoice, payment: models.Payment) -> None:
    invoice.payments.append(payment)
    finance.update_status(invoice)
    if invoice.work_order.customer_email is not None:
        payment.customer_notification = models.CustomerInvoicePaymentNotification(
            recipient_email=invoice.work_order.customer_email,
            balance_due=finance.balance_due(invoice),
            recorded_at=datetime.now(timezone.utc),
        )
    if invoice.work_order.status == "completed":
        customer_portal.sync_pickup_notification(db, invoice.work_order)


@app.post(
    f"{settings.api_prefix}/invoices/{{invoice_id}}/payments",
    response_model=schemas.InvoiceRead,
    status_code=status.HTTP_201_CREATED,
)
def record_payment(
    invoice_id: uuid.UUID,
    payload: schemas.PaymentCreate,
    request: Request,
    db: Session = Depends(get_db),
) -> schemas.InvoiceRead:
    invoice = lock_invoice_for_payment(invoice_id, request.state.owner_id, db)
    if invoice.status == "cancelled":
        raise HTTPException(status_code=409, detail="İptal edilmiş faturaya ödeme eklenemez")
    require_no_pending_extra(db, invoice.id)
    remaining = finance.balance_due(invoice)
    amount = finance.money(payload.amount)
    if amount > remaining:
        raise HTTPException(
            status_code=409,
            detail=f"Ödeme kalan {remaining} TRY tutarını aşamaz",
        )

    payment = models.Payment(
        invoice_id=invoice.id,
        created_by_id=request.state.user.id,
        amount=amount,
        method=payload.method,
        reference=payload.reference.strip() if payload.reference else None,
        notes=payload.notes.strip() if payload.notes else None,
    )
    apply_invoice_payment(db, invoice, payment)
    db.flush()
    auth.add_audit_event(
        db,
        request.state.owner_id,
        "payment.recorded",
        entity_type="payment",
        entity_id=payment.id,
        event_data={
            "invoice_number": invoice.invoice_number,
            "amount": str(amount),
            "method": payload.method,
        },
    )
    db.commit()
    return finance.to_read(get_invoice_or_404(invoice.id, request.state.owner_id, db))


def require_test_card_payments() -> None:
    if not settings.test_card_payments_enabled:
        raise HTTPException(status_code=404, detail="Çevrimiçi kart ödemesi kullanılamıyor")


@app.post(
    f"{settings.api_prefix}/invoices/{{invoice_id}}/card-payment/start",
    dependencies=[Depends(require_test_card_payments)],
    response_model=schemas.CardPaymentStartResponse,
    status_code=status.HTTP_201_CREATED,
)
def start_test_card_payment(
    invoice_id: uuid.UUID,
    payload: schemas.CardPaymentStart,
    request: Request,
    db: Session = Depends(get_db),
) -> schemas.CardPaymentStartResponse:
    invoice = get_invoice_or_404(
        invoice_id,
        request.state.owner_id,
        db,
        lock_for_update=True,
    )
    if invoice.status == "cancelled":
        raise HTTPException(status_code=409, detail="İptal edilmiş fatura ödenemez")
    require_no_pending_extra(db, invoice.id)
    amount = finance.money(payload.amount)
    remaining = finance.balance_due(invoice)
    if amount > remaining:
        raise HTTPException(
            status_code=409,
            detail=f"Kart ödemesi kalan {remaining} TRY tutarını aşamaz",
        )

    raw_token, hashed_token = test_bank.create_token()
    challenge = models.CardPaymentChallenge(
        owner_id=request.state.owner_id,
        invoice_id=invoice.id,
        token_hash=hashed_token,
        amount=amount,
        card_last4=payload.card_last4,
        expires_at=datetime.now(timezone.utc)
        + timedelta(minutes=settings.test_3d_expiry_minutes),
    )
    db.add(challenge)
    db.flush()
    auth.add_audit_event(
        db,
        request.state.owner_id,
        "card_payment.challenge_started",
        entity_type="card_payment_challenge",
        entity_id=challenge.id,
        event_data={
            "invoice_number": invoice.invoice_number,
            "amount": str(amount),
            "card_last4": payload.card_last4,
        },
    )
    db.commit()
    db.refresh(challenge)
    return schemas.CardPaymentStartResponse(
        challenge_id=challenge.id,
        redirect_url=(
            f"/test-bank/3d?challenge_id={challenge.id}#token={raw_token}"
        ),
        expires_at=challenge.expires_at,
    )


@app.post(
    f"{settings.api_prefix}/card-payment/challenges/{{challenge_id}}/details",
    dependencies=[Depends(require_test_card_payments)],
    response_model=schemas.CardChallengeRead,
)
def test_card_challenge_details(
    challenge_id: uuid.UUID,
    payload: schemas.CardChallengeAccess,
    request: Request,
    db: Session = Depends(get_db),
) -> schemas.CardChallengeRead:
    challenge = get_card_challenge_or_404(
        challenge_id,
        payload.token,
        request.state.owner_id,
        db,
    )
    if challenge.status == "pending" and test_bank.is_expired(challenge.expires_at):
        challenge.status = "expired"
        db.commit()
    return schemas.CardChallengeRead(
        challenge_id=challenge.id,
        invoice_id=challenge.invoice_id,
        invoice_number=challenge.invoice.invoice_number,
        amount=challenge.amount,
        currency=challenge.invoice.currency,
        card_last4=challenge.card_last4,
        status=challenge.status,
        expires_at=challenge.expires_at,
        attempts_remaining=max(settings.test_3d_max_attempts - challenge.attempts, 0),
    )


@app.post(
    f"{settings.api_prefix}/card-payment/challenges/{{challenge_id}}/verify",
    dependencies=[Depends(require_test_card_payments)],
    response_model=schemas.CardChallengeVerifyResponse,
)
def verify_test_card_challenge(
    challenge_id: uuid.UUID,
    payload: schemas.CardChallengeVerify,
    request: Request,
    db: Session = Depends(get_db),
) -> schemas.CardChallengeVerifyResponse:
    challenge = get_card_challenge_or_404(
        challenge_id,
        payload.token,
        request.state.owner_id,
        db,
        lock_for_update=True,
    )
    attempts_remaining = max(settings.test_3d_max_attempts - challenge.attempts, 0)
    if challenge.status == "succeeded":
        return schemas.CardChallengeVerifyResponse(
            status="succeeded",
            message="Ödeme daha önce başarıyla tamamlandı",
            attempts_remaining=attempts_remaining,
            redirect_url=f"/finance?payment=success&invoice={challenge.invoice_id}",
        )
    if challenge.status in {"failed", "expired"}:
        return schemas.CardChallengeVerifyResponse(
            status=challenge.status,
            message=(
                "3D Secure işleminin süresi doldu"
                if challenge.status == "expired"
                else "3D Secure işlemi başarısız oldu"
            ),
            attempts_remaining=attempts_remaining,
        )
    if test_bank.is_expired(challenge.expires_at):
        challenge.status = "expired"
        db.commit()
        return schemas.CardChallengeVerifyResponse(
            status="expired",
            message="3D Secure işleminin süresi doldu",
            attempts_remaining=0,
        )

    if payload.code != settings.test_3d_secure_code:
        challenge.attempts += 1
        attempts_remaining = max(settings.test_3d_max_attempts - challenge.attempts, 0)
        if attempts_remaining == 0:
            challenge.status = "failed"
            auth.add_audit_event(
                db,
                request.state.owner_id,
                "card_payment.challenge_failed",
                entity_type="card_payment_challenge",
                entity_id=challenge.id,
                event_data={"invoice_number": challenge.invoice.invoice_number},
            )
        db.commit()
        return schemas.CardChallengeVerifyResponse(
            status=challenge.status,
            message=(
                "Doğrulama kodu hatalı; işlem başarısız oldu"
                if challenge.status == "failed"
                else "Doğrulama kodu hatalı"
            ),
            attempts_remaining=attempts_remaining,
        )

    invoice = lock_invoice_for_payment(challenge.invoice_id, request.state.owner_id, db)
    require_no_pending_extra(db, invoice.id)
    remaining = finance.balance_due(invoice)
    if invoice.status == "cancelled" or challenge.amount > remaining:
        challenge.status = "failed"
        db.commit()
        return schemas.CardChallengeVerifyResponse(
            status="failed",
            message="Fatura bakiyesi değiştiği için ödeme tamamlanamadı",
            attempts_remaining=attempts_remaining,
        )

    payment = models.Payment(
        invoice_id=invoice.id,
        created_by_id=request.state.user.id,
        amount=challenge.amount,
        method="test_card",
        reference=f"3DS-{challenge.id.hex[:10].upper()}",
        notes="Yerel test bankası 3D Secure simülasyonu",
    )
    apply_invoice_payment(db, invoice, payment)
    challenge.status = "succeeded"
    challenge.completed_at = datetime.now(timezone.utc)
    db.flush()
    auth.add_audit_event(
        db,
        request.state.owner_id,
        "card_payment.succeeded",
        entity_type="payment",
        entity_id=payment.id,
        event_data={
            "invoice_number": invoice.invoice_number,
            "amount": str(challenge.amount),
            "method": "test_card",
            "card_last4": challenge.card_last4,
        },
    )
    db.commit()
    return schemas.CardChallengeVerifyResponse(
        status="succeeded",
        message="Test kart ödemesi başarıyla tamamlandı",
        attempts_remaining=attempts_remaining,
        redirect_url=f"/finance?payment=success&invoice={invoice.id}",
    )


@app.get(f"{settings.api_prefix}/finance/summary", response_model=schemas.FinanceSummary)
def finance_summary(request: Request, db: Session = Depends(get_db)) -> schemas.FinanceSummary:
    invoices = list(
        db.scalars(
            select(models.Invoice)
            .options(selectinload(models.Invoice.payments))
            .where(models.Invoice.owner_id == request.state.owner_id)
        ).unique().all()
    )
    active_invoices = [invoice for invoice in invoices if invoice.status != "cancelled"]
    invoiced_total = finance.money(
        sum((invoice.total_amount for invoice in active_invoices), Decimal("0"))
    )
    collected_total = finance.money(
        sum((finance.paid_amount(invoice) for invoice in active_invoices), Decimal("0"))
    )
    unapplied_deposits = db.scalar(
        select(func.coalesce(func.sum(models.Payment.amount), 0))
        .join(models.Estimate, models.Estimate.id == models.Payment.estimate_id)
        .outerjoin(models.DepositRefund, models.DepositRefund.payment_id == models.Payment.id)
        .where(
            models.Estimate.owner_id == request.state.owner_id, models.Payment.invoice_id.is_(None),
            models.DepositRefund.id.is_(None),
        )
    )
    today = date.today()
    return schemas.FinanceSummary(
        invoiced_total=invoiced_total,
        collected_total=finance.money(collected_total + unapplied_deposits),
        outstanding_total=finance.money(invoiced_total - collected_total),
        total_invoices=len(active_invoices),
        paid_invoices=sum(invoice.status == "paid" for invoice in active_invoices),
        partially_paid_invoices=sum(
            invoice.status == "partially_paid" for invoice in active_invoices
        ),
        overdue_invoices=sum(
            invoice.due_date is not None
            and invoice.due_date < today
            and finance.balance_due(invoice) > Decimal("0")
            for invoice in active_invoices
        ),
    )


def collections_day(day: date | None = None) -> date:
    today = scheduling.workshop_today()
    if day is not None and (day.year < 1900 or day > today):
        raise HTTPException(status_code=422, detail="Gün sonu için geçerli bir tarih seçin")
    return day or today


@app.get(f"{settings.api_prefix}/finance/daily-collections", response_model=schemas.DailyCollections)
def get_daily_collections(
    request: Request, day: date = Depends(collections_day), db: Session = Depends(get_db),
) -> schemas.DailyCollections:
    owner_id = request.state.owner_id
    movements = finance.daily_movements(db, owner_id, day)
    balances = finance.open_balances(db, owner_id)
    count = db.get(models.DailyCashCount, (owner_id, day))
    return schemas.DailyCollections(
        day=day, totals=finance.movement_totals(movements),
        by_method={
            method: finance.movement_totals(item for item in movements if item.method == method)
            for method in ("cash", "bank_transfer", "card_pos", "other")
        },
        movements=movements, open_balances=balances,
        outstanding_total=finance.money(sum((item.amount for item in balances), Decimal("0"))),
        cash_count=finance.cash_count_read(count) if count else None,
    )


@app.put(f"{settings.api_prefix}/finance/daily-collections/cash-count", response_model=schemas.DailyCashCountRead)
def save_daily_cash_count(
    payload: schemas.DailyCashCountSave, request: Request, day: date = Depends(collections_day),
    db: Session = Depends(get_db),
) -> schemas.DailyCashCountRead:
    owner_id = request.state.owner_id
    note = (payload.note or "").strip() or None
    # Serialize first saves too, when there is no cash count row to lock.
    db.scalar(select(models.User.id).where(models.User.id == owner_id).with_for_update())
    count = db.get(models.DailyCashCount, (owner_id, day))
    movements = finance.daily_movements(db, owner_id, day)
    net_cash = finance.movement_totals(item for item in movements if item.method == "cash").net
    if payload.observed_net_cash != net_cash:
        raise HTTPException(status_code=409, detail="Nakit hareketleri değişti. Kasa sayımından önce raporu yenileyin")
    if count and (
        count.opening_cash, count.counted_cash, count.net_cash, count.note
    ) == (payload.opening_cash, payload.counted_cash, net_cash, note):
        return finance.cash_count_read(count)
    current_version = schemas.to_utc(count.updated_at) if count else None
    if payload.version != current_version:
        raise HTTPException(status_code=409, detail="Kasa sayımı değişti. Kaydetmeden önce güncel kaydı açın")
    if count is None:
        count = models.DailyCashCount(owner_id=owner_id, day=day)
        db.add(count)
    count.opening_cash = payload.opening_cash
    count.counted_cash = payload.counted_cash
    count.net_cash = net_cash
    count.note = note
    count.updated_at = datetime.now(timezone.utc)
    auth.add_audit_event(db, owner_id, "finance.cash_count_saved", event_data={"day": day.isoformat()})
    db.commit()
    return finance.cash_count_read(count)


@app.get(f"{settings.api_prefix}/dashboard/summary", response_model=schemas.DashboardSummary)
def dashboard_summary(request: Request, db: Session = Depends(get_db)) -> schemas.DashboardSummary:
    user_id = request.state.owner_id
    total_vehicles = (
        db.scalar(
            select(func.count())
            .select_from(models.Vehicle)
            .where(models.Vehicle.owner_id == user_id)
        )
        or 0
    )
    status_rows = db.execute(
        select(models.WorkOrder.status, func.count())
        .join(models.WorkOrder.vehicle)
        .where(models.Vehicle.owner_id == user_id)
        .group_by(models.WorkOrder.status)
    ).all()
    status_counts = {status_name: count for status_name, count in status_rows}
    total_work_orders = sum(status_counts.values())
    completed_work_orders = status_counts.get("completed", 0)
    open_work_orders = total_work_orders - completed_work_orders - status_counts.get("cancelled", 0)
    approved_cases = (
        db.scalar(
            select(func.count())
            .select_from(models.WorkOrder)
            .join(models.WorkOrder.vehicle)
            .where(
                models.Vehicle.owner_id == user_id,
                models.WorkOrder.approved_by_mechanic.is_(True),
            )
        )
        or 0
    )
    recent_query = (
        select(models.WorkOrder)
        .join(models.WorkOrder.vehicle)
        .options(selectinload(models.WorkOrder.dtc_codes))
        .where(models.Vehicle.owner_id == user_id)
        .order_by(models.WorkOrder.created_at.desc())
        .limit(6)
    )
    recent_work_orders = list(db.scalars(recent_query).unique().all())

    return schemas.DashboardSummary(
        total_vehicles=total_vehicles,
        total_work_orders=total_work_orders,
        open_work_orders=open_work_orders,
        completed_work_orders=completed_work_orders,
        approved_cases=approved_cases,
        status_counts=status_counts,
        recent_work_orders=[schemas.WorkOrderRead.model_validate(item) for item in recent_work_orders],
    )


@app.get(f"{settings.api_prefix}/analytics/overview", response_model=schemas.AnalyticsOverview)
def analytics_overview(
    request: Request,
    days: int = Query(default=30, ge=7, le=90),
    db: Session = Depends(get_db),
) -> schemas.AnalyticsOverview:
    return analytics.build_overview(db, request.state.owner_id, days)


@app.post(f"{settings.api_prefix}/ai/extract-preview", response_model=schemas.ExtractionPreview)
def preview_extraction(payload: schemas.ExtractionRequest) -> schemas.ExtractionPreview:
    return services.extract_preview(payload.text)


@app.get(f"{settings.api_prefix}/ai/status", response_model=schemas.AIRuntimeStatus)
def ai_runtime_status() -> schemas.AIRuntimeStatus:
    return schemas.AIRuntimeStatus.model_validate(ml.runtime_status())


@app.post(f"{settings.api_prefix}/audio/transcribe", response_model=schemas.TranscriptionResponse)
async def transcribe_audio(
    request: Request,
    audio: UploadFile = File(...),
    retain_audio: bool = Form(default=False),
) -> schemas.TranscriptionResponse:
    content_type = (audio.content_type or "").split(";", maxsplit=1)[0].lower()
    suffix_by_type = {
        "audio/webm": ".webm",
        "audio/wav": ".wav",
        "audio/x-wav": ".wav",
        "audio/mpeg": ".mp3",
        "audio/mp4": ".m4a",
        "audio/ogg": ".ogg",
        "audio/flac": ".flac",
    }
    if content_type not in suffix_by_type:
        raise HTTPException(
            status_code=415,
            detail="Desteklenen ses türleri: WebM, WAV, MP3, M4A, OGG ve FLAC",
        )

    storage = Path(settings.audio_storage_path)
    storage.mkdir(parents=True, exist_ok=True)
    target = storage / f"{uuid.uuid4().hex}{suffix_by_type[content_type]}"
    max_bytes = settings.max_audio_size_mb * 1024 * 1024
    total_size = 0

    try:
        with target.open("wb") as output:
            while chunk := await audio.read(1024 * 1024):
                total_size += len(chunk)
                if total_size > max_bytes:
                    raise HTTPException(
                        status_code=413,
                        detail=f"Ses kaydı en fazla {settings.max_audio_size_mb} MB olabilir",
                    )
                output.write(chunk)

        result = await run_in_threadpool(ml.transcribe_audio, target)
        if not result.text:
            raise HTTPException(status_code=422, detail="Ses kaydında konuşma algılanamadı")
        recording_id = uuid.uuid4()
        candidates = []
        for item in obd.unresolved_codes(result.text, isolated=True):
            audio_range = None
            if times := result.obd_audio_ranges.get(item.start):
                start, end = times
                end = min(end, result.duration_seconds)
                if end > start:
                    audio_range = schemas.TranscriptionAudioRange(start_seconds=start, end_seconds=end)
            fragment = result.text[item.start:item.end]
            candidates.append(schemas.TranscriptionObdCandidate(
                start=item.start, fragment=fragment, suffix=item.suffix, audio_range=audio_range,
                confirmation_token=speech_evaluation.obd_confirmation_token(
                    request.state.owner_id, recording_id, item.start, fragment, item.suffix,
                ),
            ))
        return schemas.TranscriptionResponse(
            recording_id=recording_id,
            transcript=result.text,
            language=result.language,
            language_probability=result.language_probability,
            duration_seconds=result.duration_seconds,
            provider=result.provider,
            audio_retained=retain_audio,
            obd_candidates=candidates,
        )
    except ml.TranscriptionUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    finally:
        await audio.close()
        if not retain_audio:
            target.unlink(missing_ok=True)


def read_obd_correction_filters(
    recording_id: uuid.UUID | None = None,
    confirmed_code: str | None = Query(default=None, max_length=32),
    date_range: DateRange = Depends(read_date_range),
) -> speech_evaluation.ObdCorrectionFilters:
    code = confirmed_code.strip().upper() if confirmed_code else None
    if code and not obd.CANONICAL_CODE.fullmatch(code):
        raise HTTPException(status_code=422, detail="P0299 biçiminde geçerli bir OBD kodu girin")
    return speech_evaluation.ObdCorrectionFilters(recording_id, date_range, code)


@app.get(f"{settings.api_prefix}/speech-evaluations/obd-corrections", response_model=list[schemas.SpeechObdCorrectionRead])
def list_speech_obd_corrections(
    request: Request, db: Session = Depends(get_db),
    filters: speech_evaluation.ObdCorrectionFilters = Depends(read_obd_correction_filters),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
):
    query = filters.query(request.state.owner_id)
    return db.scalars(query.offset(offset).limit(limit)).all()


@app.get(f"{settings.api_prefix}/speech-evaluations/obd-corrections/export.csv")
def export_speech_obd_corrections(
    request: Request, db: Session = Depends(get_db),
    filters: speech_evaluation.ObdCorrectionFilters = Depends(read_obd_correction_filters),
) -> StreamingResponse:
    return StreamingResponse(
        speech_evaluation.obd_corrections_csv(db, request.state.owner_id, filters),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="obd-duzeltmeleri.csv"',
            "Cache-Control": "private, no-store",
        },
    )


@app.post(f"{settings.api_prefix}/speech-evaluations/obd-corrections", response_model=schemas.SpeechObdCorrectionRead)
def save_speech_obd_correction(
    payload: schemas.SpeechObdCorrectionCreate, request: Request, db: Session = Depends(get_db),
):
    owner_id = request.state.owner_id
    expected_token = speech_evaluation.obd_confirmation_token(
        owner_id, payload.recording_id, payload.candidate_start, payload.original_fragment, payload.original_suffix,
    )
    if not hmac.compare_digest(payload.confirmation_token, expected_token):
        raise HTTPException(status_code=404, detail="Ses kaydındaki OBD adayı bulunamadı")

    values = payload.model_dump(exclude={"confirmation_token"})
    correction = models.SpeechObdCorrection(owner_id=owner_id, **values)
    db.add(correction)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        model = models.SpeechObdCorrection
        correction = db.scalar(select(model).where(
            model.owner_id == owner_id, model.recording_id == payload.recording_id,
            model.candidate_start == payload.candidate_start,
        ))
        if correction is None:
            raise
        if any(getattr(correction, field) != value for field, value in values.items()):
            raise HTTPException(status_code=409, detail="Bu aday için başka bir OBD kodu zaten onaylandı")
    db.refresh(correction)
    return correction


@app.get(f"{settings.api_prefix}/speech-evaluations", response_model=list[schemas.SpeechEvaluationRead])
def list_speech_evaluations(request: Request, db: Session = Depends(get_db)):
    entries = db.scalars(
        select(models.SpeechEvaluation)
        .where(models.SpeechEvaluation.owner_id == request.state.owner_id)
        .order_by(models.SpeechEvaluation.created_at.desc(), models.SpeechEvaluation.id.desc())
    ).all()
    results = []
    for entry in entries:
        result = schemas.SpeechEvaluationRead.model_validate(entry)
        result.metrics.reference_mileage = services.extract_mileage(entry.reference)
        result.metrics.extracted_mileage = services.extract_mileage(entry.transcript)
        if "matched_symptoms" not in entry.metrics:
            for key, value in speech_evaluation.compare_symptoms(entry.reference, entry.transcript).items():
                setattr(result.metrics, key, value)
        results.append(result)
    return results


@app.post(
    f"{settings.api_prefix}/speech-evaluations",
    response_model=schemas.SpeechEvaluationRead,
    status_code=status.HTTP_201_CREATED,
)
def save_speech_evaluation(
    payload: schemas.SpeechEvaluationCreate, request: Request, db: Session = Depends(get_db)
):
    try:
        metrics = speech_evaluation.measure(payload.reference, payload.transcript)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if not payload.sample_label.strip():
        raise HTTPException(status_code=422, detail="Örnek adı boş olamaz")
    corrected_fields = None
    values = payload.model_dump()
    values["sample_label"] = payload.sample_label.strip()
    if payload.work_order_id:
        order = get_work_order_or_404(payload.work_order_id, request.state.owner_id, db)
        draft = work_order_review.first_extraction(db, order.id)
        revision = db.scalar(work_order_review.revision_query(draft.id).limit(1)) if draft else None
        if not order.approved_by_mechanic or revision is None:
            raise HTTPException(status_code=409, detail="İş emrinde kayıtlı bir usta onayı bulunmalı")
        if draft.raw_text.strip() != payload.transcript.strip():
            raise HTTPException(status_code=422, detail="İş emrinin ilk taslağı bu otomatik metinle eşleşmiyor")
        before = work_order_review.draft_fields(draft.extracted_json).model_dump()
        corrected_fields = [field for field, value in before.items() if value != revision.verified_fields.get(field)]
        values["provider"] = "saved-transcript"
    entry = models.SpeechEvaluation(
        **values, owner_id=request.state.owner_id, metrics=metrics, corrected_fields=corrected_fields
    )
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return entry


@app.post(
    f"{settings.api_prefix}/evaluation/queries",
    response_model=schemas.EvaluationQueryRead,
    status_code=status.HTTP_201_CREATED,
)
def create_evaluation_query(
    payload: schemas.EvaluationQueryCreate,
    request: Request,
    db: Session = Depends(get_db),
) -> models.EvaluationQuery:
    expected_order = get_work_order_or_404(
        payload.expected_work_order_id,
        request.state.owner_id,
        db,
    )
    if not expected_order.approved_by_mechanic:
        raise HTTPException(
            status_code=409,
            detail="Değerlendirme hedefi usta tarafından onaylanmış bir vaka olmalıdır",
        )
    evaluation_query = models.EvaluationQuery(
        owner_id=request.state.owner_id,
        **payload.model_dump(),
    )
    db.add(evaluation_query)
    db.flush()
    auth.add_audit_event(
        db,
        request.state.owner_id,
        "evaluation.query_created",
        entity_type="evaluation_query",
        entity_id=evaluation_query.id,
        event_data={"expected_work_order_id": str(payload.expected_work_order_id)},
    )
    db.commit()
    db.refresh(evaluation_query)
    return evaluation_query


@app.get(
    f"{settings.api_prefix}/evaluation/queries",
    response_model=list[schemas.EvaluationQueryRead],
)
def list_evaluation_queries(
    request: Request,
    db: Session = Depends(get_db),
) -> list[models.EvaluationQuery]:
    return list(
        db.scalars(
            select(models.EvaluationQuery)
            .where(models.EvaluationQuery.owner_id == request.state.owner_id)
            .order_by(models.EvaluationQuery.created_at.desc())
        ).all()
    )


@app.delete(
    f"{settings.api_prefix}/evaluation/queries/{{query_id}}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_evaluation_query(
    query_id: uuid.UUID,
    request: Request,
    db: Session = Depends(get_db),
) -> Response:
    evaluation_query = db.scalar(
        select(models.EvaluationQuery).where(
            models.EvaluationQuery.id == query_id,
            models.EvaluationQuery.owner_id == request.state.owner_id,
        )
    )
    if evaluation_query is None:
        raise HTTPException(status_code=404, detail="Değerlendirme sorgusu bulunamadı")
    db.delete(evaluation_query)
    auth.add_audit_event(
        db,
        request.state.owner_id,
        "evaluation.query_deleted",
        entity_type="evaluation_query",
        entity_id=evaluation_query.id,
    )
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@app.post(
    f"{settings.api_prefix}/evaluation/runs",
    response_model=schemas.EvaluationRunRead,
    status_code=status.HTTP_201_CREATED,
)
def run_evaluation(
    payload: schemas.EvaluationRunRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> schemas.EvaluationRunRead:
    queries = list(
        db.scalars(
            select(models.EvaluationQuery)
            .where(models.EvaluationQuery.owner_id == request.state.owner_id)
            .order_by(models.EvaluationQuery.created_at)
            .limit(200)
        ).all()
    )
    if not queries:
        raise HTTPException(
            status_code=409,
            detail="Deney çalıştırmadan önce en az bir değerlendirme sorgusu ekleyin",
        )
    metrics, details, best_mode = evaluation.run_retrieval_evaluation(
        db,
        queries,
        payload.modes,
        payload.top_k,
        request.state.owner_id,
    )
    run = models.EvaluationRun(
        owner_id=request.state.owner_id,
        modes=payload.modes,
        top_k=payload.top_k,
        query_count=len(queries),
        metrics_json=metrics,
        details_json=details,
        best_mode=best_mode,
    )
    db.add(run)
    db.flush()
    auth.add_audit_event(
        db,
        request.state.owner_id,
        "evaluation.run_completed",
        entity_type="evaluation_run",
        entity_id=run.id,
        event_data={
            "modes": payload.modes,
            "top_k": payload.top_k,
            "query_count": len(queries),
            "best_mode": best_mode,
        },
    )
    db.commit()
    db.refresh(run)
    return evaluation_run_to_read(run)


@app.get(
    f"{settings.api_prefix}/evaluation/runs",
    response_model=list[schemas.EvaluationRunRead],
)
def list_evaluation_runs(
    request: Request,
    db: Session = Depends(get_db),
) -> list[schemas.EvaluationRunRead]:
    runs = db.scalars(
        select(models.EvaluationRun)
        .where(models.EvaluationRun.owner_id == request.state.owner_id)
        .order_by(models.EvaluationRun.created_at.desc())
        .limit(30)
    ).all()
    return [evaluation_run_to_read(run) for run in runs]


@app.get(
    f"{settings.api_prefix}/evaluation/runs/{{run_id}}/export.csv",
)
def export_evaluation_run(
    run_id: uuid.UUID, request: Request, db: Session = Depends(get_db),
) -> Response:
    run = db.scalar(select(models.EvaluationRun).where(
        models.EvaluationRun.id == run_id, models.EvaluationRun.owner_id == request.state.owner_id,
    ))
    if run is None:
        raise HTTPException(status_code=404, detail="Deney sonucu bulunamadı")
    return Response(
        content=evaluation.export_run(evaluation_run_to_read(run)),
        media_type="text/csv",
        headers={
            "Content-Disposition": f'attachment; filename="ai-deney-{run.id}.csv"',
            "Cache-Control": "private, no-store",
        },
    )


@app.get(
    f"{settings.api_prefix}/evaluation/summary",
    response_model=schemas.EvaluationSummary,
)
def evaluation_summary(
    request: Request,
    db: Session = Depends(get_db),
) -> schemas.EvaluationSummary:
    query_count = db.scalar(
        select(func.count())
        .select_from(models.EvaluationQuery)
        .where(models.EvaluationQuery.owner_id == request.state.owner_id)
    ) or 0
    runs = list(
        db.scalars(
            select(models.EvaluationRun)
            .where(models.EvaluationRun.owner_id == request.state.owner_id)
            .order_by(models.EvaluationRun.created_at.desc())
        ).all()
    )
    best_metric: dict | None = None
    for run in runs:
        for metric in run.metrics_json:
            if best_metric is None or (
                metric["hit_rate"], metric["mrr"], -metric["avg_latency_ms"]
            ) > (
                best_metric["hit_rate"],
                best_metric["mrr"],
                -best_metric["avg_latency_ms"],
            ):
                best_metric = metric
    return schemas.EvaluationSummary(
        query_count=query_count,
        run_count=len(runs),
        best_mode=best_metric["mode"] if best_metric else None,
        best_hit_rate=best_metric["hit_rate"] if best_metric else 0,
        latest_run_at=runs[0].created_at if runs else None,
    )


@app.post(
    f"{settings.api_prefix}/cases/evidence",
    response_model=schemas.EvidenceResponse,
)
def evidence_based_assistance(
    payload: schemas.EvidenceRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> schemas.EvidenceResponse:
    search_payload = schemas.CaseSearchRequest(
        query=payload.query,
        dtc_code=payload.dtc_code,
        limit=5,
        search_mode=payload.search_mode,
        approved_only=True,
    )
    matches = services.search_cases(db, search_payload, request.state.owner_id)
    synthesis = evaluation.build_evidence_summary(matches)
    evidence_items = [
        schemas.CaseSearchResult(
            work_order=schemas.WorkOrderRead.model_validate(match.work_order),
            vehicle=schemas.VehicleRead.model_validate(match.work_order.vehicle),
            match_reason=match.reason,
            similarity_score=round(match.score, 4),
            search_method=match.method,
        )
        for match in matches
    ]
    return schemas.EvidenceResponse(**synthesis, evidence=evidence_items)


@app.post(f"{settings.api_prefix}/cases/search", response_model=list[schemas.CaseSearchResult])
def search_cases(
    payload: schemas.CaseSearchRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> list[schemas.CaseSearchResult]:
    results = services.search_cases(db, payload, request.state.owner_id)
    return [
        schemas.CaseSearchResult(
            work_order=schemas.WorkOrderRead.model_validate(match.work_order),
            vehicle=schemas.VehicleRead.model_validate(match.work_order.vehicle),
            match_reason=match.reason,
            similarity_score=round(match.score, 4),
            search_method=match.method,
        )
        for match in results
    ]


@app.get(f"{settings.api_prefix}/technicians", response_model=list[schemas.TechnicianRead])
def list_technicians(
    request: Request,
    db: Session = Depends(get_db),
) -> list[schemas.TechnicianRead]:
    return technician_reads(request.state.owner_id, db)


@app.get(f"{settings.api_prefix}/technicians/summary", response_model=schemas.TechnicianSummary)
def technician_summary(
    request: Request,
    db: Session = Depends(get_db),
) -> schemas.TechnicianSummary:
    records = technician_reads(request.state.owner_id, db)
    now = datetime.now(timezone.utc)
    horizon = now + timedelta(days=7)
    unassigned_appointments = db.scalar(
        select(func.count())
        .select_from(models.Appointment)
        .where(
            models.Appointment.owner_id == request.state.owner_id,
            models.Appointment.technician_id.is_(None),
            models.Appointment.status.not_in(("completed", "cancelled", "no_show")),
            models.Appointment.scheduled_start < horizon,
            models.Appointment.scheduled_end > now,
        )
    ) or 0
    unassigned_orders = db.scalar(
        select(func.count())
        .select_from(models.WorkOrder)
        .join(models.WorkOrder.vehicle)
        .where(
            models.Vehicle.owner_id == request.state.owner_id,
            models.WorkOrder.technician_id.is_(None),
            models.WorkOrder.status.not_in(("completed", "cancelled")),
        )
    ) or 0
    return schemas.TechnicianSummary(
        total_technicians=len(records),
        active_technicians=sum(record.active for record in records),
        available_technicians=sum(
            record.active and record.workload_state == "available" for record in records
        ),
        overloaded_technicians=sum(
            record.active and record.workload_state == "overloaded" for record in records
        ),
        scheduled_hours_next_7_days=sum(
            (record.scheduled_hours_next_7_days for record in records), Decimal("0")
        ),
        unassigned_active_appointments=unassigned_appointments,
        unassigned_active_work_orders=unassigned_orders,
    )


@app.post(
    f"{settings.api_prefix}/technicians",
    response_model=schemas.TechnicianRead,
    status_code=status.HTTP_201_CREATED,
)
def create_technician(
    payload: schemas.TechnicianCreate,
    request: Request,
    db: Session = Depends(get_db),
) -> schemas.TechnicianRead:
    full_name = " ".join(payload.full_name.strip().split())
    record = models.Technician(
        owner_id=request.state.owner_id,
        full_name=full_name,
        normalized_name=technician_service.normalize_name(full_name),
        specialty=payload.specialty.strip() or None if payload.specialty else None,
        phone=payload.phone.strip() or None if payload.phone else None,
        weekly_capacity_hours=payload.weekly_capacity_hours,
        color=payload.color.upper(),
    )
    db.add(record)
    try:
        db.flush()
        auth.add_audit_event(
            db,
            request.state.owner_id,
            "technician.created",
            entity_type="technician",
            entity_id=record.id,
            event_data={"full_name": record.full_name},
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Bu isimde bir usta zaten kayıtlı") from exc
    return next(item for item in technician_reads(request.state.owner_id, db) if item.id == record.id)


@app.patch(
    f"{settings.api_prefix}/technicians/{{technician_id}}",
    response_model=schemas.TechnicianRead,
)
def update_technician(
    technician_id: uuid.UUID,
    payload: schemas.TechnicianUpdate,
    request: Request,
    db: Session = Depends(get_db),
) -> schemas.TechnicianRead:
    lock_workshop_schedule(request.state.owner_id, db)
    record = get_technician_or_404(technician_id, request.state.owner_id, db)
    changes = payload.model_dump(exclude_unset=True)
    if (account_id := changes.get("notification_user_id")) is not None:
        if account_id != request.state.owner_id:
            member = auth.active_team_membership(db, account_id)
            if member is None or member.owner_id != request.state.owner_id or member.role != "mechanic":
                raise HTTPException(status_code=422, detail="Bildirim hesabı bu atölyenin aktif bir ustası olmalı")
        other = db.scalar(select(models.Technician.id).where(
            models.Technician.owner_id == request.state.owner_id,
            models.Technician.notification_user_id == account_id,
            models.Technician.id != record.id,
        ))
        if other is not None:
            raise HTTPException(status_code=409, detail="Bu hesap başka bir usta kartına bağlı")
    if "full_name" in changes:
        if changes["full_name"] is None:
            raise HTTPException(status_code=422, detail="Usta adı boş bırakılamaz")
        full_name = " ".join(changes["full_name"].strip().split())
        changes["full_name"] = full_name
        changes["normalized_name"] = technician_service.normalize_name(full_name)
    for field in ("specialty", "phone"):
        if field in changes and changes[field] is not None:
            changes[field] = changes[field].strip() or None
    if "color" in changes and changes["color"] is not None:
        changes["color"] = changes["color"].upper()
    for field, value in changes.items():
        setattr(record, field, value)
    if "full_name" in changes:
        db.execute(
            update(models.Appointment)
            .where(models.Appointment.technician_id == record.id)
            .values(assigned_technician=record.full_name)
        )
    try:
        auth.add_audit_event(
            db,
            request.state.owner_id,
            "technician.updated",
            entity_type="technician",
            entity_id=record.id,
            event_data={"fields": sorted(payload.model_fields_set)},
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Bu isimde bir usta zaten kayıtlı") from exc
    return next(item for item in technician_reads(request.state.owner_id, db) if item.id == record.id)


@app.post(
    f"{settings.api_prefix}/appointments",
    response_model=schemas.AppointmentRead,
    status_code=status.HTTP_201_CREATED,
)
def create_appointment(
    payload: schemas.AppointmentCreate,
    request: Request,
    db: Session = Depends(get_db),
) -> models.Appointment:
    owner_id = request.state.owner_id
    ensure_owned_vehicle(payload.vehicle_id, owner_id, db, require_active=True)
    try:
        scheduled_start, scheduled_end = scheduling.normalize_interval(
            payload.scheduled_start, payload.scheduled_end
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    order = get_work_order_or_404(payload.work_order_id, owner_id, db, lock_for_update=True) if payload.work_order_id else None
    lock_workshop_schedule(owner_id, db)
    if payload.maintenance_reminder_id is not None:
        reminder = get_reminder_or_404(payload.maintenance_reminder_id, owner_id, db)
        if reminder.vehicle_id != payload.vehicle_id:
            raise HTTPException(status_code=422, detail="Randevu ve hatırlatma aynı araca ait olmalıdır")
        if reminder.status != "pending" or payload.status != "scheduled" or reminder_appointment(reminder.id, db):
            raise HTTPException(status_code=409, detail="Bu bakım hatırlatması şu anda planlanamaz")
    technician_id, technician_name = resolve_technician_assignment(
        user_id=owner_id,
        technician_id=payload.technician_id,
        legacy_name=payload.assigned_technician,
        db=db,
    )
    if order:
        check_repair_appointment(
            order, payload.vehicle_id, db,
            requires_clearance=(
                technician_name is not None
                or payload.status in {"confirmed", "in_service", "completed"}
            ),
        )
    ensure_technician_available(
        user_id=request.state.owner_id,
        technician_id=technician_id,
        technician_name=technician_name,
        scheduled_start=scheduled_start,
        scheduled_end=scheduled_end,
        appointment_status=payload.status,
        db=db,
        suggest_slots=payload.maintenance_reminder_id is not None,
    )
    appointment = models.Appointment(
        **payload.model_dump(
            exclude={"scheduled_start", "scheduled_end", "technician_id", "assigned_technician"}
        ),
        owner_id=request.state.owner_id,
        scheduled_start=scheduled_start,
        scheduled_end=scheduled_end,
        technician_id=technician_id,
        assigned_technician=technician_name,
    )
    db.add(appointment)
    db.flush()
    auth.add_audit_event(
        db,
        request.state.owner_id,
        "appointment.created",
        entity_type="appointment",
        entity_id=appointment.id,
        event_data={
            "vehicle_id": str(appointment.vehicle_id),
            "status": appointment.status,
            "scheduled_start": appointment.scheduled_start.isoformat(),
        },
    )
    db.commit()
    db.refresh(appointment)
    return appointment


@app.get(f"{settings.api_prefix}/appointments", response_model=list[schemas.AppointmentRead])
def list_appointments(request: Request, db: Session = Depends(get_db)) -> list[models.Appointment]:
    return list(
        db.scalars(
            select(models.Appointment)
            .where(models.Appointment.owner_id == request.state.owner_id)
            .order_by(models.Appointment.scheduled_start.asc())
        ).all()
    )


@app.get(f"{settings.api_prefix}/appointments/intake", response_model=schemas.AppointmentIntakeContext)
def list_appointment_intake(
    request: Request, appointment_id: uuid.UUID | None = None, db: Session = Depends(get_db),
):
    owner_id = request.state.owner_id
    today = scheduling.workshop_today()
    start, _ = scheduling.local_day_bounds(today - timedelta(days=7))
    _, end = scheduling.local_day_bounds(today + timedelta(days=30))
    window = (models.Appointment.id == appointment_id,) if appointment_id else (
        models.Appointment.scheduled_start >= start, models.Appointment.scheduled_start < end,
    )
    rows = db.execute(
        select(models.Appointment, models.Vehicle)
        .join(models.Vehicle, models.Vehicle.id == models.Appointment.vehicle_id)
        .where(
            models.Appointment.owner_id == owner_id, models.Vehicle.owner_id == owner_id,
            or_(models.Vehicle.archived_at.is_(None), models.Appointment.work_order_id.is_not(None)), *window,
            models.Appointment.status.not_in(("cancelled", "no_show")),
            or_(models.Appointment.status != "completed", models.Appointment.work_order_id.is_not(None)),
        )
        .order_by(models.Appointment.scheduled_start, models.Appointment.id)
    ).all()
    vehicles = {vehicle.id: vehicle for _, vehicle in rows}
    return schemas.AppointmentIntakeContext(
        appointments=[schemas.IntakeAppointment.model_validate(appointment) for appointment, _ in rows],
        histories=vehicle_history.intake_summaries(db, list(vehicles.values()), include_maintenance=True),
    )


@app.post(
    f"{settings.api_prefix}/appointments/{{appointment_id}}/intake",
    response_model=schemas.AppointmentIntakeResult,
)
def create_appointment_intake(
    appointment_id: uuid.UUID, payload: schemas.WorkOrderCreate, request: Request, db: Session = Depends(get_db),
):
    owner_id = request.state.owner_id
    enforce_work_order_role(request, payload)
    if payload.client_request_id is None:
        raise HTTPException(status_code=422, detail="Araç kabulü için gönderim kimliği gerekir")
    if payload.technician_id is not None:
        raise HTTPException(status_code=422, detail="Araç kabulünde randevuya atanmış usta kullanılır")
    # The appointment holds the canonical link. Serialize even clients with different request IDs.
    appointment = get_appointment_or_404(appointment_id, owner_id, db, lock_for_update=True)
    if payload.vehicle_id != appointment.vehicle_id:
        raise HTTPException(status_code=422, detail="Randevudaki araç değişti. Randevuyu yenileyip aracı kontrol edin")
    payload_hash = work_order_request_hash(payload, appointment_id)
    if existing := replay_work_order_creation(db, owner_id, payload.client_request_id, payload_hash):
        return schemas.AppointmentIntakeResult(order=schemas.WorkOrderRead.model_validate(existing))
    if appointment.work_order_id:
        order = get_work_order_or_404(appointment.work_order_id, owner_id, db)
        return schemas.AppointmentIntakeResult(order=schemas.WorkOrderRead.model_validate(order), already_linked=True)
    if appointment.status in {"cancelled", "no_show", "completed"}:
        raise HTTPException(status_code=422, detail="Bu randevu artık araç kabulüne açık değil")
    # Assign the technician currently on the appointment, including when it changed while offline.
    order = save_work_order(payload, request, db, payload_hash, appointment=appointment)
    return schemas.AppointmentIntakeResult(order=schemas.WorkOrderRead.model_validate(order))


@app.get(
    f"{settings.api_prefix}/appointments/{{appointment_id}}/history",
    response_model=list[schemas.AppointmentScheduleChange],
)
def list_appointment_history(
    appointment_id: uuid.UUID, request: Request, db: Session = Depends(get_db),
) -> list[schemas.AppointmentScheduleChange]:
    owner_id = request.state.owner_id
    get_appointment_or_404(appointment_id, owner_id, db)
    event = models.AuditEvent
    records = db.scalars(select(event).where(
        event.user_id == owner_id,
        event.entity_type == "appointment",
        event.entity_id == appointment_id,
        event.event_type == "appointment.rescheduled",
    ).order_by(event.created_at.desc(), event.id.desc()))
    return [schemas.AppointmentScheduleChange(
        id=record.id,
        changed_at=record.created_at,
        actor_name=record.event_data.get("actor_name"),
        previous=record.event_data["previous"],
        current=record.event_data["current"],
    ) for record in records]


@app.patch(
    f"{settings.api_prefix}/appointments/{{appointment_id}}",
    response_model=schemas.AppointmentRead,
)
def update_appointment(
    appointment_id: uuid.UUID,
    payload: schemas.AppointmentUpdate,
    request: Request,
    db: Session = Depends(get_db),
) -> models.Appointment:
    owner_id = request.state.owner_id
    appointment = get_appointment_or_404(appointment_id, owner_id, db)
    order = get_work_order_or_404(appointment.work_order_id, owner_id, db, lock_for_update=True) if appointment.work_order_id else None
    lock_workshop_schedule(owner_id, db)
    appointment = get_appointment_or_404(appointment_id, owner_id, db, lock_for_update=True)
    if payload.expected_updated_at is not None and payload.expected_updated_at != schemas.to_utc(appointment.updated_at):
        raise HTTPException(status_code=409, detail={"code": "appointment_changed", "message": "Randevu başka bir işlemde güncellendi"})
    changes = payload.model_dump(exclude_unset=True, exclude={"expected_updated_at"})
    required_fields = {
        "vehicle_id", "scheduled_start", "scheduled_end", "service_type", "customer_complaint", "status"
    }
    if any(field in changes and changes[field] is None for field in required_fields):
        raise HTTPException(status_code=422, detail="Zorunlu randevu alanları boş bırakılamaz")
    vehicle_id = changes.get("vehicle_id", appointment.vehicle_id)
    if vehicle_id != appointment.vehicle_id:
        ensure_owned_vehicle(vehicle_id, request.state.owner_id, db, require_active=True)
    previous = schemas.AppointmentSchedule(
        scheduled_start=appointment.scheduled_start, scheduled_end=appointment.scheduled_end,
        technician_id=appointment.technician_id, assigned_technician=appointment.assigned_technician,
    )
    raw_start = changes.get("scheduled_start", previous.scheduled_start)
    raw_end = changes.get("scheduled_end", previous.scheduled_end)
    try:
        scheduled_start, scheduled_end = scheduling.normalize_interval(raw_start, raw_end)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    technician_id = changes.get("technician_id", appointment.technician_id)
    technician_name = changes.get("assigned_technician", appointment.assigned_technician)
    if "technician_id" in changes and changes["technician_id"] is None:
        technician_name = changes.get("assigned_technician")
    elif "assigned_technician" in changes and "technician_id" not in changes:
        technician_id = None
    assignment_changed = technician_id != appointment.technician_id or technician_name != appointment.assigned_technician
    technician_id, technician_name = resolve_technician_assignment(
        user_id=request.state.owner_id,
        technician_id=technician_id,
        legacy_name=technician_name,
        db=db,
        require_active=assignment_changed,
    )
    appointment_status = changes.get("status", appointment.status)
    if appointment.maintenance_reminder_id is not None:
        reminder = get_reminder_or_404(appointment.maintenance_reminder_id, owner_id, db)
        if vehicle_id != reminder.vehicle_id:
            raise HTTPException(status_code=422, detail="Bakım randevusunun aracı değiştirilemez")
        if appointment_status != appointment.status and "completed" in (appointment_status, appointment.status):
            raise HTTPException(status_code=409, detail="Sonucu bakım hatırlatması üzerinden kaydedin")
        if appointment.status in {"cancelled", "no_show"} and appointment_status not in {"cancelled", "no_show"}:
            if reminder.status != "pending" or reminder_appointment(reminder.id, db):
                raise HTTPException(status_code=409, detail="Hatırlatma için başka bir randevu veya bakım kaydı var")
    if order:
        check_repair_appointment(
            order, vehicle_id, db,
            requires_clearance=(
                appointment_status in {"confirmed", "in_service", "completed"}
                or (assignment_changed and technician_name is not None)
            ),
        )
    ensure_technician_available(
        user_id=request.state.owner_id,
        technician_id=technician_id,
        technician_name=technician_name,
        scheduled_start=scheduled_start,
        scheduled_end=scheduled_end,
        appointment_status=appointment_status,
        db=db,
        exclude_id=appointment.id,
        suggest_slots=bool({"scheduled_start", "scheduled_end", "technician_id", "assigned_technician"} & changes.keys()),
    )
    current = schemas.AppointmentSchedule(
        scheduled_start=scheduled_start, scheduled_end=scheduled_end,
        technician_id=technician_id, assigned_technician=technician_name,
    )
    event_type = "appointment.updated"
    event_data = {"fields": sorted(changes), "status": appointment_status}
    if current != previous:
        event_type = "appointment.rescheduled"
        event_data.update(
            previous=previous.model_dump(mode="json"),
            current=current.model_dump(mode="json"),
            actor_name=request.state.user.full_name,
        )
    changes["scheduled_start"] = scheduled_start
    changes["scheduled_end"] = scheduled_end
    changes["technician_id"] = technician_id
    changes["assigned_technician"] = technician_name
    changed_at = datetime.now(timezone.utc)
    if any(getattr(appointment, field) != value for field, value in changes.items()):
        appointment.updated_at = changed_at
    for field, value in changes.items():
        setattr(appointment, field, value)
    auth.add_audit_event(
        db,
        request.state.owner_id,
        event_type,
        entity_type="appointment",
        entity_id=appointment.id,
        event_data=event_data,
        created_at=changed_at,
    )
    db.commit()
    db.refresh(appointment)
    return appointment


@app.post(
    f"{settings.api_prefix}/maintenance-reminders",
    response_model=schemas.MaintenanceReminderRead,
    status_code=status.HTTP_201_CREATED,
)
def create_maintenance_reminder(
    payload: schemas.MaintenanceReminderCreate,
    request: Request,
    db: Session = Depends(get_db),
) -> schemas.MaintenanceReminderRead:
    vehicle = ensure_owned_vehicle(payload.vehicle_id, request.state.owner_id, db, require_active=True)
    reminder = models.MaintenanceReminder(
        **payload.model_dump(),
        owner_id=request.state.owner_id,
        vehicle=vehicle,
    )
    db.add(reminder)
    db.flush()
    auth.add_audit_event(
        db,
        request.state.owner_id,
        "maintenance_reminder.created",
        entity_type="maintenance_reminder",
        entity_id=reminder.id,
        event_data={"vehicle_id": str(reminder.vehicle_id), "title": reminder.title},
    )
    db.commit()
    db.refresh(reminder)
    return reminder_read(reminder)


@app.get(
    f"{settings.api_prefix}/maintenance-reminders",
    response_model=list[schemas.MaintenanceReminderRead],
)
def list_maintenance_reminders(
    request: Request,
    db: Session = Depends(get_db),
) -> list[schemas.MaintenanceReminderRead]:
    reminders = list(
        db.scalars(
            select(models.MaintenanceReminder)
            .options(selectinload(models.MaintenanceReminder.vehicle))
            .where(models.MaintenanceReminder.owner_id == request.state.owner_id)
            .order_by(models.MaintenanceReminder.created_at.desc())
        ).all()
    )
    appointments = {
        item.maintenance_reminder_id: item
        for item in db.scalars(select(models.Appointment).where(
            models.Appointment.owner_id == request.state.owner_id,
            models.Appointment.maintenance_reminder_id.is_not(None),
            models.Appointment.status.not_in(("cancelled", "no_show")),
        ))
    }
    return [reminder_read(reminder, appointments.get(reminder.id)) for reminder in reminders]


def reminder_appointment(reminder_id: uuid.UUID, db: Session) -> models.Appointment | None:
    return db.scalar(select(models.Appointment).where(
        models.Appointment.maintenance_reminder_id == reminder_id,
        models.Appointment.status.not_in(("cancelled", "no_show")),
    ))


@app.patch(
    f"{settings.api_prefix}/maintenance-reminders/{{reminder_id}}",
    response_model=schemas.MaintenanceReminderRead,
)
def update_maintenance_reminder(
    reminder_id: uuid.UUID,
    payload: schemas.MaintenanceReminderUpdate,
    request: Request,
    db: Session = Depends(get_db),
) -> schemas.MaintenanceReminderRead:
    owner_id = request.state.owner_id
    reminder = get_reminder_or_404(reminder_id, owner_id, db)
    linked = reminder_appointment(reminder.id, db) if payload.status == "completed" else None
    locked_order = (
        get_work_order_or_404(linked.work_order_id, owner_id, db, lock_for_update=True)
        if linked is not None and linked.work_order_id is not None else None
    )
    lock_workshop_schedule(owner_id, db)
    db.expire(reminder)
    reminder = get_reminder_or_404(reminder_id, owner_id, db)
    appointment = reminder_appointment(reminder.id, db)
    changes = payload.model_dump(exclude_unset=True, exclude={"next_service", "completed_mileage"})
    required_fields = {"vehicle_id", "title", "status"}
    if any(field in changes and changes[field] is None for field in required_fields):
        raise HTTPException(status_code=422, detail="Zorunlu bakım alanları boş bırakılamaz")
    vehicle_id = changes.get("vehicle_id", reminder.vehicle_id)
    if vehicle_id != reminder.vehicle_id:
        if appointment or reminder.status == "completed":
            raise HTTPException(status_code=409, detail="Planlanan veya tamamlanan bakımın aracı değiştirilemez")
        reminder.vehicle = ensure_owned_vehicle(vehicle_id, owner_id, db, require_active=True)
    due_date = changes.get("due_date", reminder.due_date)
    due_mileage = changes.get("due_mileage", reminder.due_mileage)
    if due_date is None and due_mileage is None:
        raise HTTPException(
            status_code=422,
            detail="Bakım hatırlatması için tarih veya kilometre girilmelidir",
        )
    status = changes.get("status", reminder.status)
    completing = status == "completed" and reminder.status != "completed"
    if reminder.status == "completed" and status != "completed":
        raise HTTPException(status_code=409, detail="Tamamlanan bakımın durumu değiştirilemez")
    if not completing and (payload.next_service is not None or payload.completed_mileage is not None):
        raise HTTPException(status_code=409, detail="Bakım zaten tamamlandı veya tamamlama durumu seçilmedi")
    if appointment and appointment.status != "completed" and status != "pending":
        if not completing:
            raise HTTPException(status_code=409, detail="Hatırlatmayı kapatmadan önce randevuyu iptal edin")
        if appointment.work_order_id is not None and (locked_order is None or locked_order.id != appointment.work_order_id):
            raise HTTPException(status_code=409, detail="Randevu değişti. Bakım kartını yenileyin")
        if appointment.work_order_id is not None and locked_order is not None:
            check_repair_appointment(locked_order, vehicle_id, db, requires_clearance=True)
        appointment.status = "completed"
    if completing:
        vehicle = ensure_owned_vehicle(vehicle_id, owner_id, db, lock_for_update=True)
        mileage = payload.completed_mileage if "completed_mileage" in payload.model_fields_set else vehicle.mileage
        reminder.completed_mileage = mileage
        reminder.completed_at = datetime.now(timezone.utc)
        if mileage is not None and (vehicle.mileage is None or mileage > vehicle.mileage):
            vehicle.mileage = mileage
        if next_service := payload.next_service:
            if vehicle.archived_at:
                raise HTTPException(status_code=409, detail="Arşivdeki araç için yeni bakım hatırlatması oluşturulamaz")
            if next_service.due_date is not None and next_service.due_date <= scheduling.workshop_today():
                raise HTTPException(status_code=422, detail="Sonraki bakım için ileri bir tarih girin")
            if next_service.due_mileage is not None and (
                vehicle.mileage is not None and next_service.due_mileage <= vehicle.mileage
            ):
                raise HTTPException(status_code=422, detail="Sonraki bakım hedefi güncel kilometreden büyük olmalıdır")
            next_reminder = models.MaintenanceReminder(
                owner_id=owner_id, vehicle_id=vehicle_id, title=changes.get("title", reminder.title),
                due_date=next_service.due_date, due_mileage=next_service.due_mileage,
            )
            db.add(next_reminder)
            db.flush()
            auth.add_audit_event(
                db, owner_id, "maintenance_reminder.created", entity_type="maintenance_reminder",
                entity_id=next_reminder.id, event_data={"previous_reminder_id": str(reminder.id)},
            )
    for field, value in changes.items():
        if field != "vehicle_id":
            setattr(reminder, field, value)
    auth.add_audit_event(
        db,
        request.state.owner_id,
        "maintenance_reminder.updated",
        entity_type="maintenance_reminder",
        entity_id=reminder.id,
        event_data={"fields": sorted(payload.model_fields_set), "status": reminder.status},
    )
    db.commit()
    db.refresh(reminder)
    return reminder_read(reminder, appointment)


@app.get(f"{settings.api_prefix}/schedule/summary", response_model=schemas.ScheduleSummary)
def schedule_summary(request: Request, db: Session = Depends(get_db)) -> schemas.ScheduleSummary:
    user_id = request.state.owner_id
    today = scheduling.workshop_today()
    day_start, day_end = scheduling.local_day_bounds(today)
    now = datetime.now(timezone.utc)
    upcoming_end = now + timedelta(days=7)
    active_statuses = ["scheduled", "confirmed", "checked_in", "in_service"]
    today_count = db.scalar(
        select(func.count()).select_from(models.Appointment).where(
            models.Appointment.owner_id == user_id,
            models.Appointment.scheduled_start >= day_start,
            models.Appointment.scheduled_start < day_end,
            models.Appointment.status.notin_(["cancelled", "no_show"]),
        )
    ) or 0
    upcoming_count = db.scalar(
        select(func.count()).select_from(models.Appointment).where(
            models.Appointment.owner_id == user_id,
            models.Appointment.scheduled_start >= now,
            models.Appointment.scheduled_start < upcoming_end,
            models.Appointment.status.in_(active_statuses),
        )
    ) or 0
    active_count = db.scalar(
        select(func.count()).select_from(models.Appointment).where(
            models.Appointment.owner_id == user_id,
            models.Appointment.status.in_(active_statuses),
        )
    ) or 0
    reminders = list(
        db.scalars(
            select(models.MaintenanceReminder)
            .options(selectinload(models.MaintenanceReminder.vehicle))
            .where(
                models.MaintenanceReminder.owner_id == user_id,
                models.MaintenanceReminder.status == "pending",
            )
        ).all()
    )
    states = [reminder_read(reminder).due_state for reminder in reminders]
    return schemas.ScheduleSummary(
        today_appointments=today_count,
        upcoming_appointments=upcoming_count,
        active_appointments=active_count,
        overdue_reminders=states.count("overdue"),
        due_soon_reminders=states.count("due_soon"),
    )


@app.get(
    f"{settings.api_prefix}/inspection-template",
    response_model=list[schemas.InspectionTemplateItemRead],
)
def inspection_template() -> list[schemas.InspectionTemplateItemRead]:
    return [
        schemas.InspectionTemplateItemRead(
            category=category,
            item_key=item_key,
            label=label,
            position=position,
        )
        for position, (category, item_key, label) in enumerate(inspection.TEMPLATE_ITEMS, start=1)
    ]


@app.post(
    f"{settings.api_prefix}/work-orders/{{work_order_id}}/inspection",
    response_model=schemas.InspectionReportRead,
    status_code=status.HTTP_201_CREATED,
)
def create_inspection_report(
    work_order_id: uuid.UUID,
    request: Request,
    db: Session = Depends(get_db),
) -> schemas.InspectionReportRead:
    work_order = get_work_order_or_404(work_order_id, request.state.owner_id, db)
    existing_id = db.scalar(
        select(models.InspectionReport.id).where(
            models.InspectionReport.work_order_id == work_order.id,
            models.InspectionReport.owner_id == request.state.owner_id,
        )
    )
    if existing_id is not None:
        raise HTTPException(status_code=409, detail="Bu iş emri için kontrol formu zaten var")
    report = models.InspectionReport(
        owner_id=request.state.owner_id,
        work_order_id=work_order.id,
        odometer=work_order.vehicle.mileage,
        items=[
            models.InspectionItem(
                category=category,
                item_key=item_key,
                label=label,
                position=position,
            )
            for position, (category, item_key, label) in enumerate(
                inspection.TEMPLATE_ITEMS, start=1
            )
        ],
    )
    db.add(report)
    db.flush()
    auth.add_audit_event(
        db,
        request.state.owner_id,
        "inspection.created",
        entity_type="inspection",
        entity_id=report.id,
        event_data={"work_order_id": str(work_order.id), "item_count": len(report.items)},
    )
    db.commit()
    db.refresh(report)
    return inspection_read(report)


@app.get(
    f"{settings.api_prefix}/inspections",
    response_model=list[schemas.InspectionReportRead],
)
def list_inspection_reports(
    request: Request,
    db: Session = Depends(get_db),
) -> list[schemas.InspectionReportRead]:
    reports = list(
        db.scalars(
            select(models.InspectionReport)
            .options(selectinload(models.InspectionReport.items))
            .where(models.InspectionReport.owner_id == request.state.owner_id)
            .order_by(models.InspectionReport.updated_at.desc())
        ).all()
    )
    return [inspection_read(report) for report in reports]


@app.get(
    f"{settings.api_prefix}/work-orders/{{work_order_id}}/inspection",
    response_model=schemas.InspectionReportRead,
)
def get_work_order_inspection(
    work_order_id: uuid.UUID,
    request: Request,
    db: Session = Depends(get_db),
) -> schemas.InspectionReportRead:
    report = db.scalar(
        select(models.InspectionReport)
        .options(selectinload(models.InspectionReport.items))
        .where(
            models.InspectionReport.work_order_id == work_order_id,
            models.InspectionReport.owner_id == request.state.owner_id,
        )
    )
    if report is None:
        raise HTTPException(status_code=404, detail="Bu iş emri için kontrol formu bulunamadı")
    return inspection_read(report)


@app.patch(
    f"{settings.api_prefix}/inspections/{{inspection_id}}",
    response_model=schemas.InspectionReportRead,
)
def update_inspection_report(
    inspection_id: uuid.UUID,
    payload: schemas.InspectionReportUpdate,
    request: Request,
    db: Session = Depends(get_db),
) -> schemas.InspectionReportRead:
    report = get_inspection_or_404(inspection_id, request.state.owner_id, db)
    was_completed = report.status == "completed"
    changes = payload.model_dump(exclude_unset=True, exclude={"items"})
    if "status" in changes and changes["status"] is None:
        raise HTTPException(status_code=422, detail="Kontrol formu durumu boş bırakılamaz")
    requested_status = changes.pop("status", None)
    if "technician_name" in changes and changes["technician_name"]:
        changes["technician_name"] = changes["technician_name"].strip() or None
    for field, value in changes.items():
        setattr(report, field, value)

    if payload.items is not None:
        item_map = {item.item_key: item for item in report.items}
        unknown_keys = sorted({item.item_key for item in payload.items} - set(item_map))
        if unknown_keys:
            raise HTTPException(
                status_code=422,
                detail=f"Bilinmeyen kontrol maddeleri: {', '.join(unknown_keys)}",
            )
        for item_update in payload.items:
            item = item_map[item_update.item_key]
            item.condition = item_update.condition
            item.measurement = item_update.measurement.strip() if item_update.measurement else None
            item.notes = item_update.notes.strip() if item_update.notes else None
            item.resolved = item_update.resolved if item_update.condition == "critical" else False
        if requested_status != "completed":
            if report.status == "completed":
                report.mechanic_approved = False
            report.status = "in_progress"
            report.completed_at = None

    if requested_status == "completed":
        errors = inspection.completion_errors(report.items, report.mechanic_approved)
        if errors:
            raise HTTPException(status_code=409, detail=" · ".join(errors))
        report.status = "completed"
        report.completed_at = datetime.now(timezone.utc)
    elif requested_status is not None:
        report.status = requested_status
        report.completed_at = None
    elif was_completed and payload.model_fields_set:
        report.status = "in_progress"
        report.completed_at = None

    vehicle = report.work_order.vehicle
    if report.odometer is not None and (vehicle.mileage is None or report.odometer > vehicle.mileage):
        vehicle.mileage = report.odometer

    db.flush()
    summary = inspection.summarize(report.items)
    auth.add_audit_event(
        db,
        request.state.owner_id,
        "inspection.updated",
        entity_type="inspection",
        entity_id=report.id,
        event_data={
            "fields": sorted(payload.model_fields_set),
            "status": report.status,
            "health_score": summary["health_score"],
            "critical_count": summary["critical_count"],
        },
    )
    db.commit()
    db.refresh(report)
    return inspection_read(report)


@app.post(
    f"{settings.api_prefix}/work-orders/{{work_order_id}}/estimates",
    response_model=schemas.EstimateRead,
    status_code=status.HTTP_201_CREATED,
)
def create_estimate(
    work_order_id: uuid.UUID,
    payload: schemas.EstimateCreate,
    request: Request,
    db: Session = Depends(get_db),
) -> schemas.EstimateRead:
    work_order = get_work_order_or_404(work_order_id, request.state.owner_id, db, lock_for_update=True)
    if work_order.status == "cancelled":
        raise HTTPException(status_code=409, detail="İptal edilmiş iş emrine teklif eklenemez")
    if db.scalar(select(models.Invoice.id).where(models.Invoice.work_order_id == work_order.id)):
        raise HTTPException(status_code=409, detail="Faturası oluşturulmuş iş emrine teklif eklenemez")
    version = (
        db.scalar(
            select(func.max(models.Estimate.version)).where(
                models.Estimate.work_order_id == work_order.id
            )
        )
        or 0
    ) + 1
    estimate_id = uuid.uuid4()
    estimate_record = models.Estimate(
        id=estimate_id,
        owner_id=request.state.owner_id,
        work_order_id=work_order.id,
        estimate_number=(
            f"TKL-{datetime.now(timezone.utc).year}-{estimate_id.hex[:8].upper()}-V{version}"
        ),
        version=version,
        subtotal=Decimal("0"),
        discount_amount=Decimal("0"),
        tax_rate=payload.tax_rate,
        tax_amount=Decimal("0"),
        total_amount=Decimal("0"),
        valid_until=payload.valid_until,
    )
    apply_estimate_payload(estimate_record, payload, request.state.owner_id, db)
    db.add(estimate_record)
    try:
        db.flush()
        auth.add_audit_event(
            db,
            request.state.owner_id,
            "estimate.created",
            entity_type="estimate",
            entity_id=estimate_record.id,
            event_data={
                "work_order_id": str(work_order.id),
                "estimate_number": estimate_record.estimate_number,
                "version": version,
                "total": str(estimate_record.total_amount),
            },
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Teklif sürümü oluşturulamadı; yeniden deneyin") from exc
    return estimate_read(get_estimate_or_404(estimate_record.id, request.state.owner_id, db))


ESTIMATE_DECISION_EVENTS = {"estimate.approved": "approved", "estimate.rejected": "rejected"}


def estimate_decision_events(owner_id: uuid.UUID):
    event, offer = models.AuditEvent, models.Estimate
    return (
        select(event.id, event.event_type, event.created_at, offer.id.label("estimate_id"), offer.estimate_number)
        .join(offer, offer.id == event.entity_id)
        .where(event.user_id == owner_id, offer.owner_id == owner_id, event.entity_type == "estimate",
               event.event_type.in_(ESTIMATE_DECISION_EVENTS))
    )


@app.get(f"{settings.api_prefix}/estimate-decision-notifications", response_model=list[schemas.EstimateDecisionNotification])
def list_estimate_decision_notifications(request: Request, response: Response, db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "private, no-store"
    event, receipt = models.AuditEvent, models.EstimateDecisionReadReceipt
    unread = estimate_decision_events(request.state.owner_id).where(~select(receipt.event_id).where(
        receipt.event_id == event.id, receipt.user_id == request.state.user.id,
    ).exists())
    return [
        schemas.EstimateDecisionNotification(
            id=row.id, estimate_id=row.estimate_id, estimate_number=row.estimate_number,
            decision=ESTIMATE_DECISION_EVENTS[row.event_type], created_at=row.created_at,
        )
        for row in db.execute(unread.order_by(event.created_at.desc(), event.id.desc()))
    ]


@app.patch(f"{settings.api_prefix}/estimate-decision-notifications/{{event_id}}/read", status_code=204)
def read_estimate_decision_notification(event_id: uuid.UUID, request: Request, db: Session = Depends(get_db)):
    event, receipt = models.AuditEvent, models.EstimateDecisionReadReceipt
    notice = db.execute(estimate_decision_events(request.state.owner_id).where(event.id == event_id)
                        .with_for_update(of=event)).one_or_none()
    if notice is None:
        raise HTTPException(status_code=404, detail="Bildirim bulunamadı")
    user_id = request.state.user.id
    if db.get(receipt, (notice.id, user_id)) is None:
        db.add(receipt(event_id=notice.id, user_id=user_id))
        db.commit()


@app.get(f"{settings.api_prefix}/estimates", response_model=list[schemas.EstimateRead])
def list_estimates(
    request: Request,
    db: Session = Depends(get_db),
) -> list[schemas.EstimateRead]:
    records = list(
        db.scalars(
            select(models.Estimate)
            .options(
                selectinload(models.Estimate.line_items),
                selectinload(models.Estimate.converted_invoice).selectinload(models.Invoice.payments).selectinload(models.Payment.refund),
            )
            .where(models.Estimate.owner_id == request.state.owner_id)
            .order_by(models.Estimate.created_at.desc())
        ).all()
    )
    return [estimate_read(record) for record in records]


@app.get(f"{settings.api_prefix}/estimates/{{estimate_id}}/pdf")
def download_estimate_pdf(
    estimate_id: uuid.UUID,
    request: Request,
    language: Literal["tr", "en"] = "tr",
    db: Session = Depends(get_db),
) -> Response:
    owner_id = request.state.owner_id
    record = get_estimate_or_404(estimate_id, owner_id, db, lock_for_update=True)
    data = estimate_read(record)
    workshop, vehicle = document_context(db, owner_id, record.work_order.vehicle)
    db.rollback()
    return pdf_response(financial_pdf.estimate(data, workshop, vehicle, language), data.estimate_number)


@app.patch(
    f"{settings.api_prefix}/estimates/{{estimate_id}}",
    response_model=schemas.EstimateRead,
)
def update_estimate(
    estimate_id: uuid.UUID,
    payload: schemas.EstimateUpdate,
    request: Request,
    db: Session = Depends(get_db),
) -> schemas.EstimateRead:
    estimate_record = get_estimate_or_404(estimate_id, request.state.owner_id, db, lock_for_update=True)
    if estimate_record.status != "draft":
        raise HTTPException(status_code=409, detail="Yalnızca taslak teklifler düzenlenebilir")
    changes = payload.model_dump(exclude_unset=True)
    required_fields = {"line_items", "discount_amount", "tax_rate", "valid_until", "deposit_mode", "deposit_value"}
    if any(field in changes and changes[field] is None for field in required_fields):
        raise HTTPException(status_code=422, detail="Zorunlu teklif alanları boş bırakılamaz")
    merged = schemas.EstimateCreate(
        line_items=changes.get(
            "line_items",
            [
                schemas.InvoiceLineCreate(
                    item_type=item.item_type,
                    inventory_part_id=item.inventory_part_id,
                    description=item.description,
                    quantity=item.quantity,
                    unit_price=item.unit_price,
                    tax_rate=item.tax_rate,
                )
                for item in estimate_record.line_items
            ],
        ),
        discount_amount=changes.get("discount_amount", estimate_record.discount_amount),
        tax_rate=changes.get("tax_rate", estimate_record.tax_rate),
        notes=changes.get("notes", estimate_record.notes),
        valid_until=changes.get("valid_until", estimate_record.valid_until),
        deposit_mode=changes.get("deposit_mode", estimate_record.deposit_mode),
        deposit_value=changes.get("deposit_value", estimate_record.deposit_value or Decimal("20")),
    )
    apply_estimate_payload(estimate_record, merged, request.state.owner_id, db)
    auth.add_audit_event(
        db,
        request.state.owner_id,
        "estimate.updated",
        entity_type="estimate",
        entity_id=estimate_record.id,
        event_data={"fields": sorted(payload.model_fields_set), "total": str(estimate_record.total_amount)},
    )
    db.commit()
    return estimate_read(get_estimate_or_404(estimate_record.id, request.state.owner_id, db))


@app.post(
    f"{settings.api_prefix}/estimates/{{estimate_id}}/send",
    response_model=schemas.EstimateSendResponse,
)
def send_estimate_for_approval(
    estimate_id: uuid.UUID,
    request: Request,
    db: Session = Depends(get_db),
) -> schemas.EstimateSendResponse:
    estimate_record = get_estimate_or_404(
        estimate_id, request.state.owner_id, db, lock_for_update=True
    )
    if estimate_record.work_order.status == "cancelled":
        raise HTTPException(status_code=409, detail="İptal edilmiş iş emrinin teklifi gönderilemez")
    if estimate_record.status not in {"draft", "sent", "rejected", "expired", "approved", "converted"}:
        raise HTTPException(status_code=409, detail="Bu teklif onaya gönderilemez")
    expires_at = estimate.end_of_valid_day(estimate_record.valid_until)
    if estimate_record.status not in {"approved", "converted"}:
        if estimate.is_expired(expires_at):
            raise HTTPException(status_code=409, detail="Geçerlilik tarihi geçmiş teklif gönderilemez")
        previous_status = estimate_display_status(estimate_record)
        other_active = db.scalars(
            select(models.Estimate).where(
                models.Estimate.work_order_id == estimate_record.work_order_id,
                models.Estimate.id != estimate_record.id,
                models.Estimate.status.in_(("sent", "approved", "converted")),
            )
        ).all()
        for other in other_active:
            if other.status in {"approved", "converted"} and deposit_state(other) != "expired":
                raise HTTPException(status_code=409, detail="Bu iş emrine ait geçerli bir onaylı teklif var")
            other.status = "expired"
            other.approval_token_hash = None
        if other_active:
            stock_allocation.release(db, [other.id for other in other_active])
        estimate_record.status = "sent"
        estimate_record.responded_at = None
        estimate_record.response_note = None
        estimate_record.deposit_due_at = None
        if estimate_record.work_order.delivered_at is None:
            customer_portal.notify_estimate_shared(db, estimate_record, resending=previous_status in {"rejected", "expired"})
    elif estimate_record.status == "approved" and deposit_state(estimate_record) == "expired":
        if estimate.is_expired(expires_at):
            raise HTTPException(status_code=409, detail="Teklifin geçerlilik tarihi geçti. Yeni teklif oluşturun")
        stock_allocation.reserve(db, estimate_record)
        estimate_record.deposit_due_at = min(datetime.now(timezone.utc) + timedelta(hours=24), expires_at)

    raw_token = estimate.new_approval_token()
    estimate_record.approval_token_hash = estimate.token_hash(raw_token)
    estimate_record.approval_expires_at = expires_at
    auth.add_audit_event(
        db,
        request.state.owner_id,
        "estimate.sent",
        entity_type="estimate",
        entity_id=estimate_record.id,
        event_data={
            "estimate_number": estimate_record.estimate_number,
            "expires_at": expires_at.isoformat(),
        },
    )
    db.commit()
    refreshed = get_estimate_or_404(estimate_record.id, request.state.owner_id, db)
    approval_url = (
        f"{settings.frontend_public_url.rstrip('/')}/estimate-approval/"
        f"{estimate_record.id}#token={raw_token}"
    )
    return schemas.EstimateSendResponse(
        estimate=estimate_read(refreshed),
        approval_url=approval_url,
        expires_at=expires_at,
    )


@app.post(
    f"{settings.api_prefix}/public/estimates/{{estimate_id}}/details",
    response_model=schemas.EstimatePublicRead,
)
def public_estimate_details(
    estimate_id: uuid.UUID,
    payload: schemas.EstimatePublicAccess,
    request: Request,
    db: Session = Depends(get_db),
) -> schemas.EstimatePublicRead:
    estimate_record = public_estimate_or_404(estimate_id, payload.token, db, request)
    workshop_name = db.scalar(
        select(models.User.workshop_name).where(models.User.id == estimate_record.owner_id)
    ) or "Akıllı Oto Servis"
    return public_estimate_read(estimate_record, workshop_name)


@app.post(
    f"{settings.api_prefix}/public/estimates/{{estimate_id}}/decision",
    response_model=schemas.EstimatePublicRead,
)
def public_estimate_decision(
    estimate_id: uuid.UUID,
    payload: schemas.EstimatePublicDecision,
    request: Request,
    db: Session = Depends(get_db),
) -> schemas.EstimatePublicRead:
    estimate_record = public_estimate_or_404(
        estimate_id, payload.token, db, request, lock_for_update=True
    )
    if estimate_record.work_order.status == "cancelled":
        raise HTTPException(status_code=409, detail="İptal edilmiş iş emrinin teklifi yanıtlanamaz")
    if payload.token is None and estimate_record.work_order.delivered_at is not None:
        raise HTTPException(status_code=409, detail="Teslim edilmiş iş emrinin teklifi yanıtlanamaz")
    if estimate.is_expired(estimate_record.approval_expires_at):
        if estimate_record.status == "sent":
            estimate_record.status = "expired"
            db.commit()
        raise HTTPException(status_code=410, detail="Teklif bağlantısının süresi dolmuş")
    if estimate_record.status in {"approved", "rejected"}:
        if estimate_record.status != payload.decision:
            raise HTTPException(status_code=409, detail="Teklif için daha önce farklı bir karar verilmiş")
    elif estimate_record.status != "sent":
        raise HTTPException(status_code=409, detail="Bu teklif artık yanıtlanamaz")
    else:
        if payload.decision == "approved":
            stock_allocation.reserve(db, estimate_record)
        estimate_record.status = payload.decision
        estimate_record.responded_at = datetime.now(timezone.utc)
        estimate_record.response_note = payload.note.strip() if payload.note else None
        if payload.decision == "approved" and estimate_record.deposit_required > 0:
            expires_at = estimate_record.approval_expires_at
            if expires_at.tzinfo is None:
                expires_at = expires_at.replace(tzinfo=timezone.utc)
            estimate_record.deposit_due_at = min(
                estimate_record.responded_at + timedelta(hours=24), expires_at
            )
        other_active = list(
            db.scalars(
                select(models.Estimate).where(
                    models.Estimate.work_order_id == estimate_record.work_order_id,
                    models.Estimate.id != estimate_record.id,
                    models.Estimate.status == "sent",
                )
            ).all()
        )
        for other in other_active:
            other.status = "expired"
            other.approval_token_hash = None
        auth.add_audit_event(
            db,
            estimate_record.owner_id,
            f"estimate.{payload.decision}",
            entity_type="estimate",
            entity_id=estimate_record.id,
            event_data={"estimate_number": estimate_record.estimate_number},
            created_at=estimate_record.responded_at,
        )
        db.commit()
    workshop_name = db.scalar(
        select(models.User.workshop_name).where(models.User.id == estimate_record.owner_id)
    ) or "Akıllı Oto Servis"
    return public_estimate_read(estimate_record, workshop_name)


def collect_estimate_deposit(
    record: models.Estimate,
    db: Session,
    *,
    method: str,
    note: str | None = None,
    reference: str | None = None,
    actor_id: uuid.UUID | None = None,
) -> None:
    payment = models.Payment(
        estimate_id=record.id,
        created_by_id=actor_id,
        amount=record.deposit_required,
        method=method,
        notes=note,
        reference=reference,
    )
    record.deposit = payment
    db.add(payment)
    db.flush()
    auth.add_audit_event(
        db,
        record.owner_id,
        "estimate.deposit_paid",
        entity_type="payment",
        entity_id=payment.id,
        event_data={
            "estimate_number": record.estimate_number,
            "amount": str(payment.amount),
            "method": method,
        },
    )


def record_manual_deposit(
    estimate_id: uuid.UUID,
    request: Request,
    db: Session,
    *,
    method: schemas.ManualDepositMethod,
    note: str,
    expected_amount: Decimal | None = None,
    reference: str | None = None,
) -> schemas.EstimateRead:
    record = get_estimate_or_404(estimate_id, request.state.owner_id, db, lock_for_update=True)
    if deposit_state(record) != "awaiting_payment" or record.work_order.status == "cancelled":
        raise HTTPException(status_code=409, detail="Bu teklif kapora kaydına açık değil")
    if expected_amount is not None and expected_amount != record.deposit_required:
        raise HTTPException(status_code=409, detail="Tahsil edilen tutar teklifin kapora tutarıyla eşleşmeli")
    reference = (reference or "").strip() or None
    if method == "bank_transfer" and reference is None:
        raise HTTPException(status_code=422, detail="Banka transferinin işlem referansını girin")
    note = note.strip()
    if len(note) < 3:
        raise HTTPException(status_code=422, detail="Kapora tahsilatı için açıklama girin")
    collect_estimate_deposit(
        record, db, method=method, note=note, reference=reference, actor_id=request.state.user.id,
    )
    db.commit()
    return estimate_read(record)


@app.post(f"{settings.api_prefix}/estimates/{{estimate_id}}/cash-deposit", response_model=schemas.EstimateRead)
def record_cash_deposit(
    estimate_id: uuid.UUID, payload: schemas.CashDepositRequest,
    request: Request, db: Session = Depends(get_db),
) -> schemas.EstimateRead:
    return record_manual_deposit(estimate_id, request, db, method="cash", note=payload.note)


@app.post(f"{settings.api_prefix}/estimates/{{estimate_id}}/deposit", response_model=schemas.EstimateRead)
def record_estimate_deposit(
    estimate_id: uuid.UUID, payload: schemas.ManualDepositRequest,
    request: Request, db: Session = Depends(get_db),
) -> schemas.EstimateRead:
    return record_manual_deposit(
        estimate_id, request, db, method=payload.method, note=payload.note,
        expected_amount=payload.amount, reference=payload.reference,
    )


def customer_payment_target(
    record: models.Estimate, stage: str, db: Session
) -> tuple[models.Invoice | None, Decimal, datetime | None]:
    if stage == "deposit":
        if deposit_state(record) != "awaiting_payment" or record.work_order.status == "cancelled":
            raise HTTPException(status_code=409, detail="Bu teklif kapora ödemesine açık değil")
        return None, record.deposit_required, record.deposit_due_at

    if record.status != "converted" or record.work_order.status != "completed" or not record.converted_invoice_id:
        raise HTTPException(status_code=409, detail="Kalan tutar, onarım tamamlandıktan ve fatura oluşturulduktan sonra ödenebilir")
    invoice = get_invoice_or_404(record.converted_invoice_id, record.owner_id, db, lock_for_update=True)
    require_no_pending_extra(db, invoice.id)
    balance = finance.balance_due(invoice)
    if invoice.status == "cancelled" or balance <= 0:
        raise HTTPException(status_code=409, detail="Ödenebilir fatura bakiyesi bulunamadı")
    return invoice, balance, None


@app.post(
    f"{settings.api_prefix}/public/estimates/{{estimate_id}}/payment/start",
    dependencies=[Depends(require_test_card_payments)],
    response_model=schemas.CardPaymentStartResponse,
    status_code=status.HTTP_201_CREATED,
)
def start_customer_payment(
    estimate_id: uuid.UUID,
    payload: schemas.CustomerPaymentStart,
    request: Request,
    db: Session = Depends(get_db),
) -> schemas.CardPaymentStartResponse:
    record = public_estimate_or_404(estimate_id, payload.token, db, request, lock_for_update=True)
    invoice, amount, deadline = customer_payment_target(record, payload.stage, db)
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=settings.test_3d_expiry_minutes)
    if deadline is not None:
        expires_at = min(expires_at, deadline if deadline.tzinfo else deadline.replace(tzinfo=timezone.utc))
    raw_token, hashed_token = test_bank.create_token()
    challenge = models.CardPaymentChallenge(
        owner_id=record.owner_id,
        estimate_id=record.id,
        invoice_id=invoice.id if invoice else None,
        token_hash=hashed_token,
        amount=amount,
        card_last4="4242",
        expires_at=expires_at,
    )
    db.add(challenge)
    db.flush()
    auth.add_audit_event(
        db, record.owner_id, "card_payment.challenge_started",
        entity_type="card_payment_challenge", entity_id=challenge.id,
        event_data={"estimate_number": record.estimate_number, "amount": str(amount), "stage": payload.stage},
    )
    db.commit()
    return schemas.CardPaymentStartResponse(
        challenge_id=challenge.id,
        expires_at=challenge.expires_at,
        redirect_url=(
            f"/test-bank/3d?challenge_id={challenge.id}&estimate_id={record.id}"
            f"#token={raw_token}&estimate_token={payload.token or ''}"
        ),
    )


def get_customer_challenge(
    estimate_id: uuid.UUID,
    challenge_id: uuid.UUID,
    payload: schemas.CustomerChallengeAccess,
    db: Session,
    request: Request,
) -> tuple[models.Estimate, models.CardPaymentChallenge]:
    record = public_estimate_or_404(estimate_id, payload.token, db, request, lock_for_update=True)
    challenge = db.scalar(
        select(models.CardPaymentChallenge)
        .where(
            models.CardPaymentChallenge.id == challenge_id,
            models.CardPaymentChallenge.estimate_id == record.id,
        )
        .with_for_update()
    )
    if challenge is None or not test_bank.token_matches(payload.challenge_token, challenge.token_hash):
        raise HTTPException(status_code=404, detail="3D Secure işlemi bulunamadı")
    if challenge.status == "pending" and test_bank.is_expired(challenge.expires_at):
        challenge.status = "expired"
    return record, challenge


@app.post(
    f"{settings.api_prefix}/public/estimates/{{estimate_id}}/payment/{{challenge_id}}/details",
    dependencies=[Depends(require_test_card_payments)],
    response_model=schemas.CardChallengeRead,
)
def customer_challenge_details(
    estimate_id: uuid.UUID,
    challenge_id: uuid.UUID,
    payload: schemas.CustomerChallengeAccess,
    request: Request,
    db: Session = Depends(get_db),
) -> schemas.CardChallengeRead:
    record, challenge = get_customer_challenge(estimate_id, challenge_id, payload, db, request)
    response = schemas.CardChallengeRead(
        challenge_id=challenge.id,
        invoice_id=challenge.invoice_id,
        invoice_number=challenge.invoice.invoice_number if challenge.invoice else record.estimate_number,
        currency=record.currency,
        amount=challenge.amount,
        card_last4=challenge.card_last4,
        status=challenge.status,
        expires_at=challenge.expires_at,
        attempts_remaining=max(settings.test_3d_max_attempts - challenge.attempts, 0),
    )
    db.commit()
    return response


@app.post(
    f"{settings.api_prefix}/public/estimates/{{estimate_id}}/payment/{{challenge_id}}/verify",
    dependencies=[Depends(require_test_card_payments)],
    response_model=schemas.CardChallengeVerifyResponse,
)
def verify_customer_payment(
    estimate_id: uuid.UUID,
    challenge_id: uuid.UUID,
    payload: schemas.CustomerChallengeVerify,
    request: Request,
    db: Session = Depends(get_db),
) -> schemas.CardChallengeVerifyResponse:
    record, challenge = get_customer_challenge(estimate_id, challenge_id, payload, db, request)
    message = "3D Secure işlemi artık tamamlanamaz"
    if challenge.status == "pending" and payload.code != settings.test_3d_secure_code:
        challenge.attempts += 1
        if challenge.attempts >= settings.test_3d_max_attempts:
            challenge.status = "failed"
        message = "Doğrulama kodu hatalı"
    elif challenge.status == "pending":
        stage = "balance" if challenge.invoice_id else "deposit"
        try:
            invoice, amount, _ = customer_payment_target(record, stage, db)
        except HTTPException as exc:
            challenge.status = "failed"
            message = str(exc.detail)
        else:
            if amount != challenge.amount or (invoice and invoice.id != challenge.invoice_id):
                challenge.status = "failed"
                message = "Ödenecek tutar değişti. Yeni ödeme işlemi başlatın"
            else:
                reference = f"3DS-{challenge.id.hex[:10].upper()}"
                if invoice:
                    payment = models.Payment(
                        amount=amount, method="test_card", reference=reference,
                        notes="Müşteri bağlantısından yapılan test ödemesi",
                    )
                    apply_invoice_payment(db, invoice, payment)
                    db.flush()
                    auth.add_audit_event(
                        db, record.owner_id, "card_payment.succeeded",
                        entity_type="payment", entity_id=payment.id,
                        event_data={"invoice_number": invoice.invoice_number, "amount": str(amount)},
                    )
                else:
                    collect_estimate_deposit(record, db, method="test_card", reference=reference)
                challenge.status = "succeeded"
                challenge.completed_at = datetime.now(timezone.utc)

    succeeded = challenge.status == "succeeded"
    response = schemas.CardChallengeVerifyResponse(
        status=challenge.status,
        message="Test ödemesi tamamlandı" if succeeded else message,
        attempts_remaining=max(settings.test_3d_max_attempts - challenge.attempts, 0),
        redirect_url=(f"/estimate-approval/{record.id}" + (f"#token={payload.token}" if payload.token else "")) if succeeded else None,
    )
    db.commit()
    return response


@app.post(
    f"{settings.api_prefix}/estimates/{{estimate_id}}/extras",
    response_model=schemas.EstimateRead,
    status_code=status.HTTP_201_CREATED,
)
def request_estimate_extra(
    estimate_id: uuid.UUID, payload: schemas.EstimateExtraCreate,
    request: Request, db: Session = Depends(get_db),
):
    user_id = request.state.owner_id
    record = get_estimate_or_404(estimate_id, user_id, db, lock_for_update=True)
    if not can_request_extra(record):
        raise HTTPException(status_code=409, detail="Ek masraf için ödenmiş kapora ve açık bir iş emri gerekir")
    approved = [item for item in record.extras if item.status == "approved"]
    if len(record.line_items) + len(approved) >= 100:
        raise HTTPException(status_code=409, detail="Teklif en fazla 100 onaylı kalem içerebilir")
    description, reason = payload.description.strip(), payload.reason.strip()
    if len(description) < 2 or len(reason) < 3:
        raise HTTPException(status_code=422, detail="Ek masraf açıklaması ve gerekçesi gerekli")
    line_total = finance.money(payload.quantity * payload.unit_price)
    if not 0 < line_total <= 100_000_000:
        raise HTTPException(status_code=422, detail="Ek masraf tutarı izin verilen aralıkta olmalı")
    if payload.inventory_part_id:
        part = get_inventory_part_or_404(payload.inventory_part_id, user_id, db)
        if payload.item_type != "part" or not part.active:
            raise HTTPException(status_code=422, detail="Etkin bir stok parçası seçin")
    if record.converted_invoice_id:
        invoice = get_invoice_or_404(record.converted_invoice_id, user_id, db, lock_for_update=True)
        if invoice.status == "cancelled":
            raise HTTPException(status_code=409, detail="İptal edilmiş fatura güncellenemez")
    previous_extras = tuple((item.line_total, item.tax_rate) for item in approved)
    tax_rate = record.tax_rate if payload.tax_rate is None else payload.tax_rate
    old_tax = sum(group.tax_amount for group in estimate_tax_breakdown(record, previous_extras))
    new_tax = sum(group.tax_amount for group in estimate_tax_breakdown(record, (*previous_extras, (line_total, tax_rate))))
    charged_amount = line_total + new_tax - old_tax
    new_subtotal = record.subtotal + sum(item.line_total for item in approved) + line_total
    if max(new_subtotal, revised_estimate_total(record) + charged_amount) > finance.MAX_DOCUMENT_AMOUNT:
        raise HTTPException(status_code=422, detail="Yeni ara toplam veya teklif toplamı izin verilen tutarı aşıyor")
    extra = models.EstimateExtra(
        item_type=payload.item_type, inventory_part_id=payload.inventory_part_id,
        description=description, reason=reason, quantity=payload.quantity, unit_price=payload.unit_price,
        line_total=line_total, tax_rate=tax_rate, charged_amount=charged_amount, status="pending",
    )
    record.extras.append(extra)
    if record.converted_invoice_id and record.work_order.status == "completed":
        customer_portal.sync_pickup_notification(db, record.work_order)
    db.flush()
    auth.add_audit_event(
        db, user_id, "estimate.extra_requested", entity_type="estimate_extra", entity_id=extra.id,
        event_data={"estimate_number": record.estimate_number, "amount": str(charged_amount)},
    )
    db.commit()
    return estimate_read(record)


def find_extra(record: models.Estimate, extra_id: uuid.UUID) -> models.EstimateExtra:
    for item in record.extras:
        if item.id == extra_id:
            return item
    raise HTTPException(status_code=404, detail="Ek masraf kaydı bulunamadı")


@app.post(
    f"{settings.api_prefix}/estimates/{{estimate_id}}/extras/{{extra_id}}/withdraw",
    response_model=schemas.EstimateRead,
)
def withdraw_estimate_extra(
    estimate_id: uuid.UUID, extra_id: uuid.UUID, request: Request, db: Session = Depends(get_db)
):
    user_id = request.state.owner_id
    record = get_estimate_or_404(estimate_id, user_id, db, lock_for_update=True)
    extra = find_extra(record, extra_id)
    if extra.status not in {"pending", "withdrawn"}:
        raise HTTPException(status_code=409, detail="Yalnızca karar bekleyen ek masraf geri çekilebilir")
    if extra.status == "pending":
        extra.status = "withdrawn"
        extra.decided_at = datetime.now(timezone.utc)
        if record.converted_invoice_id and record.work_order.status == "completed":
            customer_portal.sync_pickup_notification(db, record.work_order)
        auth.add_audit_event(db, user_id, "estimate.extra_withdrawn", entity_type="estimate_extra", entity_id=extra.id)
        db.commit()
    return estimate_read(record)


@app.post(
    f"{settings.api_prefix}/public/estimates/{{estimate_id}}/extras/{{extra_id}}/decision",
    response_model=schemas.EstimatePublicRead,
)
def decide_estimate_extra(
    estimate_id: uuid.UUID, extra_id: uuid.UUID, payload: schemas.EstimatePublicDecision,
    request: Request, db: Session = Depends(get_db),
):
    record = public_estimate_or_404(estimate_id, payload.token, db, request, lock_for_update=True)
    extra = find_extra(record, extra_id)
    if extra.status != payload.decision:
        if (
            extra.status != "pending" or record.status not in {"approved", "converted"}
            or record.work_order.status == "cancelled" or record.work_order.delivered_at
            or deposit_state(record) != "paid"
        ):
            raise HTTPException(status_code=409, detail="Bu ek masraf artık yanıtlanamaz")
        if payload.decision == "approved" and not record.converted_invoice_id:
            stock_allocation.reserve(db, record, extra=extra)
        elif payload.decision == "approved":
            invoice = get_invoice_or_404(record.converted_invoice_id, record.owner_id, db, lock_for_update=True)
            if invoice.status == "cancelled":
                raise HTTPException(status_code=409, detail="İptal edilmiş fatura güncellenemez")
            item = schemas.InvoiceLineCreate(
                item_type=extra.item_type, inventory_part_id=extra.inventory_part_id,
                description=extra.description, quantity=extra.quantity, unit_price=extra.unit_price,
                tax_rate=extra.tax_rate,
            )
            line = models.InvoiceLineItem(
                **item.model_dump(), line_total=extra.line_total, discount_eligible=False,
            )
            apply_invoice_stock(db, invoice, [line])
            invoice.line_items.append(line)
            invoice.subtotal += extra.line_total
            invoice.tax_amount += extra.charged_amount - extra.line_total
            invoice.total_amount += extra.charged_amount
            finance.update_status(invoice)
        extra.status = payload.decision
        extra.decided_at = datetime.now(timezone.utc)
        if record.converted_invoice_id and record.work_order.status == "completed":
            customer_portal.sync_pickup_notification(db, record.work_order)
        auth.add_audit_event(
            db, record.owner_id, f"estimate.extra_{payload.decision}",
            entity_type="estimate_extra", entity_id=extra.id,
            event_data={"amount": str(extra.charged_amount)},
        )
        db.commit()
    workshop = db.scalar(select(models.User.workshop_name).where(models.User.id == record.owner_id))
    return public_estimate_read(record, workshop or "Akıllı Oto Servis")


def return_cancelled_invoice_parts(db: Session, invoice: models.Invoice, reason: str) -> None:
    quantities = dict(db.execute(
        select(models.StockMovement.part_id, func.sum(models.StockMovement.quantity_delta))
        .where(
            models.StockMovement.reference_type == "invoice", models.StockMovement.reference_id == invoice.id,
            models.StockMovement.movement_type == "invoice_sale",
        )
        .group_by(models.StockMovement.part_id)
    ).all())
    if not quantities:
        return
    parts = db.scalars(
        select(models.InventoryPart)
        .where(models.InventoryPart.owner_id == invoice.owner_id, models.InventoryPart.id.in_(quantities))
        .order_by(models.InventoryPart.id).with_for_update()
    ).all()
    for part in parts:
        delta, balance = inventory.apply_movement(part.stock_quantity, "stock_in", -quantities[part.id])
        part.stock_quantity = balance
        db.add(models.StockMovement(
            part_id=part.id, created_by_id=invoice.owner_id, movement_type="stock_in",
            quantity_delta=delta, balance_after=balance, reference_type="invoice_refund",
            reference_id=invoice.id, notes=reason,
            created_at=datetime.now(timezone.utc),
        ))


@app.post(
    f"{settings.api_prefix}/estimates/{{estimate_id}}/cancel-and-refund",
    response_model=schemas.EstimateRead,
)
def cancel_and_refund_deposit(
    estimate_id: uuid.UUID, payload: schemas.DepositRefundCreate, request: Request,
    db: Session = Depends(get_db),
):
    user_id = request.state.owner_id
    record = get_estimate_or_404(estimate_id, user_id, db, lock_for_update=True)
    if record.deposit and record.deposit.refund:
        return estimate_read(record)
    invoice = (
        get_invoice_or_404(record.converted_invoice_id, user_id, db, lock_for_update=True)
        if record.converted_invoice_id else None
    )
    if not can_refund_deposit(record):
        raise HTTPException(status_code=409, detail="Kapora iadesi teslim öncesinde ve yalnızca kapora tahsil edilmiş işler için kaydedilebilir")
    is_test_refund = record.deposit.method == "test_card"
    if not is_test_refund and not payload.manual_refund_confirmed:
        raise HTTPException(status_code=422, detail="İade kaydı için paranın müşteriye iade edildiğini doğrulayın")
    reason = payload.reason.strip()
    if len(reason) < 3:
        raise HTTPException(status_code=422, detail="İade gerekçesi gerekli")
    refund = models.DepositRefund(
        amount=record.deposit.amount, reason=reason,
        reference=f"{'TEST-REF' if is_test_refund else 'REF'}-{uuid.uuid4().hex.upper()[:24]}",
    )
    record.deposit.refund = refund
    if invoice:
        if payload.return_unused_parts:
            return_cancelled_invoice_parts(db, invoice, reason)
        invoice.status = "cancelled"
    record.status = "cancelled"
    stock_allocation.release(db, [record.id])
    if record.work_order.repair_timer_since:
        repair_timer.move(db, record.work_order, datetime.now(timezone.utc), "stop")
    previous_status = customer_portal.order_status(record.work_order)
    record.work_order.status = "cancelled"
    record.work_order.completed_at = None
    record.work_order.repair_delay_reason = None
    customer_portal.notify_service_status_change(db, record.work_order, previous_status)
    if previous_status == "completed":
        customer_portal.sync_pickup_notification(db, record.work_order)
    db.execute(
        update(models.Appointment)
        .where(
            models.Appointment.work_order_id == record.work_order_id,
            models.Appointment.status.in_(("scheduled", "confirmed", "checked_in", "in_service")),
        )
        .values(status="cancelled")
    )
    for item in record.extras:
        if item.status == "pending":
            item.status = "withdrawn"
            item.decided_at = datetime.now(timezone.utc)
    db.flush()
    auth.add_audit_event(
        db, user_id, "estimate.deposit_refunded", entity_type="deposit_refund", entity_id=refund.id,
        event_data={
            "estimate_number": record.estimate_number, "payment_id": str(record.deposit.id),
            "amount": str(refund.amount), "reference": refund.reference,
            "return_unused_parts": payload.return_unused_parts,
        },
    )
    db.commit()
    return estimate_read(record)


@app.post(
    f"{settings.api_prefix}/estimates/{{estimate_id}}/invoice",
    response_model=schemas.InvoiceRead,
    status_code=status.HTTP_201_CREATED,
)
def convert_estimate_to_invoice(
    estimate_id: uuid.UUID,
    payload: schemas.EstimateConvertRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> schemas.InvoiceRead:
    estimate_record = get_estimate_or_404(
        estimate_id, request.state.owner_id, db, lock_for_update=True
    )
    if estimate_record.status != "approved":
        raise HTTPException(status_code=409, detail="Yalnızca onaylanmış teklif faturaya dönüştürülebilir")
    if estimate_record.work_order.status == "cancelled":
        raise HTTPException(status_code=409, detail="İptal edilmiş iş emrinin teklifi faturaya dönüştürülemez")
    require_repair_clearance(estimate_record)
    if has_pending_extra(estimate_record):
        raise HTTPException(status_code=409, detail="Ek masraf kararı tamamlanmadan fatura oluşturulamaz")
    invoice_payload = schemas.InvoiceCreate(
        line_items=[
            schemas.InvoiceLineCreate(
                item_type=item.item_type,
                inventory_part_id=item.inventory_part_id,
                description=item.description,
                quantity=item.quantity,
                unit_price=item.unit_price,
                tax_rate=item.tax_rate,
            )
            for item in [
                *estimate_record.line_items,
                *(extra for extra in estimate_record.extras if extra.status == "approved"),
            ]
        ],
        discount_amount=estimate_record.discount_amount,
        tax_rate=estimate_record.tax_rate,
        notes=(
            f"{estimate_record.estimate_number} numaralı onaylı tekliften oluşturuldu."
            + (f" {estimate_record.notes}" if estimate_record.notes else "")
        )[:2000],
        due_date=payload.due_date,
    )
    invoice, stock_part_count = build_invoice_record(
        work_order=estimate_record.work_order,
        payload=invoice_payload,
        user_id=request.state.owner_id,
        db=db,
        base_line_count=len(estimate_record.line_items),
        estimate_id=estimate_record.id,
    )
    estimate_record.status = "converted"
    estimate_record.converted_invoice_id = invoice.id
    if estimate_record.deposit is not None:
        invoice.payments.append(estimate_record.deposit)
        finance.update_status(invoice)
    try:
        if estimate_record.work_order.status == "completed":
            customer_portal.sync_pickup_notification(db, estimate_record.work_order)
        else:
            db.flush()
        auth.add_audit_event(
            db,
            request.state.owner_id,
            "estimate.converted",
            entity_type="estimate",
            entity_id=estimate_record.id,
            event_data={
                "estimate_number": estimate_record.estimate_number,
                "invoice_id": str(invoice.id),
            },
        )
        auth.add_audit_event(
            db,
            request.state.owner_id,
            "invoice.created",
            entity_type="invoice",
            entity_id=invoice.id,
            event_data={
                "invoice_number": invoice.invoice_number,
                "total": str(invoice.total_amount),
                "stock_part_count": stock_part_count,
                "source_estimate_id": str(estimate_record.id),
            },
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Bu iş emri için zaten fatura oluşturulmuş") from exc
    return finance.to_read(get_invoice_or_404(invoice.id, request.state.owner_id, db))

