from datetime import date, datetime, timedelta, timezone
from uuid import uuid4

import pytest

from app import scheduling
from test_team_and_photos import checked, create_invite
from test_work_order_review import clients, create_vehicle  # noqa: F401


def test_appointment_intake_reuses_link_and_serves_owned_vehicle_history(clients):
    owner, outsider = clients
    vehicle = create_vehicle(owner, "INTAKE-CALENDAR")
    wrong_vehicle = create_vehicle(owner, "INTAKE-OTHER")
    start = datetime.now(timezone.utc) + timedelta(hours=1)
    appointment_data = {
        "vehicle_id": vehicle, "scheduled_start": start.isoformat(),
        "scheduled_end": (start + timedelta(hours=1)).isoformat(),
        "service_type": "Periyodik bakım", "customer_complaint": "Yağ değişimi isteniyor",
    }
    reminder = checked(owner.post("/api/maintenance-reminders", json={
        "vehicle_id": vehicle, "title": "Önceki bakım", "due_mileage": 75_000,
    }), 201)
    checked(owner.patch(f"/api/maintenance-reminders/{reminder['id']}", json={
        "status": "completed", "completed_mileage": 76_000,
    }))
    technician = checked(owner.post("/api/technicians", json={"full_name": "Test Ustası"}), 201)
    appointment = checked(owner.post("/api/appointments", json={
        **appointment_data, "technician_id": technician["id"], "status": "confirmed",
    }), 201)
    endpoint = f"/api/appointments/{appointment['id']}/intake"
    payload = {
        "vehicle_id": vehicle, "customer_complaint": "Yağ değişimi ve fren kontrolü",
        "client_request_id": str(uuid4()), "status": "inspection", "mileage": 76_300, "planned_delivery_minutes": 90,
        "customer_phone": "0555 010 20 30",
        "customer_email": "Musteri@Example.com",
    }
    context = checked(owner.get("/api/appointments/intake"))
    assert [item["id"] for item in context["appointments"]] == [appointment["id"]]
    assert context["histories"][0]["last_maintenance"]["mileage"] == 76_000
    assert context["histories"][0]["vehicle"]["mileage"] == 76_000
    assert context["histories"][0]["open_orders"] == []
    assert checked(outsider.get("/api/appointments/intake"))["appointments"] == []
    assert outsider.post(endpoint, json=payload).status_code == 404
    assert owner.post(endpoint, json={**payload, "vehicle_id": wrong_vehicle}).status_code == 422
    assert owner.post(endpoint, json={**payload, "customer_phone": "0555 010 a2 30"}).status_code == 422
    assert checked(owner.get("/api/work-orders")) == []

    result = checked(owner.post(endpoint, json=payload))
    assert result["already_linked"] is False and result["order"]["technician_id"] == technician["id"]
    assert result["order"]["initial_delivery_time"] == result["order"]["expected_delivery_time"] is not None
    assert checked(owner.post(endpoint, json=payload)) == result
    assert checked(owner.post(endpoint, json={**payload, "customer_phone": "+90 555 010 20 30"})) == result
    assert checked(owner.post(endpoint, json={**payload, "customer_email": "musteri@example.com"})) == result
    assert owner.post(endpoint, json={**payload, "customer_email": "other@example.com"}).status_code == 409
    assert owner.post(endpoint, json={**payload, "mileage": 76_400}).status_code == 409
    second_device = checked(owner.post(endpoint, json={
        **payload, "client_request_id": str(uuid4()), "customer_complaint": "İkinci cihaz",
    }))
    assert second_device == {"order": result["order"], "already_linked": True}
    assert [row["id"] for row in checked(owner.get("/api/work-orders"))] == [result["order"]["id"]]
    history = checked(owner.get(f"/api/vehicles/{vehicle}/intake-history"))
    assert [row["id"] for row in history["open_orders"]] == [result["order"]["id"]]
    assert outsider.get(f"/api/vehicles/{vehicle}/intake-history").status_code == 404
    [linked] = checked(owner.get(f"/api/appointments/intake?appointment_id={appointment['id']}"))["appointments"]
    assert (linked["status"], linked["work_order_id"]) == ("checked_in", result["order"]["id"])

    cancelled = checked(owner.post("/api/appointments", json={**appointment_data, "status": "cancelled"}), 201)
    assert owner.post(f"/api/appointments/{cancelled['id']}/intake", json={
        **payload, "client_request_id": str(uuid4()),
    }).status_code == 422
    existing = checked(owner.post("/api/appointments", json={
        **appointment_data, "work_order_id": result["order"]["id"],
    }), 201)
    assert checked(owner.post(f"/api/appointments/{existing['id']}/intake", json={
        **payload, "client_request_id": str(uuid4()),
    })) == second_device
    order_path = f"/api/work-orders/{result['order']['id']}"
    assert checked(owner.get(f"{order_path}/customer-email")) == {"customer_email": "musteri@example.com"}
    checked(owner.put(f"{order_path}/customer-progress", json={
        "expected_delivery_on": str(scheduling.workshop_today() + timedelta(days=2)), "expected_delivery_time": "16:00",
        "delivery_delay_reason": "Parça bekleniyor", "customer_update_note": None,
        "version": result["order"]["customer_updated_at"],
    }))
    assert checked(owner.get(f"{order_path}/delivery-share"))["whatsapp_recipient"] == "905550102030"


