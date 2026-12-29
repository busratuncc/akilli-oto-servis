import csv
import re
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from io import BytesIO, StringIO
from uuid import UUID

from reportlab.graphics.shapes import Drawing, Rect, String
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import KeepTogether, LongTable, SimpleDocTemplate, Spacer, Table, TableStyle

from app import scheduling, schemas
from app.csv_export import csv_cell
from app.date_range import DateRange
from app.pdf_documents import (
    ACCENT, BOLD, BORDER, INK, MARGIN, MUTED, PALE, REGULAR, build_document, display_date, number, paragraph,
    prepare_fonts,
)

LABELS = {
    "title": ("Kalite takibi", "Quality tracking"),
    "start": ("Dönüş başlangıç tarihi", "Return date from"),
    "end": ("Dönüş bitiş tarihi", "Return date through"),
    "dates": ("Dönüş tarih aralığı", "Return date range"),
    "recorded_start": ("Neden kayıt başlangıç tarihi", "Cause recording date from"),
    "recorded_end": ("Neden kayıt bitiş tarihi", "Cause recording date through"),
    "selected_vehicle": ("Seçilen araç", "Selected vehicle"),
    "reason_filter": ("Tekrar nedeni filtresi", "Recurrence cause filter"),
    "reason_status": ("Tekrar nedeni durumu", "Cause recording status"),
    "warranty_status": ("Garanti durumu", "Warranty status"),
    "warranty_filter": ("Garanti durumu filtresi", "Warranty status filter"),
    "warranty_reason": ("Garanti kararı gerekçesi", "Reason for the warranty decision"),
    "warranty_counts": ("Garanti durumuna göre iş sayısı", "Work orders by warranty status"),
    "recorded_count": ("Nedeni kaydedilen işler", "Jobs with a recorded cause"),
    "missing_count": ("Nedeni kaydedilmeyen işler", "Jobs without a recorded cause"),
    "recorded_rate": ("Nedeni kaydedilen iş oranı (%)", "Jobs with a recorded cause (%)"),
    "missing_rate": ("Nedeni kaydedilmeyen iş oranı (%)", "Jobs without a recorded cause (%)"),
    "has_reason": ("Kaydedildi", "Recorded"),
    "reviewer_filter": ("Kaydeden usta filtresi", "Recorded by filter"),
    "reviewer": ("Kaydeden usta", "Recorded by"),
    "recorded": ("Neden kayıt tarihi ve saati", "Cause recorded at"),
    "pdf_reviewer": ("Kaydeden usta ve kayıt zamanı", "Recorder and recording time"),
    "unknown_reviewer": ("Kaydeden bilinmiyor", "Recorder unavailable"),
    "all_dates": ("Tüm tarihler", "All dates"),
    "all_vehicles": ("Tüm araçlar", "All vehicles"),
    "unknown_vehicle": ("Araç bulunamadı", "Vehicle unavailable"),
    "total_jobs": ("Toplam iş sayısı", "Total work orders"),
    "vehicles": ("Geri dönen araç sayısı", "Vehicles that returned"),
    "average": ("Ortalama dönüş süresi (gün)", "Average time to return (days)"),
    "measured": ("Süresi hesaplanan dönüşler", "Returns with known intervals"),
    "vehicle": ("Araç", "Vehicle"),
    "previous": ("Önceki onarım", "Previous repair"),
    "visit": ("Dönüş iş emri", "Return work order"),
    "returned": ("Dönüş tarihi", "Return date"),
    "duration": ("Dönüş süresi (gün)", "Time to return (days)"),
    "baseline": ("Hesaplama başlangıcı", "Measured from"),
    "pdf_baseline": ("Başlangıç", "Measured from"),
    "reason": ("Tekrar nedeni", "Cause of recurrence"),
    "delivery": ("Önceki teslim", "Previous handover"),
    "repair_completion": ("Onarım bitişi", "Repair completion"),
    "no_records": ("Seçili filtrelere uygun dönüş kaydı yok.", "No return visits match the selected filters."),
    "not_measured": ("Hesaplanamadı", "Unavailable"),
    "no_reason": ("Kaydedilmedi", "Not recorded"),
}
COMMON_HEADERS = ("vehicle", "previous", "visit", "returned", "duration", "baseline")
WARRANTY_HEADERS = ("warranty_status", "warranty_reason")
CSV_HEADERS = (*COMMON_HEADERS, "reviewer", "recorded", "reason", *WARRANTY_HEADERS)
PDF_HEADERS = (*COMMON_HEADERS[:-1], "pdf_baseline", "pdf_reviewer", "reason", *WARRANTY_HEADERS)
WARRANTY_LABELS: dict[schemas.WarrantyStatusFilter, tuple[str, str]] = {
    "covered": ("Garanti kapsamında", "Covered"),
    "partial": ("Kısmen garanti kapsamında", "Partially covered"),
    "not_covered": ("Garanti dışında", "Not covered"),
    "under_review": ("İnceleme gerekiyor", "Needs review"),
    "unrecorded": ("Karar kaydedilmemiş", "No decision recorded"),
}
WARRANTY_FILENAME_SUFFIXES: dict[schemas.WarrantyStatusFilter, str] = {
    "covered": "garanti-kapsaminda",
    "partial": "kismen-garanti-kapsaminda",
    "not_covered": "garanti-disinda",
    "under_review": "garanti-inceleme-gerekiyor",
    "unrecorded": "garanti-karari-kaydedilmemis",
}
FILENAME_FOLD = str.maketrans("İıÇçĞğÖöŞşÜü", "IiCcGgOoSsUu")
MAX_EXPORT_FILENAME_LENGTH = 200  # The mobile report downloader accepts this length, including the extension.
RECORDED_COLOR = colors.HexColor("#168765")
MISSING_COLOR = colors.HexColor("#7857c5")
WARRANTY_COLORS = {
    "covered": RECORDED_COLOR,
    "partial": colors.HexColor("#3468d4"),
    "not_covered": colors.HexColor("#c34e44"),
    "under_review": MISSING_COLOR,
    "unrecorded": colors.HexColor("#687789"),
}


