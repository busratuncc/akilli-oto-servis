from datetime import datetime
from decimal import Decimal
from io import BytesIO
from uuid import UUID

from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import SimpleDocTemplate

from app import scheduling, schemas
from app.pdf_documents import (
    ACCENT, BOLD, BORDER, INK, MARGIN, MUTED, PALE, REGULAR, build_document, display_date, number, paragraph,
    prepare_fonts,
)
from app.date_range import DateRange

LABELS = {
    "title": ("Araç geçmişi", "Vehicle history"),
    "timeline": ("Servis geçmişi", "Service history"),
    "orders": ("İş emirleri", "Work orders"),
    "invoices": ("Faturalar", "Invoices"),
    "archive": ("Arşiv", "Archive"),
    "start_date": ("Başlangıç tarihi", "Start date"),
    "end_date": ("Bitiş tarihi", "End date"),
    "empty_range": ("Bu tarih aralığında kayıt yok.", "No records in this date range."),
    "empty_timeline": ("Bu aracın servis geçmişinde henüz kayıt yok.", "This vehicle has no service history yet."),
    "empty_orders": ("Bu araca ait iş emri yok.", "This vehicle has no work orders."),
    "empty_invoices": ("Bu araca ait fatura yok.", "This vehicle has no invoices."),
    "appointment": ("Servis randevusu", "Service appointment"),
    "inspection_report": ("Kontrol raporu", "Inspection report"),
    "reminder": ("Bakım hatırlatması", "Maintenance reminder"),
    "repair_completed": ("Onarım tamamlandı", "Repair completed"),
    "delivered": ("Araç teslim edildi", "Vehicle handed over"),
    "draft": ("Taslak", "Draft"),
    "inspection": ("İncelemede", "In inspection"),
    "repairing": ("Onarımda", "Repairing"),
    "waiting_parts": ("Parça bekliyor", "Waiting for parts"),
    "in_progress": ("Devam ediyor", "In progress"),
    "scheduled": ("Planlandı", "Scheduled"),
    "confirmed": ("Onaylandı", "Confirmed"),
    "checked_in": ("Araç geldi", "Checked in"),
    "in_service": ("Serviste", "In service"),
    "no_show": ("Gelmedi", "No show"),
    "pending": ("Bekliyor", "Pending"),
    "dismissed": ("Kapatıldı", "Dismissed"),
    "completed": ("Tamamlandı", "Completed"),
    "cancelled": ("İptal", "Cancelled"),
    "issued": ("Ödeme bekliyor", "Awaiting payment"),
    "partially_paid": ("Kısmi ödendi", "Partially paid"),
    "paid": ("Ödendi", "Paid"),
    "diagnosis": ("Kesinleşen arıza", "Confirmed fault"),
    "actions": ("Yapılan işlemler", "Actions performed"),
    "result": ("Sonuç", "Result"),
    "total": ("Genel toplam", "Grand total"),
    "paid_amount": ("Ödenen", "Paid"),
    "balance": ("Kalan bakiye", "Balance due"),
}

FUELS = {
    "Gasoline": ("Benzin", "Gasoline"),
    "Diesel": ("Dizel", "Diesel"),
    "Electric": ("Elektrik", "Electric"),
    "Hybrid": ("Hibrit", "Hybrid"),
    "Mild Hybrid": ("Hafif hibrit", "Mild hybrid"),
    "Plug-in Hybrid": ("Şarj edilebilir hibrit", "Plug-in hybrid"),
    "Hydrogen": ("Hidrojen", "Hydrogen"),
    "Ethanol": ("Etanol", "Ethanol"),
}


def order_code(order_id: UUID) -> str:
    return f"SE-{order_id.hex[:6].upper()}"


