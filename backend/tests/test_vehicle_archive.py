from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app import main
from test_team_and_photos import checked, create_invite
from test_work_order_review import clients, create_order, create_vehicle  # noqa: F401


def test_owner_can_delete_unused_vehicle_and_reuse_its_code(clients):
    owner, outsider = clients
    vehicle_id = create_vehicle(owner, "DELETE-01")
    path = f"/api/vehicles/{vehicle_id}"
    record = checked(owner.get(path))
    assert record["archived_at"] is None and record["has_history"] is False
    assert TestClient(main.app).delete(path).status_code == 401
    assert outsider.delete(path).status_code == 404
    assert owner.delete(path).status_code == 204
    assert owner.get(path).status_code == 404
    assert create_vehicle(owner, "DELETE-01") != vehicle_id


def test_archive_preserves_records_and_disables_new_intake_until_restored(clients):
    owner, outsider = clients
    vehicle_id = create_vehicle(owner, "ARCHIVE-01")
    path = f"/api/vehicles/{vehicle_id}"
    order = create_order(owner, vehicle_id, "P0300")
    future = datetime.now(timezone.utc) + timedelta(days=2)
    appointment = {
        "vehicle_id": vehicle_id,
        "scheduled_start": future.isoformat(),
        "scheduled_end": (future + timedelta(hours=1)).isoformat(),
        "service_type": "Bakım",
        "customer_complaint": "Arşivlenen araç randevusu",
    }
    reminder = {"vehicle_id": vehicle_id, "title": "Yağ değişimi", "due_mileage": 20_000}
    appointment_record = checked(owner.post("/api/appointments", json=appointment), 201)
    reminder_record = checked(owner.post("/api/maintenance-reminders", json=reminder), 201)
    assert outsider.patch(f"{path}/archive", json={"archived": True}).status_code == 404
    assert owner.delete(path).status_code == 409

    archived = checked(owner.patch(f"{path}/archive", json={"archived": True}))
    assert archived["has_history"] is True and archived["archived_at"]
    assert checked(owner.patch(f"{path}/archive", json={"archived": True}))["archived_at"] == archived["archived_at"]
    assert checked(owner.get("/api/vehicles"))[0]["id"] == vehicle_id
    assert checked(owner.get(f"/api/work-orders/{order['id']}"))["vehicle_id"] == vehicle_id
    assert checked(owner.get("/api/appointments"))[0]["id"] == appointment_record["id"]
    assert checked(owner.get("/api/maintenance-reminders"))[0]["id"] == reminder_record["id"]
    assert owner.delete(path).status_code == 409
    assert owner.post("/api/work-orders", json={"vehicle_id": vehicle_id, "customer_complaint": "Yeni iş emri"}).status_code == 409
    assert owner.post("/api/appointments", json=appointment).status_code == 409
    assert owner.post("/api/maintenance-reminders", json=reminder).status_code == 409
    checked(owner.patch(f"/api/appointments/{appointment_record['id']}", json={
        "status": "completed", "scheduled_start": appointment["scheduled_start"],
        "scheduled_end": appointment["scheduled_end"],
    }))
    checked(owner.patch(f"/api/maintenance-reminders/{reminder_record['id']}", json={"status": "completed"}))

    restored = checked(owner.patch(f"{path}/archive", json={"archived": False}))
    assert restored["archived_at"] is None and restored["has_history"] is True
    assert create_order(owner, vehicle_id, "P0401")["vehicle_id"] == vehicle_id
    events = [entry["event_type"] for entry in checked(owner.get("/api/auth/activity"))]
    assert events.count("vehicle.archived") == 1
    assert events.count("vehicle.restored") == 1


def test_appointments_and_reminders_on_their_own_prevent_delete(clients):
    owner, _ = clients
    appointment_vehicle = create_vehicle(owner, "APPT-ONLY")
    reminder_vehicle = create_vehicle(owner, "REMINDER-ONLY")
    future = datetime.now(timezone.utc) + timedelta(days=1)
    checked(owner.post("/api/appointments", json={
        "vehicle_id": appointment_vehicle,
        "scheduled_start": future.isoformat(),
        "scheduled_end": (future + timedelta(hours=1)).isoformat(),
        "service_type": "Bakım", "customer_complaint": "Planlanmış bakım",
    }), 201)
    checked(owner.post("/api/maintenance-reminders", json={
        "vehicle_id": reminder_vehicle, "title": "Yağ değişimi", "due_mileage": 20_000,
    }), 201)
    assert {vehicle["id"]: vehicle["has_history"] for vehicle in checked(owner.get("/api/vehicles"))} == {
        appointment_vehicle: True, reminder_vehicle: True,
    }
    for vehicle_id in (appointment_vehicle, reminder_vehicle):
        assert owner.delete(f"/api/vehicles/{vehicle_id}").status_code == 409


def test_archive_and_delete_enforce_workshop_roles(clients):
    owner, employee = clients
    vehicle_id = create_vehicle(owner, "ARCHIVE-TEAM")
    path = f"/api/vehicles/{vehicle_id}"
    _, invitation = create_invite(owner, "shop2@example.com", "mechanic")
    checked(employee.post("/api/team/accept", json=invitation))
    assert employee.patch(f"{path}/archive", json={"archived": True}).status_code == 403
    assert employee.delete(path).status_code == 403
    member = checked(owner.get("/api/team/members"))[0]
    assert owner.patch(f"/api/team/members/{member['id']}", json={"role": "advisor"}).status_code == 204
    assert checked(employee.patch(f"{path}/archive", json={"archived": True}))["archived_at"]
    assert employee.delete(path).status_code == 403
