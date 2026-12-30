from collections import defaultdict
from collections.abc import Iterable
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from uuid import UUID

from sqlalchemy import and_, func, or_, select, union_all
from sqlalchemy.orm import Session
from sqlalchemy.sql import ColumnElement

from app import models, scheduling, schemas

MONEY = Decimal("0.01")
MAX_DOCUMENT_AMOUNT = Decimal("9999999999.99")


class FinanceValidationError(ValueError):
    pass


def money(value: Decimal | int | str) -> Decimal:
    return Decimal(value).quantize(MONEY, rounding=ROUND_HALF_UP)


def tax_breakdown(
    lines: Iterable[tuple[Decimal, Decimal | None]],
    discount: Decimal,
    default_rate: Decimal,
    *,
    extras: Iterable[tuple[Decimal, Decimal | None]] = (),
) -> list[schemas.TaxBreakdown]:
    taxable = defaultdict(int)
    for amount, rate in lines:
        taxable[default_rate if rate is None else rate] += int(amount / MONEY)

    subtotal = sum(taxable.values())
    discount_cents = int(discount / MONEY)
    if discount_cents > subtotal:
        raise FinanceValidationError("İndirim ara toplamdan büyük olamaz")
    if discount_cents:
        # Allocate whole cents first, then give the remainder to the largest fractional shares.
        shares = []
        remaining = discount_cents
        for rate, amount in taxable.items():
            share, remainder = divmod(discount_cents * amount, subtotal)
            taxable[rate] -= share
            remaining -= share
            shares.append((remainder, rate))
        for _, rate in sorted(shares, key=lambda share: (-share[0], share[1]))[:remaining]:
            taxable[rate] -= 1

    for amount, rate in extras:
        taxable[default_rate if rate is None else rate] += int(amount / MONEY)
    return [
        schemas.TaxBreakdown(
            tax_rate=rate, taxable_amount=cents * MONEY, tax_amount=money(cents * MONEY * rate / 100),
        )
        for rate, cents in sorted(taxable.items())
    ]


def calculate_invoice(
    items: list[schemas.InvoiceLineCreate],
    discount_amount: Decimal,
    tax_rate: Decimal,
    *,
    base_line_count: int | None = None,
) -> tuple[list[Decimal], Decimal, Decimal, Decimal]:
    line_totals = [money(item.quantity * item.unit_price) for item in items]
    subtotal = money(sum(line_totals, Decimal("0")))
    discount = money(discount_amount)
    lines_with_rates = [(amount, item.tax_rate) for item, amount in zip(items, line_totals)]
    count = len(items) if base_line_count is None else base_line_count
    groups = tax_breakdown(lines_with_rates[:count], discount, tax_rate, extras=lines_with_rates[count:])
    tax_amount = sum((group.tax_amount for group in groups), Decimal("0.00"))
    total_amount = subtotal - discount + tax_amount
    if max(subtotal, total_amount) > MAX_DOCUMENT_AMOUNT:
        raise FinanceValidationError("Ara toplam veya genel toplam izin verilen tutarı aşıyor")
    return line_totals, subtotal, tax_amount, total_amount


def paid_amount(invoice: models.Invoice) -> Decimal:
    return money(sum((
        payment.amount - (payment.refund.amount if payment.refund else 0)
        for payment in invoice.payments
    ), Decimal("0")))


def balance_due(invoice: models.Invoice) -> Decimal:
    return outstanding(invoice.total_amount, paid_amount(invoice))


def outstanding(total: Decimal, paid: Decimal) -> Decimal:
    return max(money(total - paid), Decimal("0.00"))


def invoice_pending_extra(invoice_id: UUID | ColumnElement[UUID]) -> ColumnElement[bool]:
    return (
        select(models.EstimateExtra.id)
        .join(models.Estimate, models.Estimate.id == models.EstimateExtra.estimate_id)
        .where(models.Estimate.converted_invoice_id == invoice_id, models.EstimateExtra.status == "pending")
        .exists()
    )


def pickup_ready_condition() -> ColumnElement[bool]:
    order, invoice, payment, refund = models.WorkOrder, models.Invoice, models.Payment, models.DepositRefund
    paid = (
        select(func.coalesce(func.sum(payment.amount - func.coalesce(refund.amount, 0)), 0))
        .select_from(payment).outerjoin(refund, refund.payment_id == payment.id)
        .where(payment.invoice_id == invoice.id).correlate(invoice).scalar_subquery()
    )
    payable_invoice = select(invoice.id).where(
        invoice.work_order_id == order.id, invoice.status != "cancelled", ~invoice_pending_extra(invoice.id),
        func.round(invoice.total_amount - paid, 2) <= 0,
    ).exists()
    return and_(order.status == "completed", order.delivered_at.is_(None), payable_invoice)


