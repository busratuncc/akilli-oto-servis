from datetime import date, datetime, time, timedelta, timezone
from typing import Literal
from zoneinfo import ZoneInfo


WORKSHOP_TIMEZONE = ZoneInfo("Europe/Istanbul")
NON_BLOCKING_APPOINTMENT_STATUSES = ("completed", "cancelled", "no_show")
SUGGESTION_HORIZON = timedelta(days=7)
SUGGESTION_STEP = timedelta(minutes=15)
ReminderState = Literal["overdue", "due_soon", "upcoming", "completed", "dismissed"]
ReminderOverdueReason = Literal["date", "mileage", "both"]
DeliveryState = Literal["unscheduled", "planned", "today", "overdue"]


def delivery_state(day: date | None, hour: time | None, now: datetime) -> DeliveryState:
    if day is None:
        return "unscheduled"
    today = now.date()
    if day < today or (day == today and hour is not None and hour < now.time().replace(second=0, microsecond=0)):
        return "overdue"
    return "today" if day == today else "planned"


def delivery_plan_variance(
    finished_at: datetime | None, planned_day: date | None, planned_time: time | None,
) -> int | None:
    if finished_at is None or planned_day is None or planned_time is None:
        return None
    finish = finished_at.astimezone(timezone.utc) if finished_at.tzinfo else finished_at.replace(tzinfo=timezone.utc)
    plan = datetime.combine(planned_day, planned_time, WORKSHOP_TIMEZONE).astimezone(timezone.utc)
    return int((finish - plan).total_seconds())


def normalize_interval(start: datetime, end: datetime) -> tuple[datetime, datetime]:
    """Validate an appointment interval and normalize it to UTC."""
    if start.tzinfo is None or start.utcoffset() is None or end.tzinfo is None or end.utcoffset() is None:
        raise ValueError("Randevu saatleri zaman dilimi bilgisi içermelidir")
    normalized_start = start.astimezone(timezone.utc)
    normalized_end = end.astimezone(timezone.utc)
    if normalized_end <= normalized_start:
        raise ValueError("Randevu bitiş saati başlangıç saatinden sonra olmalıdır")
    if normalized_end - normalized_start > timedelta(hours=24):
        raise ValueError("Tek bir randevu 24 saatten uzun olamaz")
    return normalized_start, normalized_end


def nearby_appointment_slots(
    start: datetime,
    end: datetime,
    occupied: list[tuple[datetime, datetime]],
    *,
    now: datetime,
) -> list[tuple[datetime, datetime]]:
    """Rank free quarter-hour starts by distance, preferring later starts on ties."""
    duration = end - start
    earliest = start - SUGGESTION_HORIZON
    if start >= now:
        earliest = max(earliest, now)
    candidate = earliest.replace(second=0, microsecond=0)
    candidate -= timedelta(minutes=candidate.minute % 15)
    if candidate < earliest:
        candidate += SUGGESTION_STEP
    latest = start + SUGGESTION_HORIZON
    busy = iter(sorted(occupied))
    current = next(busy, None)
    free = []
    while candidate <= latest:
        candidate_end = candidate + duration
        while current and current[1] <= candidate:
            current = next(busy, None)
        if current is None or candidate_end <= current[0]:
            free.append((candidate, candidate_end))
        candidate += SUGGESTION_STEP
    free.sort(key=lambda slot: (abs(slot[0] - start), slot[0] < start))
    return free[:3]


def local_day_start(day: date) -> datetime:
    return datetime.combine(day, time.min, tzinfo=WORKSHOP_TIMEZONE).astimezone(timezone.utc)


def local_day_bounds(day: date) -> tuple[datetime, datetime]:
    return local_day_start(day), local_day_start(day + timedelta(days=1))


def workshop_today(now: datetime | None = None) -> date:
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None or current.utcoffset() is None:
        current = current.replace(tzinfo=timezone.utc)
    return current.astimezone(WORKSHOP_TIMEZONE).date()


def reminder_state(
    *,
    status: str,
    due_date: date | None,
    due_mileage: int | None,
    current_mileage: int | None,
    today: date | None = None,
) -> ReminderState:
    return assess_reminder(
        status=status, due_date=due_date, due_mileage=due_mileage,
        current_mileage=current_mileage, today=today,
    )[0]


def assess_reminder(
    *,
    status: str,
    due_date: date | None,
    due_mileage: int | None,
    current_mileage: int | None,
    today: date | None = None,
) -> tuple[ReminderState, ReminderOverdueReason | None]:
    if status == "completed":
        return "completed", None
    if status == "dismissed":
        return "dismissed", None

    reference_date = today or workshop_today()
    overdue_by_date = due_date is not None and due_date < reference_date
    overdue_by_mileage = (
        due_mileage is not None
        and current_mileage is not None
        and current_mileage >= due_mileage
    )
    if overdue_by_date and overdue_by_mileage:
        return "overdue", "both"
    if overdue_by_date:
        return "overdue", "date"
    if overdue_by_mileage:
        return "overdue", "mileage"

    due_soon_by_date = due_date is not None and due_date <= reference_date + timedelta(days=7)
    due_soon_by_mileage = (
        due_mileage is not None
        and current_mileage is not None
        and current_mileage + 500 >= due_mileage
    )
    if due_soon_by_date or due_soon_by_mileage:
        return "due_soon", None
    return "upcoming", None
