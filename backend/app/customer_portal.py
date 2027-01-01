"""Customer accounts and saved access to existing service and offer pages."""

import logging
import secrets
import smtplib
import uuid
from base64 import urlsafe_b64encode
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from hashlib import sha256
from typing import Annotated, Literal
from unicodedata import normalize

from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, EmailStr, Field, StringConstraints, model_validator
from sqlalchemy import and_, case, delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload, selectinload

from app import auth, customer_tracking, estimate, finance, models, schemas, vehicle_history_pdf
from app.config import settings
from app.database import get_db

router = APIRouter(prefix=f"{settings.api_prefix}/customer")
logger = logging.getLogger(__name__)
COOKIE_NAME = "autoservis_customer_portal_session"
LEGACY_COOKIE_NAME = "autoservis_customer_session"
LinkKind = Literal["tracking", "estimate"]
NoticeKind = Literal["estimate", "invoice", "payment", "service", "delivery", "pickup", "archive"]


class NoticeFilterValues(BaseModel):
    search: Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)] = ""
    notice_type: Literal["all", "estimate", "invoice", "payment", "service", "delivery", "pickup"] = "all"
    read_status: Literal["all", "read", "unread"] = "all"
    start: date | None = None
    end: date | None = None

    @model_validator(mode="after")
    def validate_selection(self):
        if self.start and self.end and self.start > self.end:
            raise ValueError("Başlangıç tarihi bitiş tarihinden sonra olamaz")
        if not (self.search or self.start or self.end or self.notice_type != "all" or self.read_status != "all"):
            raise ValueError("Kaydetmek için en az bir filtre seçin")
        return self


