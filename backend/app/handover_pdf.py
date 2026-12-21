from decimal import Decimal
from io import BytesIO

from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import SimpleDocTemplate, Spacer

from app import scheduling, schemas
from app.pdf_documents import (
    ACCENT, BOLD, INK, MARGIN, MUTED, REGULAR, build_document, display_date, number, paragraph, prepare_fonts,
)


def render(receipt: schemas.CustomerHandover, workshop: str, language: schemas.Language) -> bytes:
    prepare_fonts()
    tr = language == "tr"
    title = "Araç teslim fişi" if tr else "Vehicle handover receipt"
    local = receipt.delivered_at.astimezone(scheduling.WORKSHOP_TIMEZONE)
    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=A4, leftMargin=MARGIN, rightMargin=MARGIN, topMargin=48, bottomMargin=48,
        title=f"{title} {receipt.work_order_code}", author=workshop,
    )
    body = ParagraphStyle("body", fontName=REGULAR, fontSize=10, leading=15, textColor=INK, spaceAfter=4)
    muted = ParagraphStyle("muted", parent=body, textColor=MUTED)
    caption = ParagraphStyle("caption", parent=body, fontName=BOLD, textColor=ACCENT, keepWithNext=True)
    heading = ParagraphStyle("heading", parent=body, fontName=BOLD, fontSize=24, leading=31, keepWithNext=True)
    section = ParagraphStyle("section", parent=body, fontName=BOLD, spaceBefore=16, keepWithNext=True)
    story = [
        paragraph(workshop, caption),
        paragraph(title, heading),
        Spacer(1, 6),
        paragraph(f"{'İş emri' if tr else 'Work order'} · {receipt.work_order_code}", body),
        paragraph(f"{'Araç' if tr else 'Vehicle'} · {receipt.vehicle_description}", body),
        paragraph(f"{'Teslim' if tr else 'Handover'} · {display_date(local.date(), language)} {local:%H:%M}", muted),
    ]
    if receipt.service_summary:
        story.extend([
            paragraph("Yapılan işlemler" if tr else "Work performed", section),
            paragraph(receipt.service_summary, body),
        ])
    if recommendation := receipt.maintenance:
        story.extend([
            paragraph("Sonraki bakım önerisi" if tr else "Next maintenance recommendation", section),
            paragraph(recommendation.title, body),
        ])
        if recommendation.due_date:
            story.append(paragraph(
                f"{'Önerilen tarih' if tr else 'Suggested date'} · {display_date(recommendation.due_date, language)}", muted,
            ))
        if recommendation.due_mileage is not None:
            mileage = number(Decimal(recommendation.due_mileage), language, money=False)
            story.append(paragraph(f"{'Önerilen kilometre' if tr else 'Suggested mileage'} · {mileage} km", muted))
    build_document(doc, story, reference=receipt.work_order_code, language=language)
    return buffer.getvalue()