def test_appointment_intake_uses_current_schedule_and_preserves_staff_roles(clients):
    owner, colleague = clients
    vehicle = create_vehicle(owner, "INTAKE-TEAM")
    technician = checked(owner.post("/api/technicians", json={"full_name": "Atanan Usta"}), 201)
    start = datetime.now(timezone.utc) + timedelta(days=2)
    appointment = checked(owner.post("/api/appointments", json={
        "vehicle_id": vehicle, "scheduled_start": start.isoformat(),
        "scheduled_end": (start + timedelta(hours=1)).isoformat(),
        "service_type": "Kontrol", "customer_complaint": "Ses geliyor",
    }), 201)
    endpoint = f"/api/appointments/{appointment['id']}/intake"
    _, invite = create_invite(owner, "shop2@example.com", "advisor")
    checked(colleague.post("/api/team/accept", json=invite))
    payload = {
        "vehicle_id": vehicle, "customer_complaint": "Ses geliyor", "status": "inspection",
        "client_request_id": str(uuid4()),
    }
    assert colleague.post(endpoint, json={**payload, "diagnosis": "Danışman teknik sonuç giremez"}).status_code == 403
    checked(owner.patch(f"/api/appointments/{appointment['id']}", json={"technician_id": technician["id"]}))
    saved = checked(colleague.post(endpoint, json=payload))
    assert saved["order"]["technician_id"] == technician["id"]
    member = checked(owner.get("/api/team/members"))[0]
    checked(owner.patch(f"/api/team/members/{member['id']}", json={"role": "mechanic"}), 204)
    assert colleague.get("/api/appointments/intake").status_code == 403
    assert colleague.post(endpoint, json=payload).status_code == 403
    assert colleague.post("/api/work-orders", json={
        **payload, "client_request_id": str(uuid4()), "customer_phone": "05550102030",
    }).status_code == 403
    assert checked(colleague.get(f"/api/vehicles/{vehicle}/intake-history"))["last_maintenance"] is None


def test_normalizes_valid_interval_to_utc():
    start = datetime.fromisoformat("2026-11-14T10:00:00+03:00")
    end = datetime.fromisoformat("2026-11-14T11:30:00+03:00")

    normalized_start, normalized_end = scheduling.normalize_interval(start, end)

    assert normalized_start == datetime(2026, 11, 14, 7, 0, tzinfo=timezone.utc)
    assert normalized_end == datetime(2026, 11, 14, 8, 30, tzinfo=timezone.utc)