class SaveNoticeFilter(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    filters: NoticeFilterValues


class SavedNoticeFilter(SaveNoticeFilter):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    is_default: bool


class NoticeFilterDefault(BaseModel):
    is_default: bool


class CustomerCodeRequest(BaseModel):
    email: EmailStr
    language: schemas.Language = "tr"


class CustomerCodeVerification(CustomerCodeRequest):
    code: str = Field(pattern=r"^[0-9]{6}$")


class CustomerProfile(BaseModel):
    email: EmailStr


class SaveLink(schemas.EstimatePublicAccess):
    token: str = Field(min_length=32, max_length=200)
    kind: LinkKind
    resource_id: uuid.UUID


class SavedLink(BaseModel):
    id: uuid.UUID
    kind: LinkKind
    available: bool = False
    vehicle: str | None = None
    vehicle_code: str | None = None
    workshop: str | None = None
    reference: str | None = None
    status: str | None = None


class OpenedLink(BaseModel):
    path: str


class CustomerVisit(BaseModel):
    id: uuid.UUID
    reference: str
    status: schemas.CustomerServiceStatus
    created_at: schemas.UtcTimestamp


class CustomerNoticeReadState(BaseModel):
    read_at: schemas.UtcTimestamp | None


class CustomerServiceStatusNotice(CustomerNoticeReadState):
    id: uuid.UUID
    work_order_id: uuid.UUID
    reference: str
    workshop: str
    status: schemas.CustomerServiceStatus
    changed_at: schemas.UtcTimestamp


class CustomerDeliveryPlanNotice(CustomerNoticeReadState):
    id: uuid.UUID
    work_order_id: uuid.UUID
    reference: str
    workshop: str
    expected_delivery_on: date | None
    expected_delivery_time: time | None
    changed_at: schemas.UtcTimestamp


class CustomerPickupNotice(CustomerNoticeReadState):
    id: uuid.UUID
    work_order_id: uuid.UUID
    reference: str
    workshop: str
    ready_at: schemas.UtcTimestamp


class ArchivedCustomerNotice(BaseModel):
    id: uuid.UUID
    kind: Literal["estimate", "delivery", "pickup"]
    work_order_id: uuid.UUID
    estimate_id: uuid.UUID | None
    reference: str
    workshop: str
    occurred_at: schemas.UtcTimestamp
    read_at: schemas.UtcTimestamp | None


class CustomerEstimate(BaseModel):
    id: uuid.UUID
    number: str
    status: str
    can_respond: bool
    total: Decimal
    currency: str
    created_at: schemas.UtcTimestamp


class CustomerEstimateNotice(CustomerNoticeReadState):
    estimate_id: uuid.UUID
    estimate_number: str
    workshop: str
    shared_at: schemas.UtcTimestamp


class CustomerInvoice(BaseModel):
    id: uuid.UUID
    number: str
    status: schemas.InvoiceStatus
    total: Decimal
    paid: Decimal
    balance_due: Decimal
    currency: str
    issued_at: schemas.UtcTimestamp
    due_date: date | None


class CustomerInvoiceNotice(CustomerNoticeReadState):
    invoice_id: uuid.UUID
    invoice_number: str
    workshop: str
    issued_at: schemas.UtcTimestamp


class CustomerInvoicePaymentNotice(CustomerNoticeReadState):
    payment_id: uuid.UUID
    invoice_id: uuid.UUID
    invoice_number: str
    workshop: str
    amount: Decimal
    balance_due: Decimal
    currency: str
    recorded_at: schemas.UtcTimestamp


class CustomerInvoiceLine(BaseModel):
    id: uuid.UUID
    description: str
    quantity: Decimal
    unit_price: Decimal
    line_total: Decimal
    tax_rate: Decimal


class CustomerInvoiceDetails(CustomerInvoice):
    workshop: str
    vehicle: str
    vehicle_code: str
    line_items: list[CustomerInvoiceLine]
    tax_breakdown: list[schemas.TaxBreakdown]


class CustomerVehicle(BaseModel):
    id: uuid.UUID
    code: str
    description: str
    workshop: str
    visits: list[CustomerVisit] = Field(default_factory=list)
    estimates: list[CustomerEstimate] = Field(default_factory=list)
    invoices: list[CustomerInvoice] = Field(default_factory=list)


def session_digest(token: str) -> str:
    return sha256(token.encode()).hexdigest()


def customer_for_token(db: Session, token: str | None) -> models.CustomerAccount | None:
    return db.scalar(
        select(models.CustomerAccount).join(models.CustomerSession).where(
            models.CustomerSession.token_hash == session_digest(token),
            models.CustomerSession.expires_at > datetime.now(timezone.utc),
        )
    ) if token else None


def require_customer(request: Request, db: Session = Depends(get_db)) -> models.CustomerAccount:
    account = customer_for_token(db, request.cookies.get(COOKIE_NAME) or request.cookies.get(LEGACY_COOKIE_NAME))
    if account is None:
        raise HTTPException(status_code=401, detail="Müşteri oturumu açmanız gerekiyor")
    return account


def set_customer_cookie(response: Response, token: str, max_age: int) -> None:
    response.delete_cookie(LEGACY_COOKIE_NAME, path=router.prefix, secure=settings.auth_cookie_secure, httponly=True)
    response.set_cookie(
        COOKIE_NAME, token, max_age=max_age,
        httponly=True, secure=settings.auth_cookie_secure, samesite="lax", path=settings.api_prefix,
    )


def order_status(order: models.WorkOrder) -> str:
    if order.status == "cancelled":
        return "cancelled"
    if order.delivered_at:
        return "delivered"
    return "received" if order.status == "draft" else order.status


def notify_service_status_change(db: Session, order: models.WorkOrder, previous_status: str) -> None:
    status = order_status(order)
    if order.customer_email is None or status == previous_status:
        return
    db.add(models.CustomerServiceStatusNotification(
        work_order_id=order.id, recipient_email=order.customer_email, status=status,
        changed_at=datetime.now(timezone.utc),
    ))


def archive_notice_history(
    db: Session, kind: str, work_order_id: uuid.UUID, recipient_email: str, occurred_at: datetime,
    read_at: datetime | None, keep_in_history: bool, *, estimate_id: uuid.UUID | None = None,
) -> None:
    if read_at is not None or keep_in_history:
        db.add(models.ArchivedCustomerNotification(
            kind=kind, work_order_id=work_order_id, estimate_id=estimate_id,
            recipient_email=recipient_email, occurred_at=occurred_at, read_at=read_at,
        ))


def archived_notices_for_customer(email: str, *columns):
    notice, order = models.ArchivedCustomerNotification, models.WorkOrder
    return (
        select(*columns).select_from(notice).join(order, order.id == notice.work_order_id)
        .where(notice.recipient_email == email, order.customer_email == email)
    )


@router.get("/archived-notifications", response_model=list[ArchivedCustomerNotice])
def list_archived_notifications(response: Response, account: models.CustomerAccount = Depends(require_customer),
                                db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "private, no-store"
    notice, order, offer = models.ArchivedCustomerNotification, models.WorkOrder, models.Estimate
    rows = db.execute(
        archived_notices_for_customer(account.email, notice, offer.estimate_number, models.User.workshop_name)
        .join(order.vehicle)
        .outerjoin(offer, offer.id == notice.estimate_id)
        .outerjoin(models.User, models.User.id == models.Vehicle.owner_id)
        .order_by(notice.occurred_at.desc(), notice.id)
    )
    return [
        ArchivedCustomerNotice(
            id=record.id, kind=record.kind, work_order_id=record.work_order_id, estimate_id=record.estimate_id,
            reference=number or vehicle_history_pdf.order_code(record.work_order_id), workshop=workshop or "Akıllı Oto Servis",
            occurred_at=record.occurred_at, read_at=record.read_at,
        )
        for record, number, workshop in rows
    ]


@router.patch("/archived-notifications/{notice_id}/read", status_code=204)
def read_archived_notification(notice_id: uuid.UUID, account: models.CustomerAccount = Depends(require_customer),
                               db: Session = Depends(get_db)):
    notice = models.ArchivedCustomerNotification
    accessible = archived_notices_for_customer(account.email, notice.id)
    marked = db.scalar(update(notice).where(
        notice.id == notice_id, notice.id.in_(accessible),
    ).values(read_at=func.coalesce(notice.read_at, datetime.now(timezone.utc))).returning(notice.id))
    if marked is None:
        raise HTTPException(status_code=404, detail="Bildirim bulunamadı")
    db.commit()


def service_status_notices_for_customer(email: str, *columns):
    notice, order = models.CustomerServiceStatusNotification, models.WorkOrder
    return (
        select(*columns).select_from(notice).join(order, order.id == notice.work_order_id)
        .where(notice.recipient_email == email, order.customer_email == email)
    )


@router.get("/service-status-notifications", response_model=list[CustomerServiceStatusNotice])
def list_service_status_notifications(response: Response, include_read: bool = False, account: models.CustomerAccount = Depends(require_customer),
                                      db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "private, no-store"
    notice = models.CustomerServiceStatusNotification
    query = service_status_notices_for_customer(
        account.email, notice.id, notice.work_order_id, notice.status, notice.changed_at, notice.read_at, models.User.workshop_name,
    ).join(models.WorkOrder.vehicle).outerjoin(models.User, models.User.id == models.Vehicle.owner_id)
    if not include_read:
        query = query.where(notice.read_at.is_(None))
    rows = db.execute(query.order_by(notice.changed_at.desc(), notice.id))
    return [
        CustomerServiceStatusNotice(
            id=row.id, work_order_id=row.work_order_id, reference=vehicle_history_pdf.order_code(row.work_order_id),
            workshop=row.workshop_name or "Akıllı Oto Servis", status=row.status, changed_at=row.changed_at, read_at=row.read_at,
        )
        for row in rows
    ]


@router.patch("/service-status-notifications/{notice_id}/read", status_code=204)
def read_service_status_notification(notice_id: uuid.UUID, account: models.CustomerAccount = Depends(require_customer),
                                     db: Session = Depends(get_db)):
    notice, order = models.CustomerServiceStatusNotification, models.WorkOrder
    record = db.scalar(service_status_notices_for_customer(account.email, notice).where(notice.id == notice_id)
                       .with_for_update(of=(order, notice)))
    if record is None:
        raise HTTPException(status_code=404, detail="Servis durumu bildirimi bulunamadı")
    if record.read_at is None:
        record.read_at = datetime.now(timezone.utc)
        db.commit()


def notify_delivery_plan_change(db: Session, order: models.WorkOrder, *, shared: bool, changed_at: datetime) -> None:
    notice = models.CustomerDeliveryPlanNotification
    current = db.scalar(select(notice).where(notice.work_order_id == order.id).with_for_update())
    if current is not None:
        archive_notice_history(
            db, "delivery", order.id, current.recipient_email, current.changed_at, current.read_at, current.keep_in_history,
        )
        db.delete(current)
        db.flush()
    if shared and order.customer_email is not None:
        db.add(notice(work_order_id=order.id, recipient_email=order.customer_email, changed_at=changed_at))


def delivery_plan_notices_for_customer(email: str, *columns, include_read: bool = False):
    notice, order = models.CustomerDeliveryPlanNotification, models.WorkOrder
    active = and_(
        order.delivered_at.is_(None), order.status != "cancelled",
        order.customer_show_delivery_date.is_(True), order.expected_delivery_on.is_not(None),
    )
    visibility = active | notice.keep_in_history
    if include_read:
        visibility |= notice.read_at.is_not(None)
    return (
        select(*columns).select_from(notice).join(order, order.id == notice.work_order_id)
        .where(notice.recipient_email == email, order.customer_email == email, visibility)
    )


@router.get("/delivery-plan-notifications", response_model=list[CustomerDeliveryPlanNotice])
def list_delivery_plan_notifications(response: Response, include_read: bool = False, account: models.CustomerAccount = Depends(require_customer),
                                     db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "private, no-store"
    notice, order = models.CustomerDeliveryPlanNotification, models.WorkOrder
    show_date = and_(order.delivered_at.is_(None), order.status != "cancelled", order.customer_show_delivery_date.is_(True))
    query = delivery_plan_notices_for_customer(
        account.email, notice.id, notice.work_order_id, notice.changed_at, notice.read_at, models.User.workshop_name,
        case((show_date, order.expected_delivery_on)).label("expected_delivery_on"),
        case((and_(show_date, order.customer_show_delivery_time.is_(True)), order.expected_delivery_time)).label("expected_delivery_time"),
        include_read=include_read,
    ).join(order.vehicle).outerjoin(models.User, models.User.id == models.Vehicle.owner_id)
    if not include_read:
        query = query.where(notice.read_at.is_(None))
    rows = db.execute(query.order_by(notice.changed_at.desc(), notice.id))
    return [
        CustomerDeliveryPlanNotice(
            id=row.id, work_order_id=row.work_order_id, reference=vehicle_history_pdf.order_code(row.work_order_id),
            workshop=row.workshop_name or "Akıllı Oto Servis", expected_delivery_on=row.expected_delivery_on,
            expected_delivery_time=row.expected_delivery_time, changed_at=row.changed_at, read_at=row.read_at,
        )
        for row in rows
    ]


@router.patch("/delivery-plan-notifications/{notice_id}/read", status_code=204)
def read_delivery_plan_notification(notice_id: uuid.UUID, account: models.CustomerAccount = Depends(require_customer),
                                    db: Session = Depends(get_db)):
    notice = models.CustomerDeliveryPlanNotification
    accessible = delivery_plan_notices_for_customer(account.email, notice.id)
    marked = db.scalar(update(notice).where(
        notice.id == notice_id, notice.id.in_(accessible),
    ).values(read_at=func.coalesce(notice.read_at, datetime.now(timezone.utc))).returning(notice.id))
    if marked is None:
        raise HTTPException(status_code=404, detail="Teslim planı bildirimi bulunamadı")
    db.commit()


def sync_pickup_notification(db: Session, order: models.WorkOrder) -> None:
    """Refresh readiness after an update under the work order lock."""
    db.flush()
    notice = models.CustomerPickupNotification
    current = db.scalar(select(notice).where(notice.work_order_id == order.id).with_for_update())
    email = order.customer_email
    ready = bool(email and db.scalar(select(models.WorkOrder.id).where(
        models.WorkOrder.id == order.id, finance.pickup_ready_condition(),
    )))
    if current is not None and (not ready or current.recipient_email != email):
        archive_notice_history(
            db, "pickup", order.id, current.recipient_email, current.ready_at, current.read_at, current.keep_in_history,
        )
        db.delete(current)
        db.flush()
        current = None
    if ready and current is None:
        db.add(notice(work_order_id=order.id, recipient_email=email, ready_at=datetime.now(timezone.utc)))


def pickup_notices_for_customer(email: str, *columns):
    notice, order = models.CustomerPickupNotification, models.WorkOrder
    return (
        select(*columns).select_from(notice).join(order, order.id == notice.work_order_id)
        .where(notice.recipient_email == email, order.customer_email == email,
               finance.pickup_ready_condition() | notice.keep_in_history)
    )


@router.get("/pickup-notifications", response_model=list[CustomerPickupNotice])
def list_pickup_notifications(response: Response, include_read: bool = False, account: models.CustomerAccount = Depends(require_customer),
                              db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "private, no-store"
    notice = models.CustomerPickupNotification
    query = pickup_notices_for_customer(
        account.email, notice.id, notice.work_order_id, notice.ready_at, notice.read_at, models.User.workshop_name,
    ).join(models.WorkOrder.vehicle).outerjoin(models.User, models.User.id == models.Vehicle.owner_id)
    if not include_read:
        query = query.where(notice.read_at.is_(None))
    rows = db.execute(query.order_by(notice.ready_at.desc(), notice.id))
    return [
        CustomerPickupNotice(
            id=row.id, work_order_id=row.work_order_id, reference=vehicle_history_pdf.order_code(row.work_order_id),
            ready_at=row.ready_at, workshop=row.workshop_name or "Akıllı Oto Servis", read_at=row.read_at,
        )
        for row in rows
    ]


@router.patch("/pickup-notifications/{notice_id}/read", status_code=204)
def read_pickup_notification(notice_id: uuid.UUID, account: models.CustomerAccount = Depends(require_customer),
                             db: Session = Depends(get_db)):
    notice = models.CustomerPickupNotification
    accessible = pickup_notices_for_customer(account.email, notice.id)
    marked = db.scalar(update(notice).where(
        notice.id == notice_id, notice.id.in_(accessible),
    ).values(read_at=func.coalesce(notice.read_at, datetime.now(timezone.utc))).returning(notice.id))
    if marked is None:
        raise HTTPException(status_code=404, detail="Teslime hazır bildirimi bulunamadı")
    db.commit()


def estimate_status(record: models.Estimate) -> str:
    return "expired" if record.status == "sent" and estimate.is_expired(record.approval_expires_at) else record.status


def shared_estimate_condition():
    return and_(models.Estimate.status != "draft", models.Estimate.approval_expires_at.is_not(None))


def notify_estimate_shared(db: Session, record: models.Estimate, *, resending: bool) -> None:
    email = record.work_order.customer_email
    if email is None:
        return
    notice = db.get(models.CustomerEstimateNotification, record.id, with_for_update=True)
    if notice is None:
        db.add(models.CustomerEstimateNotification(
            estimate_id=record.id, recipient_email=email, shared_at=datetime.now(timezone.utc),
        ))
    elif resending or notice.recipient_email != email:
        archive_notice_history(
            db, "estimate", record.work_order_id, notice.recipient_email, notice.shared_at, notice.read_at,
            notice.keep_in_history, estimate_id=record.id,
        )
        notice.recipient_email = email
        notice.shared_at = datetime.now(timezone.utc)
        notice.read_at = None
        notice.keep_in_history = False


def customer_estimate_notices(email: str, *, include_read: bool = False):
    notice, offer, order = models.CustomerEstimateNotification, models.Estimate, models.WorkOrder
    active = and_(order.status != "cancelled", order.delivered_at.is_(None),
                  offer.status == "sent", offer.approval_expires_at > datetime.now(timezone.utc))
    visibility = active | notice.keep_in_history
    if include_read:
        visibility |= notice.read_at.is_not(None)
    return (
        select(notice.estimate_id, offer.estimate_number, notice.shared_at, notice.read_at, models.User.workshop_name)
        .join(offer, offer.id == notice.estimate_id).join(offer.work_order)
        .join(models.User, models.User.id == offer.owner_id)
        .where(notice.recipient_email == email, order.customer_email == email, visibility)
    )


@router.get("/estimate-notifications", response_model=list[CustomerEstimateNotice])
def list_estimate_notifications(response: Response, include_read: bool = False, account: models.CustomerAccount = Depends(require_customer),
                                db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "private, no-store"
    notice = models.CustomerEstimateNotification
    query = customer_estimate_notices(account.email, include_read=include_read)
    if not include_read:
        query = query.where(notice.read_at.is_(None))
    rows = db.execute(query.order_by(notice.shared_at.desc(), notice.estimate_id))
    return [
        CustomerEstimateNotice(estimate_id=row.estimate_id, estimate_number=row.estimate_number,
                               workshop=row.workshop_name or "Akıllı Oto Servis", shared_at=row.shared_at, read_at=row.read_at)
        for row in rows
    ]


@router.patch("/estimate-notifications/{estimate_id}/read", status_code=204)
def read_estimate_notification(estimate_id: uuid.UUID, account: models.CustomerAccount = Depends(require_customer),
                               db: Session = Depends(get_db)):
    notice = models.CustomerEstimateNotification
    accessible = customer_estimate_notices(account.email).with_only_columns(notice.estimate_id)
    marked = db.scalar(update(notice).where(
        notice.estimate_id == estimate_id, notice.recipient_email == account.email, notice.estimate_id.in_(accessible),
    ).values(read_at=func.coalesce(notice.read_at, datetime.now(timezone.utc))).returning(notice.estimate_id))
    if marked is None:
        raise HTTPException(status_code=404, detail="Teklif bildirimi bulunamadı")
    db.commit()


def portal_order(db: Session, request: Request, order_id: uuid.UUID) -> models.WorkOrder:
    account = require_customer(request, db)
    order = db.scalar(select(models.WorkOrder).where(
        models.WorkOrder.id == order_id, models.WorkOrder.customer_email == account.email,
    ))
    if order is None:
        raise HTTPException(status_code=404, detail="Servis kaydı bulunamadı")
    return order


def invoices_for_customer(email: str, *columns):
    return (select(*columns).select_from(models.Invoice)
        .join(models.Invoice.work_order).join(models.WorkOrder.vehicle)
        .where(models.WorkOrder.customer_email == email, models.Invoice.owner_id == models.Vehicle.owner_id))


def invoice_notices_for_customer(email: str, *columns):
    notice, invoice = models.CustomerInvoiceNotification, models.Invoice
    return (
        invoices_for_customer(email, *columns).join(notice, notice.invoice_id == invoice.id)
        .where(notice.recipient_email == email)
    )


def customer_invoices(email: str):
    return invoices_for_customer(email, models.Invoice, models.WorkOrder.vehicle_id).options(selectinload(models.Invoice.payments))


def customer_invoice_or_404(db: Session, account: models.CustomerAccount, invoice_id: uuid.UUID) -> models.Invoice:
    invoice = db.scalar(customer_invoices(account.email).where(models.Invoice.id == invoice_id)
        .options(selectinload(models.Invoice.line_items))
        .with_for_update(of=(models.WorkOrder, models.Invoice)))
    if invoice is None:
        raise HTTPException(status_code=404, detail="Fatura bulunamadı")
    return invoice


def customer_invoice_summary(invoice: models.Invoice) -> CustomerInvoice:
    paid, balance = finance.payment_totals(invoice)
    return CustomerInvoice(
        id=invoice.id, number=invoice.invoice_number, status=invoice.status, total=invoice.total_amount,
        paid=paid, balance_due=balance, currency=invoice.currency, issued_at=invoice.issued_at, due_date=invoice.due_date,
    )


@router.get("/invoices/{invoice_id}", response_model=CustomerInvoiceDetails)
def customer_invoice_details(invoice_id: uuid.UUID, response: Response, account: models.CustomerAccount = Depends(require_customer),
                             db: Session = Depends(get_db)):
    invoice = customer_invoice_or_404(db, account, invoice_id)
    vehicle = invoice.work_order.vehicle
    workshop = db.scalar(select(models.User.workshop_name).where(models.User.id == invoice.owner_id))
    response.headers["Cache-Control"] = "private, no-store"
    return CustomerInvoiceDetails(
        **customer_invoice_summary(invoice).model_dump(),
        workshop=workshop or "Akıllı Oto Servis", vehicle=f"{vehicle.brand} {vehicle.model}", vehicle_code=vehicle.anonymous_code,
        line_items=[
            CustomerInvoiceLine(id=line.id, description=line.description, quantity=line.quantity,
                                unit_price=line.unit_price, line_total=line.line_total,
                                tax_rate=line.tax_rate if line.tax_rate is not None else invoice.tax_rate)
            for line in invoice.line_items
        ],
        tax_breakdown=finance.invoice_tax_breakdown(invoice),
    )


@router.get("/invoice-notifications", response_model=list[CustomerInvoiceNotice])
def list_invoice_notifications(response: Response, include_read: bool = False, account: models.CustomerAccount = Depends(require_customer),
                               db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "private, no-store"
    notice, invoice = models.CustomerInvoiceNotification, models.Invoice
    query = invoice_notices_for_customer(
        account.email, invoice.id, invoice.invoice_number, invoice.issued_at, models.User.workshop_name, notice.read_at,
    ).join(models.User, models.User.id == invoice.owner_id)
    if not include_read:
        query = query.where(notice.read_at.is_(None))
    rows = db.execute(query.order_by(invoice.issued_at.desc(), invoice.id))
    return [
        CustomerInvoiceNotice(invoice_id=invoice_id, invoice_number=number, issued_at=issued,
                              workshop=workshop or "Akıllı Oto Servis", read_at=read_at)
        for invoice_id, number, issued, workshop, read_at in rows
    ]


@router.patch("/invoice-notifications/{invoice_id}/read", status_code=204)
def read_invoice_notification(invoice_id: uuid.UUID, account: models.CustomerAccount = Depends(require_customer),
                              db: Session = Depends(get_db)):
    invoice = customer_invoice_or_404(db, account, invoice_id)
    notice = db.get(models.CustomerInvoiceNotification, invoice.id)
    if notice is None or notice.recipient_email != account.email:
        raise HTTPException(status_code=404, detail="Fatura bildirimi bulunamadı")
    if notice.read_at is None:
        notice.read_at = datetime.now(timezone.utc)
        db.commit()


def invoice_payment_notices_for_customer(email: str, *columns):
    invoice, payment, notice = models.Invoice, models.Payment, models.CustomerInvoicePaymentNotification
    return (
        invoices_for_customer(email, *columns)
        .join(payment, payment.invoice_id == invoice.id)
        .join(notice, notice.payment_id == payment.id)
        .where(notice.recipient_email == email)
    )


@router.get("/invoice-payment-notifications", response_model=list[CustomerInvoicePaymentNotice])
def list_invoice_payment_notifications(response: Response, include_read: bool = False, account: models.CustomerAccount = Depends(require_customer),
                                       db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "private, no-store"
    invoice, payment, notice = models.Invoice, models.Payment, models.CustomerInvoicePaymentNotification
    query = invoice_payment_notices_for_customer(
        account.email, notice.payment_id, invoice.id.label("invoice_id"), invoice.invoice_number,
        models.User.workshop_name, payment.amount, notice.balance_due, invoice.currency, notice.recorded_at, notice.read_at,
    ).join(models.User, models.User.id == invoice.owner_id)
    if not include_read:
        query = query.where(notice.read_at.is_(None))
    rows = db.execute(query.order_by(notice.recorded_at.desc(), notice.payment_id))
    return [
        CustomerInvoicePaymentNotice(
            payment_id=row.payment_id, invoice_id=row.invoice_id, invoice_number=row.invoice_number,
            workshop=row.workshop_name or "Akıllı Oto Servis",
            amount=row.amount, balance_due=row.balance_due, currency=row.currency, recorded_at=row.recorded_at, read_at=row.read_at,
        )
        for row in rows
    ]


@router.patch("/invoice-payment-notifications/{payment_id}/read", status_code=204)
def read_invoice_payment_notification(payment_id: uuid.UUID, account: models.CustomerAccount = Depends(require_customer),
                                      db: Session = Depends(get_db)):
    order, notice = models.WorkOrder, models.CustomerInvoicePaymentNotification
    record = db.scalar(
        invoice_payment_notices_for_customer(account.email, notice).where(notice.payment_id == payment_id)
        .with_for_update(of=(order, notice))
    )
    if record is None:
        raise HTTPException(status_code=404, detail="Ödeme bildirimi bulunamadı")
    if record.read_at is None:
        record.read_at = datetime.now(timezone.utc)
        db.commit()


def notification_scopes(email: str, *, include_read: bool = False):
    estimate, invoice, payment = (
        models.CustomerEstimateNotification, models.CustomerInvoiceNotification, models.CustomerInvoicePaymentNotification,
    )
    service, delivery, pickup = (
        models.CustomerServiceStatusNotification, models.CustomerDeliveryPlanNotification, models.CustomerPickupNotification,
    )
    archive = models.ArchivedCustomerNotification
    return {
        "estimate": (estimate, estimate.estimate_id,
                     customer_estimate_notices(email, include_read=include_read).with_only_columns(estimate.estimate_id)),
        "invoice": (invoice, invoice.invoice_id, invoice_notices_for_customer(email, invoice.invoice_id)),
        "payment": (payment, payment.payment_id, invoice_payment_notices_for_customer(email, payment.payment_id)),
        "service": (service, service.id, service_status_notices_for_customer(email, service.id)),
        "delivery": (delivery, delivery.id, delivery_plan_notices_for_customer(email, delivery.id, include_read=include_read)),
        "pickup": (pickup, pickup.id, pickup_notices_for_customer(email, pickup.id)),
        "archive": (archive, archive.id, archived_notices_for_customer(email, archive.id)),
    }


@router.patch("/notifications/{kind}/{notice_id}/unread", status_code=204)
def unread_notification(kind: NoticeKind, notice_id: uuid.UUID, account: models.CustomerAccount = Depends(require_customer),
                        db: Session = Depends(get_db)):
    email = account.email
    notice, key, scope = notification_scopes(email, include_read=True)[kind]
    statement = update(notice).where(key == notice_id, notice.recipient_email == email, key.in_(scope))
    if kind in ("estimate", "delivery", "pickup"):
        statement = statement.values(keep_in_history=notice.keep_in_history | notice.read_at.is_not(None))
    marked = db.scalar(statement.values(read_at=None).returning(key))
    if marked is None:
        raise HTTPException(status_code=404, detail="Bildirim bulunamadı")
    db.commit()


@router.patch("/notifications/read-all", response_model=dict[NoticeKind, list[uuid.UUID]])
def read_all_notifications(response: Response, account: models.CustomerAccount = Depends(require_customer),
                           db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "private, no-store"
    email = account.email
    read_at = datetime.now(timezone.utc)
    changed: dict[NoticeKind, list[uuid.UUID]] = {}
    for kind, (notice, key, scope) in notification_scopes(email).items():
        changed[kind] = list(db.scalars(
            update(notice).where(
                notice.recipient_email == email, notice.read_at.is_(None), key.in_(scope),
            ).values(read_at=read_at).returning(key)
        ))
    db.commit()
    return changed


@router.get("/notifications/saved-filters", response_model=list[SavedNoticeFilter])
def list_notice_filters(response: Response, account: models.CustomerAccount = Depends(require_customer),
                        db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "private, no-store"
    preset = models.CustomerNoticeSavedFilter
    return list(db.scalars(select(preset).where(preset.account_id == account.id)
                           .order_by(preset.created_at.desc(), preset.id)))


@router.post("/notifications/saved-filters", response_model=SavedNoticeFilter, status_code=201)
def save_notice_filter(payload: SaveNoticeFilter, response: Response, account: models.CustomerAccount = Depends(require_customer),
                       db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "private, no-store"
    saved = models.CustomerNoticeSavedFilter(account_id=account.id)
    db.add(saved)
    return write_notice_filter(db, saved, payload)


@router.put("/notifications/saved-filters/{filter_id}", response_model=SavedNoticeFilter)
def update_notice_filter(filter_id: uuid.UUID, payload: SaveNoticeFilter, response: Response,
                         account: models.CustomerAccount = Depends(require_customer), db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "private, no-store"
    preset = models.CustomerNoticeSavedFilter
    saved = db.scalar(select(preset).where(preset.id == filter_id, preset.account_id == account.id).with_for_update())
    if saved is None:
        raise HTTPException(status_code=404, detail="Kayıtlı filtre bulunamadı")
    return write_notice_filter(db, saved, payload)


@router.delete("/notifications/saved-filters/{filter_id}", status_code=204)
def delete_notice_filter(filter_id: uuid.UUID, account: models.CustomerAccount = Depends(require_customer),
                         db: Session = Depends(get_db)):
    preset = models.CustomerNoticeSavedFilter
    removed = db.scalar(delete(preset).where(preset.id == filter_id, preset.account_id == account.id).returning(preset.id))
    if removed is None:
        raise HTTPException(status_code=404, detail="Kayıtlı filtre bulunamadı")
    db.commit()


@router.put("/notifications/saved-filters/{filter_id}/default", status_code=204)
def set_default_notice_filter(filter_id: uuid.UUID, payload: NoticeFilterDefault,
                              account: models.CustomerAccount = Depends(require_customer), db: Session = Depends(get_db)):
    account_id = account.id
    # Serialize default changes for this account, even when they target different filters.
    db.scalar(select(models.CustomerAccount.id).where(models.CustomerAccount.id == account_id).with_for_update())
    preset = models.CustomerNoticeSavedFilter
    scope = preset.account_id == account_id
    chosen = db.scalar(select(preset).where(scope, preset.id == filter_id).with_for_update())
    if chosen is None:
        raise HTTPException(status_code=404, detail="Kayıtlı filtre bulunamadı")
    if payload.is_default and not chosen.is_default:
        db.execute(update(preset).where(scope, preset.is_default.is_(True)).values(is_default=False))
    chosen.is_default = payload.is_default
    db.commit()


def write_notice_filter(db: Session, saved: models.CustomerNoticeSavedFilter, payload: SaveNoticeFilter):
    preset = models.CustomerNoticeSavedFilter
    account_id, filter_id = saved.account_id, saved.id
    name_key = normalize("NFC", payload.name).casefold().replace("ı", "i").replace("i\u0307", "i")
    saved.name = payload.name
    saved.name_key = name_key
    saved.filters = payload.filters.model_dump(mode="json")
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        if db.scalar(select(preset.id).where(
            preset.account_id == account_id, preset.name_key == name_key, preset.id != filter_id,
        )) is not None:
            raise HTTPException(status_code=409, detail="Bu adla kayıtlı bir filtre var") from exc
        raise
    return saved


@router.get("/vehicles", response_model=list[CustomerVehicle])
def list_customer_vehicles(account: models.CustomerAccount = Depends(require_customer), db: Session = Depends(get_db)):
    orders = db.execute(select(models.WorkOrder, models.Vehicle, models.User.workshop_name)
        .join(models.WorkOrder.vehicle).outerjoin(models.User, models.User.id == models.Vehicle.owner_id)
        .where(models.WorkOrder.customer_email == account.email)
        .order_by(models.WorkOrder.created_at.desc(), models.WorkOrder.id)).all()
    vehicles: dict[uuid.UUID, CustomerVehicle] = {}
    for order, vehicle, workshop in orders:
        if vehicle.id not in vehicles:
            description = f"{vehicle.brand} {vehicle.model}"
            if vehicle.model_year:
                description += f" · {vehicle.model_year}"
            vehicles[vehicle.id] = CustomerVehicle(
                id=vehicle.id, code=vehicle.anonymous_code, description=description, workshop=workshop or "Akıllı Oto Servis",
            )
        vehicles[vehicle.id].visits.append(CustomerVisit(
            id=order.id, reference=vehicle_history_pdf.order_code(order.id), status=order_status(order), created_at=order.created_at,
        ))
    estimates = db.execute(select(models.Estimate, models.WorkOrder).join(models.Estimate.work_order)
        .where(models.WorkOrder.customer_email == account.email, shared_estimate_condition())
        .order_by(models.Estimate.created_at.desc(), models.Estimate.id)).all()
    for record, order in estimates:
        if entry := vehicles.get(order.vehicle_id):
            status = estimate_status(record)
            entry.estimates.append(CustomerEstimate(
                id=record.id, number=record.estimate_number, status=status,
                can_respond=status == "sent" and order.status != "cancelled" and order.delivered_at is None,
                total=record.total_amount, currency=record.currency, created_at=record.created_at,
            ))
    if vehicles:
        invoices = db.execute(customer_invoices(account.email).order_by(models.Invoice.issued_at.desc(), models.Invoice.id)).all()
        for invoice, vehicle_id in invoices:
            if entry := vehicles.get(vehicle_id):
                entry.invoices.append(customer_invoice_summary(invoice))
    return list(vehicles.values())


@router.post("/auth/request-code", status_code=204)
def request_code(payload: CustomerCodeRequest, db: Session = Depends(get_db)):
    email = auth.normalize_email(str(payload.email))
    auth.lock_challenge_subject(db, email, auth.CUSTOMER_LOGIN_CODE)
    now = datetime.now(timezone.utc)
    try:
        challenge, code = auth._issue_challenge(db, email, payload.language, now, auth.CUSTOMER_LOGIN_CODE)
    except auth.OTPRateLimitError as exc:
        raise HTTPException(status_code=429, headers={"Retry-After": str(exc.retry_after)}) from exc
    try:
        auth._send_otp_email(email, code, payload.language, purpose=auth.CUSTOMER_LOGIN_CODE)
    except (OSError, smtplib.SMTPException) as exc:
        db.delete(challenge)
        db.commit()
        logger.warning("Customer code delivery failed")
        raise HTTPException(status_code=503, detail="Giriş kodu gönderilemedi") from exc


@router.post("/auth/verify", response_model=CustomerProfile)
def verify_code(payload: CustomerCodeVerification, request: Request, response: Response, db: Session = Depends(get_db)):
    email = auth.normalize_email(str(payload.email))
    auth.lock_challenge_subject(db, email, auth.CUSTOMER_LOGIN_CODE)
    now = datetime.now(timezone.utc)
    try:
        auth._consume_challenge(db, email, payload.code, now, auth.CUSTOMER_LOGIN_CODE, lock=True)
    except auth.OTPInvalidError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    account = db.scalar(select(models.CustomerAccount).where(models.CustomerAccount.email == email))
    if account is None:
        account = models.CustomerAccount(email=email)
        db.add(account)
        db.flush()
    old_token = request.cookies.get(COOKIE_NAME) or request.cookies.get(LEGACY_COOKIE_NAME)
    if old_token:
        db.execute(delete(models.CustomerSession).where(models.CustomerSession.token_hash == session_digest(old_token)))
    db.execute(delete(models.CustomerSession).where(
        models.CustomerSession.account_id == account.id, models.CustomerSession.expires_at <= now,
    ))
    token = secrets.token_urlsafe(48)
    db.add(models.CustomerSession(
        account_id=account.id, token_hash=session_digest(token), expires_at=now + timedelta(days=settings.session_expiry_days),
    ))
    db.commit()
    set_customer_cookie(response, token, settings.session_expiry_days * 86400)
    return CustomerProfile(email=email)


@router.get("/auth/me", response_model=CustomerProfile)
def profile(request: Request, response: Response, account: models.CustomerAccount = Depends(require_customer), db: Session = Depends(get_db)):
    if not request.cookies.get(COOKIE_NAME) and (legacy_token := request.cookies.get(LEGACY_COOKIE_NAME)):
        session = db.get(models.CustomerSession, session_digest(legacy_token))
        if session is not None:
            remaining = schemas.to_utc(session.expires_at) - datetime.now(timezone.utc)
            set_customer_cookie(response, legacy_token, max(0, int(remaining.total_seconds())))
    return CustomerProfile(email=account.email)


@router.post("/auth/logout", status_code=204)
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    digests = [session_digest(token) for name in (COOKIE_NAME, LEGACY_COOKIE_NAME) if (token := request.cookies.get(name))]
    if digests:
        db.execute(delete(models.CustomerSession).where(models.CustomerSession.token_hash.in_(digests)))
        db.commit()
    response.delete_cookie(LEGACY_COOKIE_NAME, path=router.prefix, secure=settings.auth_cookie_secure, httponly=True)
    response.delete_cookie(COOKIE_NAME, path=settings.api_prefix, secure=settings.auth_cookie_secure, httponly=True)


def token_cipher() -> Fernet:
    key = sha256(f"customer-portal-links:{settings.auth_secret}".encode()).digest()
    return Fernet(urlsafe_b64encode(key))


def resolve_link(db: Session, kind: str, resource_id: uuid.UUID, token: str):
    if kind == "tracking" and customer_tracking.accepts_token(resource_id, token):
        order = db.scalar(select(models.WorkOrder).options(joinedload(models.WorkOrder.vehicle)).where(models.WorkOrder.id == resource_id))
        if order is not None:
            return order, vehicle_history_pdf.order_code(order.id), order_status(order)
    if kind == "estimate":
        record = db.scalar(select(models.Estimate).options(
            joinedload(models.Estimate.work_order).joinedload(models.WorkOrder.vehicle),
        ).where(
            models.Estimate.id == resource_id, models.Estimate.approval_token_hash == estimate.token_hash(token),
        ))
        if record is not None:
            return record.work_order, record.estimate_number, estimate_status(record)
    return None


def read_link(db: Session, link: models.CustomerSavedLink) -> SavedLink:
    result = SavedLink(id=link.id, kind=link.kind)
    destination = saved_destination(db, link)
    if destination is None:
        return result
    _, (order, reference, status) = destination
    vehicle = order.vehicle
    name = db.scalar(select(models.User.workshop_name).where(models.User.id == vehicle.owner_id))
    return SavedLink(
        id=link.id, kind=link.kind, available=True, vehicle=f"{vehicle.brand} {vehicle.model}",
        vehicle_code=vehicle.anonymous_code, workshop=name or "Akıllı Oto Servis", reference=reference, status=status,
    )


def saved_destination(db: Session, link: models.CustomerSavedLink):
    try:
        token = token_cipher().decrypt(link.encrypted_token).decode()
    except InvalidToken:
        return None
    resolved = resolve_link(db, link.kind, link.resource_id, token)
    return (token, resolved) if resolved is not None else None


def account_link(db: Session, account: models.CustomerAccount, link_id: uuid.UUID) -> models.CustomerSavedLink:
    link = db.scalar(select(models.CustomerSavedLink).where(
        models.CustomerSavedLink.id == link_id, models.CustomerSavedLink.account_id == account.id,
    ))
    if link is None:
        raise HTTPException(status_code=404, detail="Kayıtlı bağlantı bulunamadı")
    return link


@router.get("/links", response_model=list[SavedLink])
def list_links(account: models.CustomerAccount = Depends(require_customer), db: Session = Depends(get_db)):
    links = db.scalars(select(models.CustomerSavedLink).where(
        models.CustomerSavedLink.account_id == account.id,
    ).order_by(models.CustomerSavedLink.created_at.desc(), models.CustomerSavedLink.id))
    return [read_link(db, link) for link in links]


@router.post("/links", response_model=SavedLink)
def save_link(payload: SaveLink, account: models.CustomerAccount = Depends(require_customer), db: Session = Depends(get_db)):
    if resolve_link(db, payload.kind, payload.resource_id, payload.token) is None:
        raise HTTPException(status_code=404, detail="Bağlantı geçersiz veya süresi dolmuş")
    query = select(models.CustomerSavedLink).where(
        models.CustomerSavedLink.account_id == account.id, models.CustomerSavedLink.kind == payload.kind,
        models.CustomerSavedLink.resource_id == payload.resource_id,
    )
    encrypted_token = token_cipher().encrypt(payload.token.encode())
    link = db.scalar(query)
    if link is None:
        link = models.CustomerSavedLink(account_id=account.id, kind=payload.kind, resource_id=payload.resource_id)
        db.add(link)
    link.encrypted_token = encrypted_token
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        link = db.scalar(query)
        if link is None:
            raise
        link.encrypted_token = encrypted_token
        db.commit()
    return read_link(db, link)


@router.get("/links/{link_id}/open", response_model=OpenedLink)
def open_link(link_id: uuid.UUID, account: models.CustomerAccount = Depends(require_customer), db: Session = Depends(get_db)):
    link = account_link(db, account, link_id)
    destination = saved_destination(db, link)
    if destination is None:
        raise HTTPException(status_code=404, detail="Bağlantı geçersiz veya süresi dolmuş")
    token, _ = destination
    page = "service-tracking" if link.kind == "tracking" else "estimate-approval"
    return OpenedLink(path=f"/{page}/{link.resource_id}#token={token}")


@router.delete("/links/{link_id}", status_code=204)
def remove_link(link_id: uuid.UUID, account: models.CustomerAccount = Depends(require_customer), db: Session = Depends(get_db)):
    db.delete(account_link(db, account, link_id))
    db.commit()
