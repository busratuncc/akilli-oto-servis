from datetime import date
from decimal import Decimal
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from threading import Lock
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import KeepTogether, LongTable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app import schemas, scheduling

INK = colors.HexColor("#142231")
MUTED = colors.HexColor("#526477")
BORDER = colors.HexColor("#dce3e9")
PALE = colors.HexColor("#f3f6f8")
ACCENT = colors.HexColor("#ca4d19")
MARGIN = 42
WIDTH = A4[0] - 2 * MARGIN - 12
REGULAR = "ServiceSans"
BOLD = "ServiceSansBold"
PDF_BUILD_LOCK = Lock()


@lru_cache(maxsize=1)
def register_fonts() -> None:
    for directory, regular, bold in (
        ("/usr/share/fonts/truetype/dejavu", "DejaVuSans.ttf", "DejaVuSans-Bold.ttf"),
        ("C:/Windows/Fonts", "arial.ttf", "arialbd.ttf"),
        ("/System/Library/Fonts/Supplemental", "Arial.ttf", "Arial Bold.ttf"),
    ):
        font_dir = Path(directory)
        if (font_dir / regular).is_file() and (font_dir / bold).is_file():
            pdfmetrics.registerFont(TTFont(REGULAR, str(font_dir / regular)))
            pdfmetrics.registerFont(TTFont(BOLD, str(font_dir / bold)))
            return
    raise RuntimeError("A Unicode PDF font is required (DejaVu Sans or Arial)")


def number(value: Decimal, language: str, *, money: bool = True) -> str:
    formatted = f"{value or Decimal(0):,.2f}"
    if not money:
        formatted = formatted.rstrip("0").rstrip(".")
    if language == "tr":
        return formatted.translate(str.maketrans(".,", ",."))
    return formatted


def rate(value: Decimal, language: str) -> str:
    percent = number(value, language, money=False)
    return f"%{percent}" if language == "tr" else f"{percent}%"


def display_date(value: date, language: str) -> str:
    return value.strftime("%d.%m.%Y" if language == "tr" else "%d/%m/%Y")


def paragraph(value: str, style: ParagraphStyle) -> Paragraph:
    return Paragraph(escape(value).replace("\n", "<br/>"), style)


def render(
    *,
    title: str,
    document_number: str,
    workshop: str,
    vehicle: str,
    details: list[tuple[str, str]],
    lines: list[schemas.EstimateLineRead | schemas.EstimateExtraRead | schemas.InvoiceLineRead],
    default_rate: Decimal,
    groups: list[schemas.TaxBreakdown],
    totals: list[tuple[str, Decimal]],
    currency: str,
    language: str,
    note: str | None = None,
) -> bytes:
    with PDF_BUILD_LOCK:
        register_fonts()
    tr = language == "tr"
    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=A4, leftMargin=MARGIN, rightMargin=MARGIN, topMargin=49, bottomMargin=48,
        title=f"{title} {document_number}", author=workshop,
    )
    body = ParagraphStyle("body", fontName=REGULAR, fontSize=9, leading=13, textColor=INK)
    muted = ParagraphStyle("muted", parent=body, textColor=MUTED)
    caption = ParagraphStyle("caption", parent=body, fontName=BOLD, fontSize=9, textColor=ACCENT)
    heading = ParagraphStyle("heading", parent=body, fontName=BOLD, fontSize=23, leading=30)
    section = ParagraphStyle("section", parent=body, fontName=BOLD, fontSize=11, leading=16)
    header = ParagraphStyle("header", parent=body, fontName=BOLD, fontSize=8, leading=11, textColor=colors.white)
    header_right = ParagraphStyle("headerRight", parent=header, alignment=TA_RIGHT)
    money_right = ParagraphStyle("moneyRight", parent=body, alignment=TA_RIGHT)
    total_label = ParagraphStyle("totalLabel", parent=body, fontName=BOLD)
    total_right = ParagraphStyle("totalRight", parent=total_label, alignment=TA_RIGHT)

    extra_label = "Onaylı ek masraf" if tr else "Approved extra charge"
    story = [
        paragraph(workshop, caption),
        Spacer(1, 4),
        paragraph(title, heading),
        paragraph(document_number, muted),
        Spacer(1, 15),
        paragraph(f"{'Araç' if tr else 'Vehicle'} · {vehicle}", section),
        *(paragraph(f"{label} · {value}", muted) for label, value in details),
        paragraph(f"{'Para birimi' if tr else 'Currency'} · {currency}", muted),
        Spacer(1, 16),
    ]
    line_headers = (
        ("Hizmet / parça", "Miktar", "Birim fiyat\nKDV hariç", "KDV", "Tutar\nKDV hariç") if tr
        else ("Service / part", "Quantity", "Unit price\nexcl. VAT", "VAT", "Amount\nexcl. VAT")
    )
    row_data = [[paragraph(label, header if index == 0 else header_right) for index, label in enumerate(line_headers)]]
    for line in lines:
        line_rate = default_rate if line.tax_rate is None else line.tax_rate
        description = line.description
        if isinstance(line, schemas.EstimateExtraRead):
            description = f"{description}\n{extra_label}"
        row_data.append([
            paragraph(description, body),
            paragraph(number(line.quantity, language, money=False), money_right),
            paragraph(number(line.unit_price, language), money_right),
            paragraph(rate(line_rate, language), money_right),
            paragraph(number(line.line_total, language), money_right),
        ])

    def detail_table(data, widths):
        table = LongTable(data, colWidths=widths, repeatRows=1, hAlign="LEFT")
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), INK),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, PALE]),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 9),
            ("RIGHTPADDING", (0, 0), (-1, -1), 9),
            ("TOPPADDING", (0, 0), (-1, -1), 7),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
            ("LINEBELOW", (0, 1), (-1, -1), 0.35, BORDER),
        ]))
        return table

    story.append(detail_table(row_data, [WIDTH - 284, 55, 82, 57, 90]))
    if groups:
        tax_title = "KDV dökümü" if tr else "VAT breakdown"
        tax_headers = ("Oran", "KDV matrahı", "KDV tutarı") if tr else ("Rate", "Taxable amount", "VAT amount")
        tax_rows = [[paragraph(label, header if index == 0 else header_right) for index, label in enumerate(tax_headers)]]
        for group in groups:
            tax_rows.append([
                paragraph(rate(group.tax_rate, language), body),
                paragraph(number(group.taxable_amount, language), money_right),
                paragraph(number(group.tax_amount, language), money_right),
            ])
        tax_heading = paragraph(tax_title, section)
        tax_heading.keepWithNext = True
        story.extend([Spacer(1, 17), tax_heading, detail_table(tax_rows, [WIDTH - 220, 110, 110])])

    total_rows = [[paragraph(label, total_label), paragraph(number(amount, language), total_right)] for label, amount in totals]
    total_table = Table(total_rows, colWidths=[188, 102], hAlign="RIGHT")
    total_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), PALE),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("LINEABOVE", (0, -1), (-1, -1), 1.2, ACCENT),
    ]))
    story.append(KeepTogether([Spacer(1, 15), total_table]))
    if note:
        story.extend([Spacer(1, 16), paragraph("Teklif notu" if tr else "Estimate note", section), paragraph(note, body)])

    def page_footer(canvas, document):
        canvas.saveState()
        canvas.setStrokeColor(ACCENT)
        canvas.setLineWidth(2)
        canvas.line(MARGIN, A4[1] - 31, A4[0] - MARGIN, A4[1] - 31)
        canvas.setStrokeColor(BORDER)
        canvas.setLineWidth(0.5)
        canvas.line(MARGIN, 34, A4[0] - MARGIN, 34)
        canvas.setFillColor(MUTED)
        canvas.setFont(REGULAR, 8)
        canvas.drawString(MARGIN, 20, document_number)
        canvas.drawRightString(A4[0] - MARGIN, 20, f"{'Sayfa' if tr else 'Page'} {document.page}")
        canvas.restoreState()

    # ReportLab's globally registered TrueType fonts cannot build concurrent documents.
    with PDF_BUILD_LOCK:
        doc.build(story, onFirstPage=page_footer, onLaterPages=page_footer)
    return buffer.getvalue()