@pytest.mark.parametrize(
    ("start", "end"),
    [
        (datetime(2026, 11, 14, 10), datetime(2026, 11, 14, 11)),
        (
            datetime.fromisoformat("2026-11-14T12:00:00+03:00"),
            datetime.fromisoformat("2026-11-14T11:00:00+03:00"),
        ),
        (
            datetime.fromisoformat("2026-11-14T10:00:00+03:00"),
            datetime.fromisoformat("2026-11-15T11:00:01+03:00"),
        ),
    ],
)
def test_rejects_invalid_intervals(start, end):
    with pytest.raises(ValueError):
        scheduling.normalize_interval(start, end)


def test_local_day_bounds_use_istanbul_timezone():
    start, end = scheduling.local_day_bounds(date(2026, 11, 14))

    assert start == datetime(2026, 11, 13, 21, 0, tzinfo=timezone.utc)
    assert end == datetime(2026, 11, 14, 21, 0, tzinfo=timezone.utc)


@pytest.mark.parametrize(
    ("due_date", "due_mileage", "mileage", "expected"),
    [
        (date(2026, 11, 13), None, None, "overdue"),
        (None, 50_000, 50_100, "overdue"),
        (date(2026, 11, 20), None, None, "due_soon"),
        (None, 50_000, 49_600, "due_soon"),
        (date(2026, 12, 1), 60_000, 50_000, "upcoming"),
    ],
)
def test_calculates_pending_reminder_state(due_date, due_mileage, mileage, expected):
    assert scheduling.reminder_state(
        status="pending",
        due_date=due_date,
        due_mileage=due_mileage,
        current_mileage=mileage,
        today=date(2026, 11, 14),
    ) == expected


def test_terminal_reminder_status_has_priority():
    assert scheduling.reminder_state(
        status="completed",
        due_date=date(2020, 1, 1),
        due_mileage=1,
        current_mileage=99_999,
        today=date(2026, 11, 14),
    ) == "completed"


def test_reminder_reads_explain_overdue_reasons_with_current_vehicle_mileage(clients):
    owner, _ = clients
    vehicle = create_vehicle(owner, "REMINDER-01")
    today = scheduling.workshop_today()
    yesterday = (today - timedelta(days=1)).isoformat()
    tomorrow = (today + timedelta(days=1)).isoformat()
    checked(owner.patch(f"/api/vehicles/{vehicle}", json={"mileage": 128_000}))

    endpoint = "/api/maintenance-reminders"
    for title, due_date, due_mileage, state, reason in (
        ("Kilometre", tomorrow, 32_654, "overdue", "mileage"),
        ("Tarih", yesterday, 200_000, "overdue", "date"),
        ("Her ikisi", yesterday, 128_000, "overdue", "both"),
        ("Bugün", today.isoformat(), None, "due_soon", None),
    ):
        result = checked(owner.post(endpoint, json={
            "vehicle_id": vehicle, "title": title, "due_date": due_date, "due_mileage": due_mileage,
        }), 201)
        assert (result["due_state"], result["overdue_reason"]) == (state, reason)
        assert result["due_mileage"] == due_mileage
        assert result["current_mileage"] == 128_000

    checked(owner.patch(f"/api/vehicles/{vehicle}", json={"mileage": 210_000}))
    records = {item["title"]: item for item in checked(owner.get(endpoint))}
    assert records["Tarih"]["overdue_reason"] == "both"
    assert records["Tarih"]["current_mileage"] == 210_000
    for title, status in (("Kilometre", "completed"), ("Her ikisi", "dismissed")):
        result = checked(owner.patch(f"{endpoint}/{records[title]['id']}", json={"status": status}))
        assert result["due_state"] == status
        assert result["overdue_reason"] is None

    unknown = create_vehicle(owner, "REMINDER-02")
    result = checked(owner.post(endpoint, json={
        "vehicle_id": unknown, "title": "Kilometre bekleniyor", "due_mileage": 100,
    }), 201)
    assert (result["current_mileage"], result["overdue_reason"], result["due_state"]) == (None, None, "upcoming")


