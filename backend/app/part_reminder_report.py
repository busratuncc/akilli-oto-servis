from collections import Counter
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from datetime import timedelta
from io import BytesIO
from typing import NamedTuple
from uuid import UUID

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import KeepTogether, LongTable, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models, scheduling, schemas
from app.date_range import DateRange
from app.pdf_documents import (
    ACCENT, BOLD, BORDER, INK, MARGIN, MUTED, PALE, REGULAR, build_document, display_date, paragraph, prepare_fonts,
)

HEADERS = {
    "tr": ("Gönderen", "Gönderim tarihi", "İş emri", "Sonuç", "Atlanma nedeni", "Usta", "Okunma durumu", "Okunma tarihi", "Okunma süresi"),
    "en": ("Sender", "Sent at", "Work order", "Result", "Skip reason", "Mechanic", "Read status", "Read at", "Time to read"),
}
RESULTS = {
    "sent": ("Gönderildi", "Sent"),
    "skipped": ("Atlandı", "Skipped"),
    "failed": ("Gönderim doğrulanamadı", "Delivery unconfirmed"),
}
READ_STATES = {
    "read": ("Okundu", "Read"),
    "unread": ("Okunmadı", "Unread"),
    "unavailable": ("Okunma bilgisi yok", "Read status unavailable"),
    "reader_unknown": ("Okuyan hesap bilinmiyor", "Reader account unknown"),
    "other_reader": ("Başka hesap okudu", "Read by another account"),
    "not_sent": ("Hatırlatma gönderilmedi", "Reminder not sent"),
}
SUMMARY_TITLE = {"tr": "Gönderim özeti", "en": "Delivery summary"}
FILTERS_TITLE = {"tr": "Uygulanan filtreler", "en": "Applied filters"}
SORT_LABELS = {
    "read_asc": ("Okunma süresi • En kısadan en uzuna", "Time to read • Shortest first"),
    "read_desc": ("Okunma süresi • En uzundan en kısaya", "Time to read • Longest first"),
    None: ("En yeni gönderimler", "Newest sends"),
}
DURATION_FILTER_LABELS = {
    "shortest": ("En kısa okunma süresi", "Shortest time to read"),
    "longest": ("En uzun okunma süresi", "Longest time to read"),
}
DELAY_UNITS = {
    "seconds": (1, "saniye", "second"),
    "minutes": (60, "dakika", "minute"),
    "hours": (3600, "saat", "hour"),
}
DURATION_LABELS = {
    "tr": ("Ortalama okunma süresi", "En kısa okunma süresi", "En uzun okunma süresi"),
    "en": ("Average time to read", "Shortest time to read", "Longest time to read"),
}
SUMMARY_LABELS = {
    "sent": ("Gönderilen", "Sent"),
    "skipped": ("Atlanan", "Skipped"),
    "failed": ("Gönderimi doğrulanamayan", "Delivery unconfirmed"),
    "read": READ_STATES["read"],
    "unread": READ_STATES["unread"],
    "read_late": ("1 saatten geç okunanlar", "Read after more than 1 hour"),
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


class ReportRow(NamedTuple):
    actor: str
    sent_at: str
    order_code: str
    status: schemas.PartReminderResultStatus
    reason: str
    technician: str
    read_state: schemas.PartReminderReadState
    read_at: str
    read_delay_seconds: int | None
    read_late: bool


ResultKey = tuple[UUID, UUID, UUID]
LATE_READ_THRESHOLD = timedelta(hours=1)


def report_timestamp(value: str) -> str:
    return value[:19].replace("T", "\n")


def result_label(status: schemas.PartReminderResultStatus, language: schemas.Language) -> str:
    return RESULTS[status][0 if language == "tr" else 1]


def read_state_label(status: schemas.PartReminderReadState, language: schemas.Language) -> str:
    return READ_STATES[status][0 if language == "tr" else 1]


def format_read_delay(seconds: int | None, language: schemas.Language) -> str:
    if seconds is None:
        return ""
    units = ("gün", "sa", "dk", "sn") if language == "tr" else ("d", "h", "min", "s")
    parts = []
    for size, unit in zip((86400, 3600, 60, 1), units):
        count, seconds = divmod(seconds, size)
        if count:
            parts.append(f"{count} {unit}")
    return " ".join(parts) if parts else f"0 {units[-1]}"


@dataclass
class ReadDelayRange:
    minimum: int | None = None
    maximum: int | None = None
    minimum_unit: schemas.PartReminderReadUnit = "seconds"
    maximum_unit: schemas.PartReminderReadUnit = "seconds"

    @property
    def active(self) -> bool:
        return self.minimum is not None or self.maximum is not None

    def contains(self, seconds: int | None) -> bool:
        if not self.active:
            return True
        return seconds is not None and (
            (self.minimum is None or seconds >= self.minimum)
            and (self.maximum is None or seconds <= self.maximum)
        )

    def conditions(self, duration):
        if self.minimum is not None:
            yield duration >= self.minimum
        if self.maximum is not None:
            yield duration <= self.maximum


def format_read_delay_bound(seconds: int, unit: schemas.PartReminderReadUnit, language: schemas.Language) -> str:
    multiplier, turkish_label, english_label = DELAY_UNITS[unit]
    if seconds % multiplier:
        multiplier, turkish_label, english_label = DELAY_UNITS["seconds"]
    value = seconds // multiplier
    if language == "tr":
        return f"{value} {turkish_label}"
    suffix = "" if value == 1 else "s"
    return f"{value} {english_label}{suffix}"


def read_delay_range_summary(duration_range: ReadDelayRange, language: schemas.Language) -> tuple[str, str] | None:
    tr = language == "tr"
    limits = []
    if duration_range.minimum is not None:
        minimum = format_read_delay_bound(duration_range.minimum, duration_range.minimum_unit, language)
        limits.append(f"{'En az' if tr else 'At least'} {minimum}")
    if duration_range.maximum is not None:
        maximum = format_read_delay_bound(duration_range.maximum, duration_range.maximum_unit, language)
        limits.append(f"{'En fazla' if tr else 'At most'} {maximum}")
    if not limits:
        return None
    return ("Okunma süresi aralığı" if tr else "Time-to-read range", " · ".join(limits))


def filter_summary(
    date_range: DateRange, sender_name: str | None, technician_name: str | None,
    outcome: schemas.PartReminderResultStatus | None, read_state: schemas.PartReminderReadFilter | None,
    search: str, sort: schemas.PartReminderReadSort | None, read_duration: schemas.PartReminderDurationFilter | None,
    duration_range: ReadDelayRange, language: schemas.Language,
) -> list[tuple[str, str]]:
    tr = language == "tr"
    locale = 0 if tr else 1
    values = []
    date_labels = ("Başlangıç", "Bitiş") if tr else ("From", "Through")
    dates = " · ".join(
        f"{label} {display_date(day, language)}"
        for label, day in zip(date_labels, (date_range.start_date, date_range.end_date)) if day is not None
    )
    if dates:
        values.append(("Tarih aralığı" if tr else "Date range", dates))
    if sender_name is not None:
        values.append(("Gönderen" if tr else "Sender", sender_name))
    if technician_name is not None:
        values.append(("Usta" if tr else "Mechanic", technician_name))
    if outcome is not None:
        values.append(("Gönderim sonucu" if tr else "Delivery result", result_label(outcome, language)))
    if read_state is not None:
        values.append(("Okunma durumu" if tr else "Read status", SUMMARY_LABELS[read_state][locale]))
    if read_duration is not None:
        values.append(("Okunma süresi seçimi" if tr else "Time-to-read selection", DURATION_FILTER_LABELS[read_duration][locale]))
    if search.strip():
        values.append(("Arama" if tr else "Search", search.strip()))
    values.append(("Sıralama" if tr else "Sort by", SORT_LABELS[sort][locale]))
    if range_summary := read_delay_range_summary(duration_range, language):
        values.append(range_summary)
    return values


@dataclass
class ReadDelayStats:
    total: int = 0
    count: int = 0
    shortest: int | None = None
    longest: int | None = None

    @property
    def average(self) -> int | None:
        return self.total // self.count if self.count else None

    def add_group(self, total: int, count: int, shortest: int | None, longest: int | None) -> None:
        if shortest is None or longest is None:
            return
        self.total += total
        self.count += count
        self.shortest = shortest if self.shortest is None else min(self.shortest, shortest)
        self.longest = longest if self.longest is None else max(self.longest, longest)

    def add(self, seconds: int | None) -> None:
        if seconds is not None:
            self.add_group(seconds, 1, seconds, seconds)


def summary_values(
    counts: Mapping[str, int], durations: ReadDelayStats, language: schemas.Language,
) -> list[tuple[str, int | str]]:
    locale = 0 if language == "tr" else 1
    values: list[tuple[str, int | str]] = [
        (labels[locale], counts.get(status, 0)) for status, labels in SUMMARY_LABELS.items()
    ]
    values.extend(
        (label, format_read_delay(seconds, language) or "—")
        for label, seconds in zip(DURATION_LABELS[language], (durations.average, durations.shortest, durations.longest))
    )
    return values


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


def result_key(batch: models.AuditEvent, item: dict) -> ResultKey:
    return batch.id, UUID(item["work_order_id"]), UUID(item["receipt_id"])


def read_receipts(
    db: Session, owner_id: UUID, batches: Iterable[models.AuditEvent],
    search: str, technician_id: UUID | None,
) -> dict[ResultKey, dict]:
    targets = {
        result_key(batch, row): row for batch in batches for row in matching_results(batch, search, technician_id)
        if row["status"] == "sent" or row.get("reason") == "part_reminder_read"
    }
    if not targets:
        return {}
    notice = models.PartReadyNotification
    receipt_ids = {receipt_id for _, _, receipt_id in targets}
    notices = {
        (row.work_order_id, row.receipt_id): row
        for row in db.scalars(
            select(notice).join(models.WorkOrder, models.WorkOrder.id == notice.work_order_id)
            .join(models.Vehicle, models.Vehicle.id == models.WorkOrder.vehicle_id)
            .where(models.Vehicle.owner_id == owner_id, notice.receipt_id.in_(receipt_ids))
        )
    }
    # Each work-order event records when its reminder was sent.
    sent = {key for key, row in targets.items() if row["status"] == "sent"}
    deliveries = {}
    if sent:
        event = models.AuditEvent
        for job_id, sent_at, data in db.execute(
            select(event.entity_id, event.created_at, event.event_data).where(
                event.user_id == owner_id, event.entity_type == "work_order",
                event.event_type == "work_order.part_notification_reminded",
                event.event_data["request_id"].as_string().in_({str(batch_id) for batch_id, _, _ in sent}),
                event.event_data["receipt_id"].as_string().in_({receipt.hex for _, _, receipt in sent}),
            ).order_by(event.created_at, event.id)
        ):
            key = UUID(data["request_id"]), job_id, UUID(data["receipt_id"])
            if key in sent:
                deliveries[key] = sent_at, data.get("recipient_id")

    result = {}
    for key, item in targets.items():
        _, job_id, receipt_id = key
        record = notices.get((job_id, receipt_id))
        sent_at, original_recipient = deliveries.get(key, (None, None))
        if record is None:
            result[key] = {"read_state": "unavailable", "sent_at": sent_at}
            continue
        if record.read_at is None:
            result[key] = {"read_state": "unread", "sent_at": sent_at}
            continue
        recipient = item.get("recipient_id") or original_recipient
        state = "read"
        if item["status"] == "sent":
            if not recipient or not record.read_by_id:
                state = "reader_unknown"
            elif str(record.read_by_id) != recipient:
                state = "other_reader"
        receipt = {"read_state": state, "sent_at": sent_at, "read_at": record.read_at, "read_by_name": record.read_by_name}
        if state == "read" and sent_at is not None:
            delay = schemas.to_utc(record.read_at) - schemas.to_utc(sent_at)
            if delay >= timedelta(0):
                receipt["read_delay_seconds"] = int(delay.total_seconds())
                receipt["read_late"] = delay > LATE_READ_THRESHOLD
        result[key] = receipt
    return result


def notification_read_details(batch: models.AuditEvent, row: dict, receipts: Mapping[ResultKey, dict]) -> dict:
    if receipt := receipts.get(result_key(batch, row)):
        return receipt
    if row["status"] == "sent":
        return {"read_state": "unavailable"}
    return {"read_state": "unavailable" if row.get("reason") == "part_reminder_read" else "not_sent"}


def results_with_read_details(
    batch: models.AuditEvent, search: str, technician_id: UUID | None, receipts: Mapping[ResultKey, dict],
    read_state: schemas.PartReminderReadFilter | None, read_delay_seconds: int | None = None,
    duration_range: ReadDelayRange | None = None,
) -> Iterator[tuple[dict, dict]]:
    for row in matching_results(batch, search, technician_id):
        receipt = notification_read_details(batch, row, receipts)
        matches = receipt.get("read_late") if read_state == "read_late" else read_state in (None, receipt["read_state"])
        seconds = receipt.get("read_delay_seconds")
        if matches and (read_delay_seconds is None or seconds == read_delay_seconds) and (
            duration_range is None or duration_range.contains(seconds)
        ):
            yield row, receipt


def report_rows(
    db: Session, owner_id: UUID, batches: list[models.AuditEvent], language: schemas.Language,
    search: str, technician_id: UUID | None,
    read_state: schemas.PartReminderReadFilter | None = None,
    read_delay_seconds: int | None = None,
    ordered_keys: list[tuple[UUID, str]] | None = None,
    duration_range: ReadDelayRange | None = None,
) -> Iterator[ReportRow]:
    locale = 0 if language == "tr" else 1
    for batch, item, read in history_results(
        db, owner_id, batches, search, technician_id, read_state, read_delay_seconds, ordered_keys, duration_range,
    ):
        code = item.get("reason") or ""
        reason = SKIP_REASONS.get(code, (code, code))[locale] if item["status"] == "skipped" else ""
        read_at = read.get("read_at")
        read_time = schemas.to_utc(read_at).astimezone(scheduling.WORKSHOP_TIMEZONE).isoformat(timespec="seconds") if read_at else ""
        sent_at = read.get("sent_at") or batch.created_at
        sent_time = schemas.to_utc(sent_at).astimezone(scheduling.WORKSHOP_TIMEZONE).isoformat(timespec="seconds")
        yield ReportRow(
            batch.event_data["actor_name"], sent_time, f"SE-{item['work_order_id'][:6].upper()}",
            item["status"], reason, item.get("technician_name") or ("Belirtilmemiş" if language == "tr" else "Not recorded"),
            read["read_state"], read_time, read.get("read_delay_seconds"),
            read.get("read_late", False),
        )


def history_results(
    db: Session, owner_id: UUID, batches: list[models.AuditEvent], search: str, technician_id: UUID | None,
    read_state: schemas.PartReminderReadFilter | None, read_delay_seconds: int | None,
    ordered_keys: list[tuple[UUID, str]] | None = None,
    duration_range: ReadDelayRange | None = None,
) -> Iterator[tuple[models.AuditEvent, dict, dict]]:
    receipts = read_receipts(db, owner_id, batches, search, technician_id)
    results = (
        (batch, item, read)
        for batch in batches
        for item, read in results_with_read_details(
            batch, search, technician_id, receipts, read_state, read_delay_seconds, duration_range,
        )
    )
    if ordered_keys is None:
        yield from results
        return
    by_key = {(batch.id, item["work_order_id"]): (batch, item, read) for batch, item, read in results}
    for key in ordered_keys:
        if key in by_key:
            yield by_key[key]


def render_pdf(
    entries: list[ReportRow], workshop: str, language: schemas.Language, filters: list[tuple[str, str]],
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
    timestamp = ParagraphStyle("reminderTimestamp", parent=body, fontSize=8, leading=12)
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
    counts = Counter(entry.status for entry in entries)
    counts.update(entry.read_state for entry in entries)
    counts["read_late"] = sum(entry.read_late for entry in entries)
    durations = ReadDelayStats()
    for entry in entries:
        durations.add(entry.read_delay_seconds)
    summary_cells = [paragraph(f"{label} {value}", summary_body) for label, value in summary_values(counts, durations, language)]
    count_cells, duration_cells = summary_cells[:len(SUMMARY_LABELS)], summary_cells[len(SUMMARY_LABELS):]
    narrow_column = (width - 172 - 158) / 4
    summary = Table(
        [count_cells, [duration_cells[0], "", duration_cells[1], "", duration_cells[2], ""]],
        colWidths=[narrow_column, narrow_column, 172, narrow_column, narrow_column, 158], hAlign="LEFT",
    )
    summary.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), PALE),
        ("BOX", (0, 0), (-1, -1), 0.5, BORDER),
        ("LINEAFTER", (0, 0), (-2, 0), 0.5, BORDER),
        ("LINEBELOW", (0, 0), (-1, 0), 0.5, BORDER),
        ("SPAN", (0, 1), (1, 1)),
        ("SPAN", (2, 1), (3, 1)),
        ("SPAN", (4, 1), (5, 1)),
        ("LINEAFTER", (1, 1), (1, 1), 0.5, BORDER),
        ("LINEAFTER", (3, 1), (3, 1), 0.5, BORDER),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
    ]))
    story.extend([Spacer(1, 8), paragraph(SUMMARY_TITLE[language], summary_heading)])
    story.extend([summary, Spacer(1, 12)])
    filter_rows = [[paragraph(label, summary_body), paragraph(value, body)] for label, value in filters]
    filter_table = Table(filter_rows, colWidths=[145, width - 145], hAlign="LEFT")
    filter_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (0, -1), PALE),
        ("BOX", (0, 0), (-1, -1), 0.5, BORDER),
        ("LINEBELOW", (0, 0), (-1, -2), 0.35, BORDER),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    story.extend([KeepTogether([paragraph(FILTERS_TITLE[language], summary_heading), filter_table]), Spacer(1, 12)])

    if entries:
        table_rows = [[paragraph(label, header) for label in HEADERS[language]]]
        for entry in entries:
            values = (
                entry.actor, report_timestamp(entry.sent_at), entry.order_code, result_label(entry.status, language),
                entry.reason, entry.technician, read_state_label(entry.read_state, language),
                report_timestamp(entry.read_at), format_read_delay(entry.read_delay_seconds, language),
            )
            table_rows.append([paragraph(value, timestamp if index in (1, 7) else body) for index, value in enumerate(values)])
        table = LongTable(
            table_rows, colWidths=[90, 82, 73, 73, width - 626, 80, 70, 82, 76], repeatRows=1, hAlign="LEFT",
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
