from datetime import timedelta

from app import scheduling
from test_financial_pdf import pdf_pages
from test_team_and_photos import checked, create_invite
from test_work_order_review import clients, create_order, create_vehicle  # noqa: F401


def test_reminder_booking_replacement_and_service_history(clients):
    owner, outsider = clients
    vehicle_id = create_vehicle(owner, "MAINTENANCE")
    technician = checked(owner.post("/api/technicians", json={"full_name": "Bakım Ustası"}), 201)
    today = scheduling.workshop_today()
    tomorrow = today + timedelta(days=1)
    reminder = checked(owner.post("/api/maintenance-reminders", json={
        "vehicle_id": vehicle_id, "title": "Yağ değişimi", "due_mileage": 10000,
    }), 201)
    reminder_url = f"/api/maintenance-reminders/{reminder['id']}"
    data = {
        "vehicle_id": vehicle_id, "maintenance_reminder_id": reminder["id"],
        "scheduled_start": f"{tomorrow}T09:00:00+03:00", "scheduled_end": f"{tomorrow}T10:00:00+03:00",
        "service_type": "Yağ değişimi", "customer_complaint": "Periyodik bakım",
        "technician_id": technician["id"],
    }
    outsider_vehicle = create_vehicle(outsider, "OWN-MAINTENANCE")
    assert outsider.post("/api/appointments", json={**data, "vehicle_id": outsider_vehicle}).status_code == 404
    blocker = {**data, "maintenance_reminder_id": None, "service_type": "Başka servis"}
    checked(owner.post("/api/appointments", json=blocker), 201)
    assert isinstance(checked(owner.post("/api/appointments", json=blocker), 409)["detail"], str)
    conflict = checked(owner.post("/api/appointments", json=data), 409)["detail"]
    assert conflict["code"] == "technician_conflict"
    assert conflict["suggestions"][0] == {
        "scheduled_start": f"{tomorrow}T07:00:00Z", "scheduled_end": f"{tomorrow}T08:00:00Z",
    }
    assert checked(owner.get("/api/maintenance-reminders"))[0]["appointment"] is None
    data = {**data, **conflict["suggestions"][0]}
    first = checked(owner.post("/api/appointments", json=data), 201)
    assert first["scheduled_start"] == data["scheduled_start"]
    assert owner.post("/api/appointments", json=data).status_code == 409
    assert checked(owner.get("/api/maintenance-reminders"))[0]["appointment"]["id"] == first["id"]
    checked(owner.patch(f"/api/appointments/{first['id']}", json={"status": "cancelled"}))
    assert checked(owner.get("/api/maintenance-reminders"))[0]["appointment"] is None
    replacement = checked(owner.post("/api/appointments", json=data), 201)
    assert replacement["id"] != first["id"]
    assert replacement["maintenance_reminder_id"] == reminder["id"]
    assert next(row for row in checked(owner.get("/api/appointments")) if row["id"] == first["id"])["status"] == "cancelled"
    assert owner.patch(f"/api/appointments/{first['id']}", json={"status": "scheduled"}).status_code == 409
    assert owner.patch(f"/api/appointments/{replacement['id']}", json={"status": "completed"}).status_code == 409
    completion = {"status": "completed", "completed_mileage": 12000, "next_service": {"due_date": str(tomorrow), "due_mileage": 22000}}
    assert owner.patch(reminder_url, json={**completion, "next_service": {"due_date": str(today)}}).status_code == 422
    assert checked(owner.get("/api/maintenance-reminders"))[0]["appointment"]["status"] == "scheduled"
    saved = checked(owner.patch(reminder_url, json=completion))
    assert saved["completed_mileage"] == 12000
    assert saved["appointment"]["status"] == "completed"
    assert owner.patch(reminder_url, json=completion).status_code == 409
    next_items = [item for item in checked(owner.get("/api/maintenance-reminders")) if item["status"] == "pending"]
    assert [item["due_mileage"] for item in next_items] == [22000]
    checked(owner.patch(f"/api/vehicles/{vehicle_id}", json={"mileage": 13000}))
    checked(owner.patch(f"/api/vehicles/{vehicle_id}/archive", json={"archived": True}))
    history_url = f"/api/vehicles/{vehicle_id}/history"
    dates = {"start_date": str(today), "end_date": str(today)}
    history = checked(owner.get(history_url, params=dates))
    event = next(event for event in history["events"] if event["id"] == reminder["id"])
    assert event["mileage"] == 12000
    assert history["vehicle"]["archived_at"] and history["vehicle"]["mileage"] == 13000
    pdf = "\n".join(pdf_pages(owner.get(f"{history_url}/pdf", params=dates), "vehicle-history-MAINTENANCE"))
    assert "12.000 km" in pdf


def test_part_receipt_is_idempotent_and_visible_in_stock_and_queue(clients):
    owner, advisor = clients
    vehicle = create_vehicle(owner, "PARTS-ORDER")
    job = create_order(owner, vehicle, "P0299", status="waiting_parts")
    part = checked(owner.post("/api/inventory/parts", json={"sku": "TEST-FLT", "name": "Yağ filtresi"}), 201)
    path = f"/api/work-orders/{job['id']}/part-orders"
    data = {"part_id": part["id"], "supplier": "Tedarikçi", "expected_on": str(scheduling.workshop_today()), "quantity": "2"}
    assert advisor.get(path).status_code == 404
    _, invite = create_invite(owner, "shop2@example.com", "advisor")
    checked(advisor.post("/api/team/accept", json=invite))
    purchase = checked(advisor.post(path, json=data), 201)
    queue = checked(owner.get("/api/workshop-queue"))["orders"][0]
    assert (queue["action"], queue["ordered_parts_count"], queue["parts_expected_on"]) == ("waiting_parts", 1, data["expected_on"])
    assert owner.patch(f"/api/work-orders/{job['id']}", json={"status": "completed"}).status_code == 409
    assert owner.patch(f"/api/inventory/parts/{part['id']}", json={"unit": "liter"}).status_code == 409
    assert float(checked(owner.get("/api/inventory/parts"))[0]["stock_quantity"]) == 0
    for _ in range(2):
        checked(advisor.patch(f"{path}/{purchase['id']}", json={"status": "received"}))
    assert owner.patch(f"{path}/{purchase['id']}", json={"status": "cancelled"}).status_code == 409
    assert float(checked(owner.get("/api/inventory/parts"))[0]["stock_quantity"]) == 2
    movements = checked(owner.get("/api/inventory/movements", params={"work_order_id": job["id"]}))
    assert [(item["movement_type"], item["reference_id"]) for item in movements] == [("stock_in", purchase["id"])]
    queue = checked(owner.get("/api/workshop-queue"))["orders"][0]
    assert (queue["action"], queue["ordered_parts_count"], queue["parts_expected_on"]) == ("parts_received", 0, None)