def render(data: schemas.VehicleHistoryRead, workshop: str, language: schemas.Language, *, date_range: DateRange) -> bytes:
    prepare_fonts()
    locale = 0 if language == "tr" else 1

    def label(key: str) -> str:
        return LABELS.get(key, (key, key))[locale]

    def timestamp(value: datetime) -> str:
        local = value.astimezone(scheduling.WORKSHOP_TIMEZONE)
        return f"{display_date(local.date(), language)} {local:%H:%M}"

    def mileage(value: int) -> str:
        return f"{number(Decimal(value), language, money=False)} km"

    range_labels = [
        f"{label(field)} {display_date(value, language)}"
        for field, value in (("start_date", date_range.start_date), ("end_date", date_range.end_date))
        if value is not None
    ]
    vehicle = data.vehicle
    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=A4, leftMargin=MARGIN, rightMargin=MARGIN, topMargin=48, bottomMargin=48,
        title=f"{label('title')} {vehicle.anonymous_code}", author=workshop,
    )
    body = ParagraphStyle("body", fontName=REGULAR, fontSize=9, leading=14, textColor=INK, spaceAfter=3)
    muted = ParagraphStyle("muted", parent=body, textColor=MUTED)
    caption = ParagraphStyle("caption", parent=body, fontName=BOLD, textColor=ACCENT, keepWithNext=True)
    heading = ParagraphStyle("heading", parent=body, fontName=BOLD, fontSize=24, leading=31, keepWithNext=True)
    section = ParagraphStyle(
        "section", parent=body, fontName=BOLD, fontSize=12, leading=18, backColor=PALE,
        borderColor=BORDER, borderWidth=0.45, borderPadding=(4, 6, 4), spaceBefore=21, spaceAfter=10,
        keepWithNext=True,
    )
    entry = ParagraphStyle("entry", parent=body, fontName=BOLD, spaceBefore=6)
    entry_heading = ParagraphStyle("entryHeading", parent=entry, keepWithNext=True)
    note = ParagraphStyle("note", parent=body, leftIndent=9, spaceBefore=4)
    fuel = vehicle.fuel_type
    metadata = " · ".join(filter(None, (
        vehicle.anonymous_code,
        str(vehicle.model_year) if vehicle.model_year else None,
        vehicle.engine,
        FUELS.get(fuel, (fuel, fuel))[locale] if fuel else None,
        mileage(vehicle.mileage) if vehicle.mileage is not None else None,
        label("archive") if vehicle.archived_at else None,
    )))
    story = [
        paragraph(workshop, caption),
        paragraph(label("title"), heading),
        paragraph(f"{vehicle.brand} {vehicle.model}", entry),
        paragraph(metadata, muted),
    ]
    if range_labels:
        story.append(paragraph(" · ".join(range_labels), muted))
    story.append(paragraph(label("timeline"), section))
    if not data.events:
        story.append(paragraph(label("empty_range" if range_labels else "empty_timeline"), muted))
    for event in data.events:
        event_label = label("inspection_report" if event.kind == "inspection" else event.kind)
        event_meta = " · ".join(filter(None, (
            timestamp(event.occurred_at),
            label(event.status) if event.status else None,
            mileage(event.mileage) if event.mileage is not None else None,
            order_code(event.work_order_id) if event.work_order_id else None,
        )))
        story.extend([
            paragraph(event_label, entry_heading),
            paragraph(event_meta, muted),
        ])
        if event.title:
            story.append(paragraph(event.title, body))

    story.append(paragraph(label("orders"), section))
    if not data.work_orders:
        story.append(paragraph(label("empty_range" if range_labels else "empty_orders"), muted))
    for order in data.work_orders:
        order_meta = " · ".join(filter(None, (
            timestamp(order.created_at), mileage(order.mileage) if order.mileage is not None else None,
        )))
        story.extend([
            paragraph(f"{order_code(order.id)} · {label(order.status)}", entry_heading),
            paragraph(order_meta, muted),
            paragraph(order.customer_complaint, body),
        ])
        if order.dtc_codes:
            codes = ", ".join(item.code for item in order.dtc_codes)
            story.append(paragraph(f"OBD · {codes}", body))
        for field, value in (("diagnosis", order.diagnosis), ("actions", order.actions), ("result", order.result)):
            if value:
                story.append(paragraph(f"{label(field)}\n{value}", note))

    if data.invoices is not None:
        story.append(paragraph(label("invoices"), section))
        if not data.invoices:
            story.append(paragraph(label("empty_range" if range_labels else "empty_invoices"), muted))
        for invoice in data.invoices:
            invoice_amounts = " · ".join(
                f"{label(field)} {number(amount, language)} {invoice.currency}"
                for field, amount in (
                    ("total", invoice.total_amount), ("paid_amount", invoice.paid_amount), ("balance", invoice.balance_due),
                )
            )
            story.extend([
                paragraph(f"{invoice.invoice_number} · {label(invoice.status)}", entry_heading),
                paragraph(f"{timestamp(invoice.issued_at)} · {order_code(invoice.work_order_id)}", muted),
                paragraph(invoice_amounts, body),
            ])

    build_document(doc, story, reference=vehicle.anonymous_code, language=language)
    return buffer.getvalue()
