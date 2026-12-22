from collections import Counter
from collections.abc import Iterable, Iterator, Mapping
from io import BytesIO
from uuid import UUID

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import LongTable, SimpleDocTemplate, Spacer, Table, TableStyle

from app import models, scheduling, schemas
from app.date_range import DateRange
from app.pdf_documents import (
    ACCENT, BOLD, BORDER, INK, MARGIN, MUTED, PALE, REGULAR, build_document, display_date, paragraph, prepare_fonts,
)

HEADERS = {
    "tr": ("Gönderen", "Gönderim tarihi", "İş emri", "Sonuç", "Atlanma nedeni", "Usta"),
    "en": ("Sender", "Sent at", "Work order", "Result", "Skip reason", "Mechanic"),
}
RESULTS = {
    "sent": ("Gönderildi", "Sent"),
    "skipped": ("Atlandı", "Skipped"),
    "failed": ("Gönderim doğrulanamadı", "Delivery unconfirmed"),
}
SUMMARY_TITLE = {"tr": "Gönderim özeti", "en": "Delivery summary"}
SUMMARY_LABELS = {
    "sent": ("Gönderilen", "Sent"),
    "skipped": ("Atlanan", "Skipped"),
    "failed": ("Gönderimi doğrulanamayan", "Delivery unconfirmed"),
}
SKIP_REASONS = {
    "part_reminder_cooldown": ("Son hatırlatmanın üzerinden 5 dakika geçmedi.", "The last reminder was sent less than 5 minutes ago."),
    "part_reminder_read": ("Usta parça bildirimini okudu.", "The mechanic read the parts notification."),
    "part_reminder_closed": ("İş emri kapandı.", "The work order was closed."),
    "part_reminder_changed": ("Parça bildirimi artık güncel değil.", "The parts notification is no longer current."),
    "part_reminder_no_recipient": ("Sorumlu ustanın aktif bildirim hesabı yok.", "The assigned mechanic has no active notification account."),
    "part_reminder_not_overdue": ("Son hatırlatmanın üzerinden bir saat geçmedi.", "The last reminder was sent less than an hour ago."),
    "notFound": ("İş emrine artık erişilemiyor.", "The work order is no longer accessible."),
}


ReportRow = tuple[str, str, str, schemas.PartReminderResultStatus, str, str]


def result_label(status: schemas.PartReminderResultStatus, language: schemas.Language) -> str:
    return RESULTS[status][0 if language == "tr" else 1]


def summary_counts(counts: Mapping[str, int], language: schemas.Language) -> list[tuple[str, int]]:
    locale = 0 if language == "tr" else 1
    return [(labels[locale], counts.get(status, 0)) for status, labels in SUMMARY_LABELS.items()]


def normalize_search(value: str) -> str:
    return value.strip().replace("İ", "i").lower()


def matching_results(batch: models.AuditEvent, search: str, technician_id: UUID | None = None):
    for item in batch.event_data["results"]:
        if technician_id is not None and item.get("technician_id") != str(technician_id):
            continue
        order_code = f"se-{item['work_order_id'][:6].lower()}"
        vehicle_code = normalize_search(item.get("vehicle_code") or "")
        if not search or search in order_code or search in vehicle_code:
            yield item


def report_rows(
    batches: Iterable[models.AuditEvent], language: schemas.Language, search: str = "", technician_id: UUID | None = None,
) -> Iterator[ReportRow]:
    locale = 0 if language == "tr" else 1
    for batch in batches:
        sent_at = schemas.to_utc(batch.created_at).astimezone(scheduling.WORKSHOP_TIMEZONE).isoformat(timespec="seconds")
        for item in matching_results(batch, search, technician_id):
            code = item.get("reason") or ""
            reason = SKIP_REASONS.get(code, (code, code))[locale] if item["status"] == "skipped" else ""
            yield (
                batch.event_data["actor_name"], sent_at, f"SE-{item['work_order_id'][:6].upper()}",
                item["status"], reason, item.get("technician_name") or ("Belirtilmemiş" if language == "tr" else "Not recorded"),
            )


def render_pdf(
    entries: list[ReportRow], workshop: str, date_range: DateRange, language: schemas.Language,
) -> bytes:
    prepare_fonts()
    tr = language == "tr"
    title = "Toplu hatırlatma geçmişi" if tr else "Bulk reminder history"
    page_size = landscape(A4)
    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=page_size, leftMargin=MARGIN, rightMargin=MARGIN,
        topMargin=48, bottomMargin=48, title=title, author=workshop,
    )
    body = ParagraphStyle("reminderBody", fontName=REGULAR, fontSize=9, leading=13, textColor=INK)
    header = ParagraphStyle("reminderHeader", parent=body, fontName=BOLD, textColor=colors.white)
    caption = ParagraphStyle("reminderCaption", parent=body, fontName=BOLD, textColor=ACCENT, spaceAfter=4)
    heading = ParagraphStyle("reminderTitle", parent=body, fontName=BOLD, fontSize=23, leading=29, spaceAfter=6)
    meta = ParagraphStyle("reminderMeta", parent=body, textColor=MUTED, spaceAfter=3)
    summary_heading = ParagraphStyle("reminderSummaryHeading", parent=body, fontName=BOLD, spaceAfter=4, keepWithNext=True)
    summary_body = ParagraphStyle("reminderSummaryBody", parent=body, fontName=BOLD)
    width = page_size[0] - 2 * MARGIN - 12
    story = [
        paragraph(workshop, caption),
        paragraph(title, heading),
        paragraph(f"{len(entries)} iş emri sonucu · İstanbul saati" if tr else f"{len(entries)} work-order results · Istanbul time", meta),
    ]
    date_labels = ("Başlangıç", "Bitiş") if tr else ("From", "Through")
    dates = " · ".join(
        f"{label} {display_date(day, language)}"
        for label, day in zip(date_labels, (date_range.start_date, date_range.end_date)) if day is not None
    )
    if dates:
        story.append(paragraph(dates, meta))
    counts = Counter(entry[3] for entry in entries)
    summary = Table(
        [[paragraph(f"{label} {count}", summary_body) for label, count in summary_counts(counts, language)]],
        colWidths=[width / 3] * 3, hAlign="LEFT",
    )
    summary.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), PALE),
        ("BOX", (0, 0), (-1, -1), 0.5, BORDER),
        ("LINEAFTER", (0, 0), (1, 0), 0.5, BORDER),
        ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
    ]))
    story.extend([Spacer(1, 8), paragraph(SUMMARY_TITLE[language], summary_heading), summary, Spacer(1, 12)])

    if entries:
        table_rows = [[paragraph(label, header) for label in HEADERS[language]]]
        for sender, sent_at, order_code, result, reason, technician in entries:
            display_time = f"{sent_at[:10]} {sent_at[11:19]}"
            values = (sender, display_time, order_code, result_label(result, language), reason, technician)
            table_rows.append([paragraph(value, body) for value in values])
        table = LongTable(
            table_rows, colWidths=[144, 117, 73, 113, width - 592, 145], repeatRows=1, hAlign="LEFT",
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
        message = "Bu filtrelere uyan toplu hatırlatma yok." if tr else "No bulk reminders match these filters."
        story.append(paragraph(message, body))

    build_document(doc, story, reference=title, language=language)
    return buffer.getvalue()
