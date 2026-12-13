from datetime import datetime, timezone
from decimal import Decimal

from app import technician


def test_normalizes_technician_names_for_account_uniqueness():
    assert technician.normalize_name("  Büşra   Tunç ") == "büşra tunç"


def test_calculates_appointment_hours_and_utilization():
    start = datetime(2026, 11, 14, 7, 0, tzinfo=timezone.utc)
    end = datetime(2026, 11, 14, 8, 30, tzinfo=timezone.utc)
    assert technician.appointment_hours(start, end) == Decimal("1.50")
    assert technician.utilization_percent(Decimal("30"), Decimal("40")) == 75.0
    assert technician.utilization_percent(Decimal("0"), Decimal("0")) is None


def test_classifies_workload_from_capacity_and_open_work():
    assert technician.workload_state(95, 1) == "overloaded"
    assert technician.workload_state(65, 0) == "busy"
    assert technician.workload_state(10, 3) == "busy"
    assert technician.workload_state(20, 1) == "available"