def label(name: str, language: schemas.Language) -> str:
    return LABELS[name][0 if language == "tr" else 1]


def _warranty_label(status: schemas.WarrantyStatusFilter, language: schemas.Language) -> str:
    return WARRANTY_LABELS[status][0 if language == "tr" else 1]


def _date_range_suffix(dates: DateRange) -> str | None:
    start, end = dates.start_date, dates.end_date
    if start and end:
        return f"{start.isoformat()}_{end.isoformat()}"
    if start:
        return f"baslangic-{start.isoformat()}"
    if end:
        return f"bitis-{end.isoformat()}"
    return None


def export_filename(
    dates: DateRange, recorded_dates: DateRange, reason_status: schemas.RepeatRepairReasonStatus | None,
    *, warranty_status: schemas.WarrantyStatusFilter | None, vehicle_filename_code: str | None,
    reviewer_filename_name: str | None, reason: str,
) -> str:
    parts = ["kalite-takibi"]
    if vehicle_filename_code is not None:
        parts.append(f"arac-{vehicle_filename_code}")
    if reason_status is not None:
        parts.append("neden-kaydedildi" if reason_status == "recorded" else "neden-kaydedilmedi")

    return_suffix = _date_range_suffix(dates)
    recorded_suffix = _date_range_suffix(recorded_dates)
    if return_suffix:
        parts.append(f"donus-{return_suffix}")
    if recorded_suffix:
        parts.append(f"kayit-{recorded_suffix}")
    if warranty_status is not None:
        parts.append(WARRANTY_FILENAME_SUFFIXES[warranty_status])
    filename = "-".join(parts)
    available = MAX_EXPORT_FILENAME_LENGTH - len(filename) - len(".pdf")
    search = ""
    if reason:
        search = _filename_slug(reason) or "-".join(f"u{ord(char):04x}" for char in reason if not char.isspace())
        available -= len("-arama-")
    if reviewer_filename_name is not None:
        available -= len("-usta-")
        # Long names leave room for the search term when both filters are set.
        reviewer_limit = available - min(len(search), available // 2)
        reviewer = reviewer_filename_name[:reviewer_limit].rstrip("-_")
        filename += f"-usta-{reviewer}"
        available -= len(reviewer)
    if search:
        filename += f"-arama-{search[:available].rstrip('-_')}"
    return filename


def _filename_slug(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "-", value.translate(FILENAME_FOLD)).strip("-_")


def filename_component(value: str, record_id: UUID) -> str:
    return _filename_slug(value) or record_id.hex[:8]


def _order_code(order_id: UUID) -> str:
    return f"SE-{order_id.hex[:6].upper()}"


def _filter_rows(
    dates: DateRange, selected_vehicle: str | None, language: schemas.Language, reason: str, selected_reviewer: str | None,
    *, recorded_dates: DateRange, reason_status: schemas.RepeatRepairReasonStatus | None,
    warranty_status: schemas.WarrantyStatusFilter | None,
) -> list[tuple[str, str]]:
    rows = [
        (label(key, language), display_date(day, language))
        for key, day in (("start", dates.start_date), ("end", dates.end_date)) if day is not None
    ]
    if not rows:
        rows.append((label("dates", language), label("all_dates", language)))
    rows.extend(
        (label(key, language), display_date(day, language))
        for key, day in (("recorded_start", recorded_dates.start_date), ("recorded_end", recorded_dates.end_date))
        if day is not None
    )
    rows.append((label("selected_vehicle", language), selected_vehicle or label("all_vehicles", language)))
    if reason:
        rows.append((label("reason_filter", language), reason))
    if reason_status is not None:
        status_label = "has_reason" if reason_status == "recorded" else "no_reason"
        rows.append((label("reason_status", language), label(status_label, language)))
    if warranty_status is not None:
        rows.append((label("warranty_filter", language), _warranty_label(warranty_status, language)))
    if selected_reviewer is not None:
        rows.append((label("reviewer_filter", language), selected_reviewer))
    return rows


def _percentage(count: int, total: int) -> Decimal:
    return (Decimal(100 * count) / total if total else Decimal(0)).quantize(
        Decimal("0.1"), rounding=ROUND_HALF_UP,
    )


def _format_percentage(rate: Decimal, language: schemas.Language) -> str:
    value = number(rate, language, money=False)
    return f"%{value}" if language == "tr" else f"{value}%"


def _summary_rows(data: schemas.RepeatRepairQualityPage, language: schemas.Language, *, for_pdf: bool):
    summary = data.summary
    total_jobs = len(data.rows)
    average: float | str | None = summary.average_days_to_return
    if for_pdf:
        average = label("not_measured", language) if average is None else number(Decimal(str(average)), language, money=False)
    rows = [
        (label("total_jobs", language), total_jobs),
        (label("vehicles", language), summary.vehicle_count),
        (label("average", language), average),
        (label("measured", language), summary.measured_returns),
    ]
    for count_label, rate_label, count in (
        ("recorded_count", "recorded_rate", summary.reason_recorded_count),
        ("missing_count", "missing_rate", summary.reason_missing_count),
    ):
        rate = _percentage(count, total_jobs)
        if for_pdf:
            rows.append((label(count_label, language), f"{count} · {_format_percentage(rate, language)}"))
        else:
            rows.extend(((label(count_label, language), count), (label(rate_label, language), rate)))
    return rows


def _warranty_summary_rows(
    data: schemas.RepeatRepairQualityPage, language: schemas.Language, *, for_pdf: bool,
) -> list[tuple[str, int | Decimal | str]]:
    rows: list[tuple[str, int | Decimal | str]] = []
    for status in WARRANTY_LABELS:
        name = _warranty_label(status, language)
        count = data.summary.warranty_counts[status]
        rate = _percentage(count, len(data.rows))
        if for_pdf:
            rows.append((name, f"{count} · {_format_percentage(rate, language)}"))
        else:
            rows.extend(((name, count), (f"{name} (%)", rate)))
    return rows


def _reason_distribution(data: schemas.RepeatRepairQualityPage, language: schemas.Language, width: float) -> Drawing:
    chart = Drawing(width, 27)
    chart.add(Rect(0, 17, width, 8, fillColor=BORDER, strokeColor=None))
    if data.rows:
        recorded_width = width * data.summary.reason_recorded_count / len(data.rows)
        for left, span, color in ((0, recorded_width, RECORDED_COLOR), (recorded_width, width - recorded_width, MISSING_COLOR)):
            if span > 0:
                chart.add(Rect(left, 17, span, 8, fillColor=color, strokeColor=None))
    for left, key, color in ((0, "has_reason", RECORDED_COLOR), (92, "no_reason", MISSING_COLOR)):
        chart.add(Rect(left, 3, 7, 7, fillColor=color, strokeColor=None))
        chart.add(String(left + 12, 3, label(key, language), fontName=REGULAR, fontSize=8, fillColor=MUTED))
    return chart


def _warranty_distribution(data: schemas.RepeatRepairQualityPage, width: float) -> Drawing:
    chart = Drawing(width, 8)
    chart.add(Rect(0, 0, width, 8, fillColor=BORDER, strokeColor=None))
    total = len(data.rows)
    left = 0.0
    for status in WARRANTY_LABELS:
        count = data.summary.warranty_counts[status]
        if count and total:
            segment_width = width * count / total
            chart.add(Rect(left, 0, segment_width, 8, fillColor=WARRANTY_COLORS[status], strokeColor=None))
            left += segment_width
    return chart


def _report_timestamp(value: datetime, language: schemas.Language, *, for_pdf: bool) -> str:
    local = value.astimezone(scheduling.WORKSHOP_TIMEZONE)
    return f"{display_date(local.date(), language)} {local:%H:%M}" if for_pdf else local.isoformat(timespec="seconds")


def _row_values(row: schemas.RepeatRepairQualityRow, language: schemas.Language, *, for_pdf: bool):
    previous = _order_code(row.previous_order_id)
    duration = row.days_to_return
    reason = row.repeat_reason
    reviewer = row.reviewer_name or (label("unknown_reviewer", language) if reason else "")
    recorded_at = _report_timestamp(row.reason_recorded_at, language, for_pdf=for_pdf) if row.reason_recorded_at else ""
    if for_pdf:
        if row.previous_actions or row.previous_diagnosis:
            previous += "\n" + (row.previous_actions or row.previous_diagnosis or "")
        if duration is None:
            duration = label("not_measured", language)
        if not reason:
            reason = label("no_reason", language)
    attribution = ["\n".join(filter(None, (reviewer, recorded_at)))] if for_pdf else [reviewer, recorded_at]
    warranty = row.warranty_decision
    return [
        f"{row.vehicle_code} · {row.vehicle_description}", previous, _order_code(row.work_order_id),
        _report_timestamp(row.returned_at, language, for_pdf=for_pdf), duration,
        label(row.return_clock, language) if row.return_clock else "",
        *attribution, reason,
        _warranty_label(warranty.status if warranty else "unrecorded", language),
        warranty.reason if warranty else None,
    ]


def render_csv(
    data: schemas.RepeatRepairQualityPage, dates: DateRange, selected_vehicle: str | None, language: schemas.Language,
    *, reason: str = "", selected_reviewer: str | None = None, recorded_dates: DateRange,
    reason_status: schemas.RepeatRepairReasonStatus | None,
    warranty_status: schemas.WarrantyStatusFilter | None,
) -> str:
    output = StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow([label(key, language) for key in CSV_HEADERS])
    for row in data.rows:
        writer.writerow([csv_cell(value) for value in _row_values(row, language, for_pdf=False)])
    writer.writerow([])
    for name, value in [
        *_summary_rows(data, language, for_pdf=False),
        (label("warranty_counts", language), ""),
        *_warranty_summary_rows(data, language, for_pdf=False),
        *_filter_rows(dates, selected_vehicle, language, reason, selected_reviewer,
                      recorded_dates=recorded_dates, reason_status=reason_status, warranty_status=warranty_status),
    ]:
        writer.writerow([name, csv_cell(value), *([""] * (len(CSV_HEADERS) - 2))])
    return "\ufeff" + output.getvalue()


def render_pdf(
    data: schemas.RepeatRepairQualityPage, dates: DateRange, selected_vehicle: str | None,
    workshop: str, language: schemas.Language,
    *, reason: str = "", selected_reviewer: str | None = None, recorded_dates: DateRange,
    reason_status: schemas.RepeatRepairReasonStatus | None,
    warranty_status: schemas.WarrantyStatusFilter | None,
) -> bytes:
    prepare_fonts()
    page_size = landscape(A4)
    buffer = BytesIO()
    title = label("title", language)
    doc = SimpleDocTemplate(
        buffer, pagesize=page_size, leftMargin=MARGIN, rightMargin=MARGIN,
        topMargin=48, bottomMargin=48, title=title, author=workshop,
    )
    body = ParagraphStyle("qualityBody", fontName=REGULAR, fontSize=8, leading=11, textColor=INK)
    caption = ParagraphStyle("qualityCaption", parent=body, fontName=BOLD, textColor=ACCENT, spaceAfter=4)
    heading = ParagraphStyle("qualityTitle", parent=body, fontName=BOLD, fontSize=23, leading=29, spaceAfter=7)
    meta = ParagraphStyle("qualityMeta", parent=body, textColor=MUTED, spaceAfter=3)
    header = ParagraphStyle("qualityHeader", parent=body, fontName=BOLD, textColor=colors.white)
    stat_value = ParagraphStyle("qualityStat", parent=body, fontName=BOLD, fontSize=14, leading=18)
    stat_unavailable = ParagraphStyle("qualityStatUnavailable", parent=stat_value, fontSize=10)
    width = page_size[0] - 2 * MARGIN - 12

    story = [paragraph(workshop, caption), paragraph(title, heading)]
    story.extend(paragraph(f"{name} · {value}", meta) for name, value in
                 _filter_rows(dates, selected_vehicle, language, reason, selected_reviewer,
                              recorded_dates=recorded_dates, reason_status=reason_status, warranty_status=warranty_status))
    card_style = TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), PALE),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LINEBELOW", (0, -1), (-1, -1), 0.4, BORDER),
        ("TOPPADDING", (0, 0), (-1, 0), 8),
        ("BOTTOMPADDING", (0, -1), (-1, -1), 8),
    ])

    def stat_cards(rows):
        stats = [
            [paragraph(name, meta), paragraph(str(value), stat_unavailable if value == label("not_measured", language) else stat_value)]
            for name, value in rows
        ]
        return Table(list(zip(*stats)), colWidths=[width / len(stats)] * len(stats), hAlign="LEFT", style=card_style)

    warranty_cards = stat_cards(_warranty_summary_rows(data, language, for_pdf=True))
    warranty_cards.setStyle(TableStyle([
        ("LINEABOVE", (index, 0), (index, 0), 2, WARRANTY_COLORS[status])
        for index, status in enumerate(WARRANTY_LABELS)
    ]))
    story.extend([
        Spacer(1, 6), stat_cards(_summary_rows(data, language, for_pdf=True)),
        Spacer(1, 9), _reason_distribution(data, language, width), Spacer(1, 8),
        KeepTogether([
            paragraph(label("warranty_counts", language), caption),
            warranty_cards, Spacer(1, 6), _warranty_distribution(data, width), Spacer(1, 11),
        ]),
    ])

    if data.rows:
        rows = [[paragraph(label(key, language), header) for key in PDF_HEADERS]]
        rows.extend([paragraph("" if value is None else str(value), body)
                     for value in _row_values(row, language, for_pdf=True)] for row in data.rows)
        table = LongTable(
            rows, colWidths=[73, 77, 62, 64, 80, 63, 77, 86, 75, width - 657],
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
        story.append(paragraph(label("no_records", language), body))
    build_document(doc, story, reference=title, language=language)
    return buffer.getvalue()
