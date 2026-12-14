from collections import defaultdict
from collections.abc import Iterable
from decimal import Decimal, ROUND_HALF_UP

from app import models, schemas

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
    return max(money(invoice.total_amount - paid_amount(invoice)), Decimal("0.00"))


def update_status(invoice: models.Invoice) -> None:
    paid = paid_amount(invoice)
    if paid <= Decimal("0"):
        invoice.status = "issued"
    elif paid >= invoice.total_amount:
        invoice.status = "paid"
    else:
        invoice.status = "partially_paid"


def to_read(invoice: models.Invoice) -> schemas.InvoiceRead:
    paid = paid_amount(invoice)
    groups = tax_breakdown(
        ((item.line_total, item.tax_rate) for item in invoice.line_items if item.discount_eligible),
        invoice.discount_amount,
        invoice.tax_rate,
        extras=((item.line_total, item.tax_rate) for item in invoice.line_items if not item.discount_eligible),
    )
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
        tax_breakdown=groups,
        total_amount=invoice.total_amount,
        paid_amount=paid,
        balance_due=Decimal("0.00") if invoice.status == "cancelled" else balance_due(invoice),
        notes=invoice.notes,
        issued_at=invoice.issued_at,
        due_date=invoice.due_date,
        created_at=invoice.created_at,
        line_items=[schemas.InvoiceLineRead.model_validate(item) for item in invoice.line_items],
        payments=[schemas.PaymentRead.model_validate(item) for item in invoice.payments],
    )