def estimate(data: schemas.EstimateRead, workshop: str, vehicle: str, language: str) -> bytes:
    tr = language == "tr"
    approved = [item for item in data.extras if item.status == "approved"]
    groups = data.revised_tax_breakdown
    totals = [
        ("Ara toplam" if tr else "Subtotal", data.subtotal + sum(item.line_total for item in approved)),
        ("İndirim" if tr else "Discount", -data.discount_amount),
        ("Toplam KDV" if tr else "Total VAT", sum((group.tax_amount for group in groups), Decimal("0.00"))),
        ("Genel toplam" if tr else "Grand total", data.revised_total),
    ]
    if data.deposit_required:
        totals.append(("İstenen kapora" if tr else "Deposit required", data.deposit_required))
    if data.deposit_required or data.deposit_paid or data.refund:
        totals.append(("Ödenen kapora" if tr else "Deposit paid", data.deposit_paid))
        if data.refund:
            totals.append(("İade edilen kapora" if tr else "Deposit refunded", data.refund.amount))
    totals.append(("Kalan bakiye" if tr else "Balance due", data.balance_due))
    details = [
        ("Geçerlilik tarihi" if tr else "Valid until", display_date(data.valid_until, language)),
        ("Sürüm" if tr else "Version", str(data.version)),
    ]
    if data.status == "cancelled":
        details.append(("Durum" if tr else "Status", "İptal edildi" if tr else "Cancelled"))
    return render(
        title="Servis teklifi" if tr else "Service estimate", document_number=data.estimate_number,
        workshop=workshop, vehicle=vehicle, lines=[*data.line_items, *approved], default_rate=data.tax_rate,
        details=details,
        groups=groups, totals=totals, currency=data.currency, language=language, note=data.notes,
    )


def invoice(data: schemas.InvoiceRead, workshop: str, vehicle: str, language: str) -> bytes:
    tr = language == "tr"
    details = [
        ("Fatura tarihi" if tr else "Invoice date", display_date(scheduling.workshop_today(data.issued_at), language)),
    ]
    if data.due_date:
        details.append(("Vade tarihi" if tr else "Due date", display_date(data.due_date, language)))
    if data.status == "cancelled":
        details.append(("Durum" if tr else "Status", "İptal edildi" if tr else "Cancelled"))
    return render(
        title="Servis fatura dökümü" if tr else "Service invoice summary", document_number=data.invoice_number,
        workshop=workshop, vehicle=vehicle, lines=data.line_items, default_rate=data.tax_rate,
        details=details, groups=data.tax_breakdown, currency=data.currency, language=language,
        totals=[
            ("Ara toplam" if tr else "Subtotal", data.subtotal),
            ("İndirim" if tr else "Discount", -data.discount_amount),
            ("Toplam KDV" if tr else "Total VAT", data.tax_amount),
            ("Genel toplam" if tr else "Grand total", data.total_amount),
            ("Tahsil edilen" if tr else "Amount paid", data.paid_amount),
            ("Kalan bakiye" if tr else "Balance due", data.balance_due),
        ],
    )
