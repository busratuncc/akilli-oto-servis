from datetime import datetime
from decimal import Decimal


def normalize_name(value: str) -> str:
    return " ".join(value.strip().split()).casefold()


def appointment_hours(start: datetime, end: datetime) -> Decimal:
    seconds = max(0.0, (end - start).total_seconds())
    return (Decimal(str(seconds)) / Decimal("3600")).quantize(Decimal("0.01"))


def utilization_percent(scheduled_hours: Decimal, capacity_hours: Decimal) -> float | None:
    if capacity_hours <= 0:
        return None
    return round(float((scheduled_hours / capacity_hours) * 100), 1)


def workload_state(utilization: float | None, active_work_orders: int) -> str:
    if utilization is not None and utilization >= 90:
        return "overloaded"
    if (utilization is not None and utilization >= 60) or active_work_orders >= 3:
        return "busy"
    return "available"