def payment_totals(invoice: models.Invoice) -> tuple[Decimal, Decimal]:
    paid = paid_amount(invoice)
    balance = Decimal("0.00") if invoice.status == "cancelled" else outstanding(invoice.total_amount, paid)
    return paid, balance


def update_status(invoice: models.Invoice) -> None:
    paid = paid_amount(invoice)
    if paid <= Decimal("0"):
        invoice.status = "issued"
    elif paid >= invoice.total_amount:
        invoice.status = "paid"
    else:
        invoice.status = "partially_paid"


def invoice_tax_breakdown(invoice: models.Invoice) -> list[schemas.TaxBreakdown]:
    return tax_breakdown(
        ((item.line_total, item.tax_rate) for item in invoice.line_items if item.discount_eligible),
        invoice.discount_amount,
        invoice.tax_rate,
        extras=((item.line_total, item.tax_rate) for item in invoice.line_items if not item.discount_eligible),
    )


def to_read(invoice: models.Invoice) -> schemas.InvoiceRead:
    paid, balance = payment_totals(invoice)
    return schemas.InvoiceRead(
        id=invoice.id,
        work_order_id=invoice.work_order_id,
        invoice_number=invoice.invoice_number,
        status=invoice.status,
        currency=invoice.currency,
        subtotal=invoice.subtotal,
        discount_amount=invoice.discount_amount,
        tax_rate=invoice.tax_rate,
        tax_amount=invoice.tax_amount,
        tax_breakdown=invoice_tax_breakdown(invoice),
        total_amount=invoice.total_amount,
        paid_amount=paid,
        balance_due=balance,
        notes=invoice.notes,
        issued_at=invoice.issued_at,
        due_date=invoice.due_date,
        created_at=invoice.created_at,
        line_items=[schemas.InvoiceLineRead.model_validate(item) for item in invoice.line_items],
        payments=[schemas.PaymentRead.model_validate(item) for item in invoice.payments],
    )


def daily_movements(db: Session, owner_id: UUID, day: date) -> list[schemas.DailyCollectionMovement]:
    start, end = scheduling.local_day_bounds(day)
    payment, refund = models.Payment, models.DepositRefund
    invoice, estimate = models.Invoice, models.Estimate
    order, vehicle = models.WorkOrder, models.Vehicle
    received_today = and_(payment.received_at >= start, payment.received_at < end)
    refunded_today = and_(refund.created_at >= start, refund.created_at < end)
    rows = db.execute(
        select(
            payment.id, payment.method, payment.amount, payment.received_at, payment.reference,
            order.id.label("work_order_id"), vehicle.id.label("vehicle_id"), vehicle.anonymous_code,
            invoice.id.label("invoice_id"), invoice.invoice_number, estimate.estimate_number,
            refund.id.label("refund_id"), refund.amount.label("refund_amount"),
            refund.created_at.label("refunded_at"), refund.reference.label("refund_reference"),
            received_today.label("received_today"), refunded_today.label("refunded_today"),
        )
        .select_from(payment)
        .outerjoin(invoice, invoice.id == payment.invoice_id)
        .outerjoin(estimate, estimate.id == payment.estimate_id)
        .join(order, order.id == func.coalesce(invoice.work_order_id, estimate.work_order_id))
        .join(vehicle, vehicle.id == order.vehicle_id)
        .outerjoin(refund, refund.payment_id == payment.id)
        .where(
            vehicle.owner_id == owner_id,
            or_(invoice.owner_id == owner_id, and_(payment.invoice_id.is_(None), estimate.owner_id == owner_id)),
            payment.method != "test_card",
            or_(received_today, refunded_today),
        )
    )
    movements = []
    for row in rows:
        details = {
            "method": row.method,
            "work_order_id": row.work_order_id,
            "vehicle_id": row.vehicle_id,
            "vehicle_code": row.anonymous_code,
            "invoice_id": row.invoice_id,
            "invoice_number": row.invoice_number,
            "estimate_number": row.estimate_number,
        }
        if row.received_today:
            movements.append(schemas.DailyCollectionMovement(
                **details, id=row.id, amount=row.amount, occurred_at=row.received_at,
                kind="deposit" if row.estimate_number else "payment", reference=row.reference,
            ))
        if row.refunded_today:
            movements.append(schemas.DailyCollectionMovement(
                **details, id=row.refund_id, amount=row.refund_amount, occurred_at=row.refunded_at,
                kind="refund", reference=row.refund_reference,
            ))
    return sorted(movements, key=lambda movement: (movement.occurred_at, movement.id), reverse=True)


