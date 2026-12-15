from io import BytesIO
from uuid import UUID

from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import LongTable, SimpleDocTemplate, Spacer, TableStyle

from app import scheduling, schemas
from app.pdf_documents import (
    ACCENT, BOLD, BORDER, INK, MARGIN, MUTED, PALE, REGULAR, build_document, display_date, number, paragraph,
    prepare_fonts,
)
from app.stock_history import StockHistoryFilter, summarize

LABELS = {
    "title": ("Stok hareketleri", "Stock movements"),
    "start": ("Başlangıç", "From"),
    "end": ("Bitiş", "Through"),
    "none": ("Bu filtrelere uyan stok hareketi yok.", "No stock movements match these filters."),
    "count": ("{count} hareket · İstanbul saati", "{count} movements · Istanbul time"),
    "date": ("Tarih ve saat", "Date and time"),
    "part": ("Parça", "Part"),
    "type": ("İşlem türü", "Movement type"),
    "quantity": ("Değişim", "Change"),
    "balance": ("Eldeki stok", "On hand"),
    "order": ("İş emri", "Work order"),
    "notes": ("Belge ve not", "Reference and note"),
    "summary": ("Hareket özeti", "Movement summary"),
    "unit": ("Birim", "Unit"),
    "incoming": ("Toplam giriş", "Total in"),
    "outgoing": ("Toplam çıkış", "Total out"),
    "reserved": ("Ayrılan", "Reserved"),
    "returned": ("Geri dönen", "Returned"),
    "summary_help": (
        "İlk stok girişe, fatura düşümleri çıkışa dahildir. Geri dönen miktar ayırma kaldırmalarını ve fatura iadelerini kapsar.",
        "Total in includes initial stock. Total out includes invoice deductions. Returns include released reservations and invoice returns.",
    ),
    "initial": ("İlk stok", "Initial stock"),
    "stock_in": ("Manuel stok girişi", "Manual stock in"),
    "stock_out": ("Manuel stok çıkışı", "Manual stock out"),
    "invoice_sale": ("Faturada stoktan düştü", "Deducted on invoice"),
    "invoice_refund": ("İptalde stoğa döndü", "Returned after cancellation"),
    "reservation_created": ("İş emrine ayrıldı", "Reserved for work order"),
    "reservation_released": ("Ayırma kaldırıldı", "Reservation released"),
    "piece": ("adet", "pcs"),
    "liter": ("litre", "litres"),
    "set": ("set", "sets"),
}


def order_code(order_id: UUID) -> str:
    return f"SE-{order_id.hex[:6].upper()}"


def render(
    movements: list[schemas.StockMovementWithPart], filters: StockHistoryFilter,
    workshop: str, part_description: str | None, language: schemas.Language,
) -> bytes:
    prepare_fonts()
    locale = 0 if language == "tr" else 1

    def label(key: str) -> str:
        return LABELS.get(key, (key, key))[locale]

    page_size = landscape(A4)
    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=page_size, leftMargin=MARGIN, rightMargin=MARGIN,
        topMargin=48, bottomMargin=48, title=label("title"), author=workshop,
    )
    body = ParagraphStyle("stockBody", fontName=REGULAR, fontSize=8, leading=11, textColor=INK)
    amount = ParagraphStyle("stockAmount", parent=body, alignment=TA_RIGHT)
    header = ParagraphStyle("stockHeader", parent=body, fontName=BOLD, textColor=colors.white)
    right_header = ParagraphStyle("stockRightHeader", parent=header, alignment=TA_RIGHT)
    caption = ParagraphStyle("stockCaption", parent=body, fontName=BOLD, textColor=ACCENT, spaceAfter=4)
    title = ParagraphStyle("stockTitle", parent=body, fontName=BOLD, fontSize=23, leading=29, spaceAfter=6)
    meta = ParagraphStyle("stockMeta", parent=body, textColor=MUTED, spaceAfter=3)

    story = [
        paragraph(workshop, caption),
        paragraph(label("title"), title),
        paragraph(label("count").format(count=len(movements)), meta),
    ]
    start, end = filters.date_range.start_date, filters.date_range.end_date
    dates = " · ".join([
        f"{label(key)} {display_date(day, language)}"
        for key, day in (("start", start), ("end", end)) if day is not None
    ])
    for text in (
        dates,
        f"{label('part')} · {part_description}" if part_description else "",
        f"{label('type')} · {label(filters.movement_type)}" if filters.movement_type else "",
        f"{label('order')} · {order_code(filters.work_order_id)}" if filters.work_order_id else "",
    ):
        if text:
            story.append(paragraph(text, meta))
    story.append(Spacer(1, 12))

    if movements:
        totals = summarize(
            (row.part_unit, row.movement_type, row.reference_type, row.quantity_delta) for row in movements
        )
        summary_fields = ("incoming", "outgoing", "reserved", "returned")
        summary_header = ParagraphStyle("stockSummaryHeader", parent=body, fontName=BOLD, spaceAfter=5, keepWithNext=True)
        summary_rows = [[
            paragraph(label("unit"), body),
            *(paragraph(label(field), amount) for field in summary_fields),
        ]]
        for total in totals:
            summary_rows.append([
                paragraph(label(total.unit), body),
                *(paragraph(number(getattr(total, field), language), amount) for field in summary_fields),
            ])
        width = page_size[0] - 2 * MARGIN - 12
        summary_table = LongTable(summary_rows, colWidths=[width / 5] * 5, repeatRows=1, hAlign="LEFT")
        summary_table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), PALE),
            ("LINEBELOW", (0, 0), (-1, -1), 0.35, BORDER),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]))
        story.extend([
            paragraph(label("summary"), summary_header),
            summary_table, Spacer(1, 4), paragraph(label("summary_help"), meta), Spacer(1, 9),
        ])
        fields = ("date", "part", "type", "quantity", "balance", "order", "notes")
        rows = [[paragraph(label(field), right_header if field in ("quantity", "balance") else header) for field in fields]]
        for movement in movements:
            local = movement.created_at.astimezone(scheduling.WORKSHOP_TIMEZONE)
            action = "invoice_refund" if movement.reference_type == "invoice_refund" else movement.movement_type
            unit = label(movement.part_unit)
            delta = number(movement.quantity_delta, language)
            reference = "\n".join(filter(None, (
                movement.reference_number,
                movement.notes if movement.notes != movement.reference_number else None,
            )))
            rows.append([
                paragraph(f"{display_date(local.date(), language)}\n{local:%H:%M}", body),
                paragraph(f"{movement.part_name}\n{movement.part_sku}", body),
                paragraph(label(action), body),
                paragraph(f"{'+' if movement.quantity_delta > 0 else ''}{delta} {unit}", amount),
                paragraph(f"{number(movement.balance_after, language)} {unit}", amount),
                paragraph(order_code(movement.work_order_id) if movement.work_order_id else "", body),
                paragraph(reference, body),
            ])
        table = LongTable(
            rows, colWidths=[72, 135, 115, 88, 88, 76, width - 574],
            repeatRows=1, splitInRow=1, hAlign="LEFT",
        )
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), INK),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, PALE]),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ("LINEBELOW", (0, 1), (-1, -1), 0.35, BORDER),
        ]))
        story.append(table)
    else:
        story.append(paragraph(label("none"), body))

    build_document(doc, story, reference=label("title"), language=language)
    return buffer.getvalue()