def test_nearby_slots_keep_duration_and_avoid_past_and_overlapping_bookings():
    start = datetime(2026, 11, 14, 12, tzinfo=timezone.utc)
    end = start + timedelta(hours=1)
    occupied = [
        (start - timedelta(minutes=30), start + timedelta(minutes=30)),
        (start, start + timedelta(hours=1)),
        (start + timedelta(hours=2), start + timedelta(hours=3)),
    ]
    slots = scheduling.nearby_appointment_slots(start, end, occupied, now=start - timedelta(minutes=30))

    assert [slot[0] for slot in slots] == [start + timedelta(hours=hours) for hours in (1, 3, 3.25)]
    assert all(slot_end - slot_start == timedelta(hours=1) for slot_start, slot_end in slots)
    assert scheduling.nearby_appointment_slots(
        start, end, [(start - timedelta(days=7), end + timedelta(days=7))], now=start,
    ) == []


def test_reschedule_suggestions_history_and_permissions(clients):
    owner, advisor = clients
    vehicle = create_vehicle(owner, "APPOINTMENT-01")
    primary = checked(owner.post("/api/technicians", json={"full_name": "Birinci Usta"}), 201)
    secondary = checked(owner.post("/api/technicians", json={"full_name": "Ikinci Usta"}), 201)
    day = (datetime.now(timezone.utc) + timedelta(days=2)).date().isoformat()

    def appointment(start, end, **fields):
        return checked(owner.post("/api/appointments", json={
            "vehicle_id": vehicle,
            "scheduled_start": f"{day}T{start}:00Z",
            "scheduled_end": f"{day}T{end}:00Z",
            "service_type": "Periyodik bakim",
            "customer_complaint": "Bakim randevusu",
            **fields,
        }), 201)

    original = appointment("14:00", "15:00", technician_id=primary["id"])
    appointment("13:30", "15:30", assigned_technician=secondary["full_name"])
    appointment("15:30", "16:30", technician_id=secondary["id"], status="cancelled")
    endpoint = f"/api/appointments/{original['id']}"
    history_endpoint = f"{endpoint}/history"
    assert advisor.get(history_endpoint).status_code == 404
    _, invite = create_invite(owner, "shop2@example.com", "advisor")
    checked(advisor.post("/api/team/accept", json=invite))
    assert checked(advisor.get(history_endpoint)) == []

    conflict = checked(advisor.patch(endpoint, json={"technician_id": secondary["id"]}), 409)["detail"]
    assert conflict["code"] == "technician_conflict"
    assert conflict["suggestions"][0] == {
        "scheduled_start": f"{day}T15:30:00Z", "scheduled_end": f"{day}T16:30:00Z",
    }
    assert checked(owner.get(history_endpoint)) == []
    assert next(row for row in checked(owner.get("/api/appointments")) if row["id"] == original["id"]) == original
    moved = checked(advisor.patch(endpoint, json={
        **conflict["suggestions"][0], "technician_id": secondary["id"],
        "expected_updated_at": original["updated_at"],
    }))
    assert moved["updated_at"] != original["updated_at"]
    stale = checked(owner.patch(endpoint, json={
        "technician_id": primary["id"], "expected_updated_at": original["updated_at"],
    }), 409)
    assert stale["detail"]["code"] == "appointment_changed"
    checked(owner.patch(endpoint, json={"status": "confirmed"}))
    [entry] = checked(advisor.get(history_endpoint))
    assert entry["actor_name"] == "Test Workshop"
    assert entry["previous"] == {field: original[field] for field in entry["previous"]}
    assert entry["current"] == {field: moved[field] for field in entry["current"]}
    assert entry["changed_at"] == moved["updated_at"]

    [member] = checked(owner.get("/api/team/members"))
    checked(owner.patch(f"/api/team/members/{member['id']}", json={"role": "mechanic"}), 204)
    assert advisor.get(history_endpoint).status_code == 403