def open_balances(db: Session, owner_id: UUID) -> list[schemas.OpenBalance]:
    invoice, estimate, extra = models.Invoice, models.Estimate, models.EstimateExtra
    payment, refund = models.Payment, models.DepositRefund
    order, vehicle = models.WorkOrder, models.Vehicle
    applied_payment = payment.amount - func.coalesce(refund.amount, 0)
    paid_on_invoice = (
        select(func.coalesce(func.sum(applied_payment), 0))
        .select_from(payment).outerjoin(refund, refund.payment_id == payment.id)
        .where(payment.invoice_id == invoice.id).scalar_subquery()
    )
    approved_extras = (
        select(func.coalesce(func.sum(extra.charged_amount), 0))
        .where(extra.estimate_id == estimate.id, extra.status == "approved").scalar_subquery()
    )
    invoice_rows = (
        select(
            order.id.label("work_order_id"), vehicle.id.label("vehicle_id"), vehicle.anonymous_code.label("vehicle_code"),
            invoice.id.label("invoice_id"), invoice.invoice_number.label("document_number"),
            invoice.due_date.label("due_date"), (invoice.total_amount - paid_on_invoice).label("amount"),
        )
        .select_from(invoice).join(order, order.id == invoice.work_order_id).join(vehicle, vehicle.id == order.vehicle_id)
        .where(invoice.owner_id == owner_id, invoice.status != "cancelled")
    )
    estimate_rows = (
        select(
            order.id, vehicle.id, vehicle.anonymous_code, invoice.id, estimate.estimate_number,
            invoice.due_date, (estimate.total_amount + approved_extras - func.coalesce(applied_payment, 0)),
        )
        .select_from(estimate).join(order, order.id == estimate.work_order_id).join(vehicle, vehicle.id == order.vehicle_id)
        .outerjoin(invoice, invoice.work_order_id == order.id)
        .outerjoin(payment, payment.estimate_id == estimate.id)
        .outerjoin(refund, refund.payment_id == payment.id)
        .where(
            estimate.owner_id == owner_id, estimate.status == "approved", invoice.id.is_(None),
            order.status != "cancelled", order.delivered_at.is_(None),
            or_(estimate.deposit_required == 0, payment.id.is_not(None), estimate.deposit_due_at > datetime.now(timezone.utc)),
        )
    )
    # The same order can move from a quote to an invoice while the report is open.
    # Read both sources in one statement so a conversion cannot appear twice or be missed.
    balances = union_all(invoice_rows, estimate_rows).subquery()
    rows = db.execute(
        select(balances).where(func.round(balances.c.amount, 2) > 0)
        .order_by(balances.c.due_date.asc().nulls_last(), balances.c.document_number)
    ).mappings()
    # SQLite can return unrounded arithmetic for NUMERIC expressions in a union.
    return [schemas.OpenBalance(**{**row, "amount": money(str(row["amount"]))}) for row in rows]


def collection_totals(collected: Decimal, refunded: Decimal) -> schemas.DailyCollectionTotals:
    return schemas.DailyCollectionTotals(collected=money(collected), refunded=money(refunded), net=money(collected - refunded))


def movement_totals(movements: Iterable[schemas.DailyCollectionMovement]) -> schemas.DailyCollectionTotals:
    collected = refunded = Decimal("0")
    for movement in movements:
        if movement.kind == "refund":
            refunded += movement.amount
        else:
            collected += movement.amount
    return collection_totals(collected, refunded)


def cash_count_read(record: models.DailyCashCount) -> schemas.DailyCashCountRead:
    expected = record.opening_cash + record.net_cash
    return schemas.DailyCashCountRead(
        opening_cash=money(record.opening_cash), counted_cash=money(record.counted_cash), net_cash=record.net_cash,
        expected_cash=expected, difference=record.counted_cash - expected, note=record.note, updated_at=record.updated_at,
    )
