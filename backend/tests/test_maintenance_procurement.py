import re
from csv import DictReader, reader as csv_reader
from datetime import date, datetime, timedelta
from io import StringIO
from urllib.parse import parse_qs, urlsplit
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from sqlalchemy.exc import SQLAlchemyError

from app import main, models, scheduling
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
    assert checked(owner.get(f"/api/work-orders/{job['id']}"))["status"] == "repairing"


def test_last_received_part_notifies_only_the_assigned_account(clients):
    owner, mechanic = clients
    technician = checked(owner.post("/api/technicians", json={"full_name": "Bildirim Ustası"}), 201)
    technician_url = f"/api/technicians/{technician['id']}"
    mechanic_id = checked(mechanic.get("/api/auth/me"))["user"]["id"]
    binding = {"notification_user_id": mechanic_id}
    assert owner.patch(technician_url, json=binding).status_code == 422
    _, invite = create_invite(owner, "shop2@example.com", "mechanic")
    checked(mechanic.post("/api/team/accept", json=invite))
    assert mechanic.patch(technician_url, json=binding).status_code == 403
    assert checked(owner.patch(technician_url, json=binding))["notification_user_id"] == mechanic_id
    other_tech = checked(owner.post("/api/technicians", json={"full_name": "Diğer Usta"}), 201)
    assert owner.patch(f"/api/technicians/{other_tech['id']}", json=binding).status_code == 409

    job = create_order(owner, create_vehicle(owner, "PART-READY"), "P0299", status="waiting_parts", technician_id=technician["id"])
    job_url = f"/api/work-orders/{job['id']}"
    purchases_url = f"{job_url}/part-orders"
    history_url = f"{job_url}/part-notifications"
    inbox = "/api/part-ready-notifications"
    part = checked(owner.post("/api/inventory/parts", json={"sku": "READY-NOTICE", "name": "Yağ filtresi"}), 201)
    data = {"part_id": part["id"], "supplier": "Tedarikçi", "expected_on": str(scheduling.workshop_today()), "quantity": "1"}
    first = checked(owner.post(purchases_url, json=data), 201)
    last = checked(owner.post(purchases_url, json=data), 201)
    final_url = f"{purchases_url}/{last['id']}"
    receipt = {"status": "received"}

    def queue():
        return checked(owner.get("/api/workshop-queue"))["orders"][0]

    assert {entry["id"] for entry in queue()["pending_parts"]} == {first["id"], last["id"]}
    assert mechanic.patch(final_url, json=receipt).status_code == 403
    checked(owner.patch(f"{purchases_url}/{first['id']}", json=receipt))
    assert checked(mechanic.get(inbox)) == []
    assert checked(owner.get(history_url)) == [] and queue()["part_notification"] is None
    assert queue()["status"] == "waiting_parts" and queue()["ordered_parts_count"] == 1
    checked(owner.patch(final_url, json=receipt))
    checked(owner.patch(final_url, json=receipt))
    assert queue()["action"] == "parts_received" and queue()["pending_parts"] == []
    assert checked(owner.get(job_url))["status"] == "repairing"
    [notice] = checked(mechanic.get(inbox))
    assert notice["receipt_id"] == last["id"] and notice["work_order_id"] == job["id"]
    assert notice["vehicle_code"] == "PART-READY"
    assert queue()["part_notification"]["state"] == "unread"
    assert checked(owner.get(history_url))[0]["read_at"] is None
    with TestClient(main.app) as public:
        assert public.get(history_url).status_code == 401
    assert checked(owner.get(inbox)) == []
    read_url = f"{inbox}/{notice['receipt_id']}/read"
    assert owner.patch(read_url).status_code == 404
    checked(owner.patch(f"/api/team/members/{mechanic_id}", json={"role": "advisor"}), 204)
    assert checked(mechanic.get(inbox)) == [] and mechanic.patch(read_url).status_code == 404
    assert queue()["part_notification"]["state"] == "unassigned"
    checked(owner.patch(f"/api/team/members/{mechanic_id}", json={"role": "mechanic"}), 204)
    checked(mechanic.patch(read_url), 204)
    [read] = checked(owner.get(history_url))
    assert read["state"] == "read" and read["read_at"] is not None
    assert read["read_by_name"] == checked(mechanic.get("/api/auth/me"))["user"]["full_name"]
    checked(mechanic.patch(read_url), 204)
    assert checked(mechanic.get(history_url)) == [read]
    assert queue()["part_notification"] == read
    assert checked(mechanic.get(inbox)) == []
    assert float(checked(owner.get("/api/inventory/parts"))[0]["stock_quantity"]) == 2

    additional = checked(owner.post(purchases_url, json=data), 201)
    assert checked(mechanic.get(inbox)) == [] and queue()["action"] == "waiting_parts"
    assert queue()["part_notification"] is None and checked(owner.get(history_url)) == [read]
    checked(owner.patch(f"{purchases_url}/{additional['id']}", json=receipt))
    assert checked(mechanic.get(inbox))[0]["receipt_id"] == additional["id"]
    assert queue()["part_notification"]["state"] == "unread"
    assert checked(owner.get(history_url))[1] == read
    assert mechanic.patch(read_url).status_code == 404
    checked(owner.patch(job_url, json={"technician_id": other_tech["id"]}))
    assert checked(mechanic.get(inbox)) == []
    assert queue()["part_notification"]["state"] == "unassigned" and checked(owner.get(history_url))[1] == read
    checked(owner.patch(f"{purchases_url}/{additional['id']}", json=receipt))
    assert float(checked(owner.get("/api/inventory/parts"))[0]["stock_quantity"]) == 3


def test_part_reschedule_updates_only_its_job_and_requires_new_customer_delivery_plan(clients):
    owner, colleague = clients
    today = scheduling.workshop_today()
    first_day, second_day, third_day = (str(today + timedelta(days=days)) for days in (1, 2, 3))
    jobs = [
        create_order(owner, create_vehicle(owner, code), "P0299", status="waiting_parts", customer_phone="+905550102030")
        for code in ("DELAY-PART-01", "DELAY-PART-02")
    ]
    order_id = jobs[0]["id"]
    order_url = f"/api/work-orders/{order_id}"
    part = checked(owner.post("/api/inventory/parts", json={"sku": "PART-DATE", "name": "Yağ filtresi"}), 201)
    payload = {"part_id": part["id"], "supplier": "İç tedarikçi adı", "expected_on": first_day, "quantity": "1"}
    first_purchase = checked(owner.post(f"{order_url}/part-orders", json=payload), 201)
    checked(owner.post(f"/api/work-orders/{jobs[1]['id']}/part-orders", json=payload), 201)
    url = f"{order_url}/part-orders/{first_purchase['id']}/schedule"
    plan_url = f"{order_url}/customer-progress"
    share_url = f"{order_url}/delivery-share"
    notification_url = f"{order_url}/customer-notifications"
    plan = {
        "expected_delivery_on": first_day, "expected_delivery_time": "16:00",
        "delivery_delay_reason": "Atölyenin iç teslim notu", "customer_update_note": "Aracınız serviste.",
        "customer_show_delivery_time": True, "version": None,
    }
    initial = checked(owner.put(plan_url, json=plan))
    checked(owner.post(notification_url, json={
        "request_id": str(uuid4()), "delivery_plan_revision": initial["delivery_plan_revision"],
    }), 201)

    def queue():
        return {item["work_order_id"]: item for item in checked(owner.get("/api/workshop-queue"))["orders"]}

    assert not queue()[order_id]["affected_parts"]
    assert colleague.patch(url, json={"expected_on": second_day, "version": 0}).status_code == 404
    _, invite = create_invite(owner, "shop2@example.com", "mechanic")
    member = checked(colleague.post("/api/team/accept", json=invite))["user"]
    assert colleague.patch(url, json={"expected_on": second_day, "version": 0}).status_code == 403
    checked(owner.patch(f"/api/team/members/{member['id']}", json={"role": "advisor"}), 204)
    assert colleague.patch(url, json={"expected_on": str(today - timedelta(days=1)), "version": 0}).status_code == 422
    update = {"expected_on": third_day, "version": 0}
    updated = checked(colleague.patch(url, json=update))
    assert (updated["previous_expected_on"], updated["expected_on"], updated["schedule_version"]) == (first_day, third_day, 1)
    assert checked(colleague.patch(url, json=update)) == updated
    assert colleague.patch(url, json={"expected_on": second_day, "version": 0}).status_code == 409
    assert len([event for event in checked(owner.get("/api/auth/activity")) if event["event_type"] == "part_order.rescheduled"]) == 1
    [affected] = queue()[order_id]["affected_parts"]
    assert affected == {"id": first_purchase["id"], "sku": part["sku"], "part_name": part["name"],
                        "previous_expected_on": first_day, "expected_on": third_day}
    assert not queue()[jobs[1]["id"]]["affected_parts"]
    assert queue()[order_id]["parts_delivery_conflict"]
    assert checked(owner.get(f"{order_url}/part-delivery-impact"))["latest_arrival"] == third_day
    assert checked(owner.get(order_url))["expected_delivery_on"] == first_day
    assert owner.get(share_url).status_code == 409
    assert owner.put(plan_url, json={**plan, "expected_delivery_on": second_day, "version": initial["customer_updated_at"]}).status_code == 422
    saved = checked(colleague.put(plan_url, json={
        **plan, "expected_delivery_on": third_day, "customer_update_note": "Yeni teslim planı hazır.",
        "version": initial["customer_updated_at"],
    }))
    assert not queue()[order_id]["parts_delivery_conflict"]
    assert queue()[order_id]["customer_notification_state"] == "renotify"
    share = checked(colleague.get(share_url))
    assert share["expected_delivery_on"] == third_day and share["whatsapp_recipient"] == "905550102030"
    tracking = urlsplit(share["tracking_url"])
    token = parse_qs(tracking.fragment)["token"][0]
    with TestClient(main.app) as customer:
        public = checked(customer.post(f"/api/public{tracking.path}/details", json={"token": token}))
    assert public["service_progress"]["note"] == "Yeni teslim planı hazır."
    assert "İç tedarikçi adı" not in str(public) and part["sku"] not in str(public)
    checked(colleague.post(notification_url, json={
        "request_id": str(uuid4()), "delivery_plan_revision": saved["delivery_plan_revision"],
    }), 201)
    assert queue()[order_id]["customer_notification_state"] == "notified"
    checked(owner.patch(url.removesuffix("/schedule"), json={"status": "received"}))
    assert not queue()[order_id]["affected_parts"]
    assert owner.patch(url, json={"expected_on": second_day, "version": 1}).status_code == 409


def test_part_notification_reminders_preserve_sender_and_do_not_duplicate_inbox(clients):
    owner, colleague = clients
    owner_profile = checked(owner.get("/api/auth/me"))["user"]
    colleague_id = checked(colleague.get("/api/auth/me"))["user"]["id"]
    technician = checked(owner.post("/api/technicians", json={"full_name": "Hatırlatma Ustası"}), 201)
    technician_url = f"/api/technicians/{technician['id']}"
    job = create_order(owner, create_vehicle(owner, "REMIND-PART"), "P0299", status="waiting_parts", technician_id=technician["id"])
    path = f"/api/work-orders/{job['id']}"
    part = checked(owner.post("/api/inventory/parts", json={"sku": "REMIND-PART", "name": "Yağ filtresi"}), 201)
    data = {"part_id": part["id"], "supplier": "Tedarikçi", "expected_on": str(scheduling.workshop_today()), "quantity": "1"}
    purchase = checked(owner.post(f"{path}/part-orders", json=data), 201)
    checked(owner.patch(f"{path}/part-orders/{purchase['id']}", json={"status": "received"}))
    history_url = f"{path}/part-notifications"
    url = f"{history_url}/{purchase['id']}/reminders"
    request = {"request_id": str(uuid4())}
    assert colleague.post(url, json=request).status_code == 404
    assert checked(owner.post(url, json=request), 409)["detail"]["code"] == "part_reminder_no_recipient"

    _, invite = create_invite(owner, "shop2@example.com", "mechanic")
    checked(colleague.post("/api/team/accept", json=invite))
    checked(owner.patch(technician_url, json={"notification_user_id": colleague_id}))
    inbox = "/api/part-ready-notifications"
    assert checked(colleague.get(inbox))[0]["reminded_at"] is None
    assert colleague.post(url, json=request).status_code == 403
    overdue_request = {"request_id": str(uuid4()), "overdue_only": True}
    assert checked(owner.post(url, json=overdue_request), 409)["detail"]["code"] == "part_reminder_not_overdue"
    first = checked(owner.post(url, json=request), 201)
    assert first["actor_name"] == owner_profile["full_name"]
    interval = main.PART_NOTIFICATION_REMINDER_INTERVAL
    assert datetime.fromisoformat(first["can_remind_at"]) - datetime.fromisoformat(first["reminded_at"]) == interval
    assert checked(owner.post(url, json=request), 201) == first
    blocked = owner.post(url, json={"request_id": str(uuid4())})
    assert blocked.status_code == 429 and 0 < int(blocked.headers["Retry-After"]) <= 300
    assert blocked.json()["detail"]["code"] == "part_reminder_cooldown"
    assert blocked.json()["detail"]["last_reminder"] == first
    assert owner.post(url, json=overdue_request).status_code == 429
    assert checked(owner.get("/api/workshop-queue"))["orders"][0]["last_part_reminder"] == first

    def age_reminder(reminder, amount=interval):
        with main.SessionLocal() as db:
            record = db.get(models.AuditEvent, UUID(reminder["id"]))
            record.created_at -= amount
            db.commit()

    age_reminder(first)
    assert owner.post(url, json=overdue_request).status_code == 409
    first = checked(owner.post(url, json=request), 201)
    second = checked(owner.post(url, json={"request_id": str(uuid4())}), 201)
    assert second["id"] != first["id"]
    [notice] = checked(colleague.get(inbox))
    assert notice["reminded_at"] == second["reminded_at"] and notice["receipt_id"] == purchase["id"]
    assert checked(owner.get(inbox)) == []
    [saved] = checked(owner.get(history_url))
    assert saved["state"] == "unread" and [row["id"] for row in saved["reminders"]] == [second["id"], first["id"]]

    checked(owner.patch(f"/api/team/members/{colleague_id}", json={"role": "advisor"}), 204)
    checked(owner.patch(technician_url, json={"notification_user_id": owner_profile["id"]}))
    assert checked(owner.get(inbox))[0]["reminded_at"] is None
    assert colleague.post(url, json={"request_id": str(uuid4())}).status_code == 429
    age_reminder(first, timedelta(hours=1))
    age_reminder(second, timedelta(hours=1))
    advisor = checked(colleague.post(url, json=overdue_request), 201)
    assert checked(colleague.post(url, json=overdue_request), 201) == advisor
    assert colleague.post(url, json={**overdue_request, "request_id": str(uuid4())}).status_code == 429
    assert checked(owner.get(inbox))[0]["reminded_at"] == advisor["reminded_at"]
    assert checked(owner.get("/api/workshop-queue"))["orders"][0]["last_part_reminder"] == advisor
    checked(owner.patch(f"{inbox}/{purchase['id']}/read"), 204)
    assert checked(owner.get("/api/workshop-queue"))["orders"][0]["last_part_reminder"] == advisor
    assert checked(owner.get(inbox)) == []
    assert checked(owner.post(url, json={"request_id": str(uuid4())}), 409)["detail"]["code"] == "part_reminder_read"
    assert checked(owner.post(url, json=request), 201)["id"] == first["id"]
    checked(owner.post(f"{path}/part-orders", json=data), 201)
    assert checked(owner.post(url, json={"request_id": str(uuid4())}), 409)["detail"]["code"] == "part_reminder_changed"
    [prior] = checked(colleague.get(history_url))
    assert prior["state"] == "read" and {row["id"] for row in prior["reminders"]} == {advisor["id"], second["id"], first["id"]}


def test_bulk_part_reminder_history_persists_skips_and_retry_attempts(clients, monkeypatch):
    owner, colleague = clients
    sender = checked(owner.get("/api/auth/me"))["user"]
    colleague_id = checked(colleague.get("/api/auth/me"))["user"]["id"]
    history_url = "/api/workshop-queue/part-reminder-batches"
    export_url = f"{history_url}/export.csv"
    pdf_url = f"{history_url}/export.pdf"

    def summary_rows(summary):
        return list(csv_reader(StringIO(summary.split("\r\nUygulanan filtreler,", 1)[0].split("\r\nApplied filters,", 1)[0])))

    empty_summary = {
        "sent": 0, "skipped": 0, "failed": 0, "read": 0, "unread": 0, "read_late": 0,
        "average_read_delay_seconds": None, "shortest_read_delay_seconds": None, "longest_read_delay_seconds": None,
    }
    mixed_summary = {**empty_summary, "sent": 1, "skipped": 2, "failed": 1, "read": 1, "unread": 1}
    assert checked(colleague.get(history_url)) == {
        "batches": [], "next_before": None, "senders": [], "technicians": [], "summary": empty_summary,
        "duration_filter_options": None, "next_before_work_order": None,
    }
    outsider_job = create_order(colleague, create_vehicle(colleague, "PRIVATE-JOB"), "P0299")
    outsider_target = {"work_order_id": outsider_job["id"], "receipt_id": str(uuid4())}
    _, invite = create_invite(owner, "shop2@example.com", "mechanic")
    checked(colleague.post("/api/team/accept", json=invite))
    assert colleague.get(history_url).status_code == 403
    assert colleague.get(export_url).status_code == 403
    assert colleague.get(pdf_url).status_code == 403
    assert TestClient(main.app).get(export_url).status_code == 401
    assert TestClient(main.app).get(pdf_url).status_code == 401
    assert colleague.post(history_url, json={"request_id": str(uuid4()), "targets": [outsider_target]}).status_code == 403
    technician = checked(owner.post("/api/technicians", json={"full_name": "Atölye Ustası"}), 201)
    checked(owner.patch(f"/api/technicians/{technician['id']}", json={"notification_user_id": colleague_id}))
    part = checked(owner.post("/api/inventory/parts", json={"sku": "BULK-PART", "name": "Yağ filtresi"}), 201)

    def prepare_target(code):
        order = create_order(owner, create_vehicle(owner, code), "P0299", status="waiting_parts", technician_id=technician["id"])
        path = f"/api/work-orders/{order['id']}/part-orders"
        purchase = checked(owner.post(path, json={
            "part_id": part["id"], "supplier": "Tedarikçi", "expected_on": str(scheduling.workshop_today()), "quantity": "1",
        }), 201)
        checked(owner.patch(f"{path}/{purchase['id']}", json={"status": "received"}))
        reminder = checked(owner.post(f"/api/work-orders/{order['id']}/part-notifications/{purchase['id']}/reminders",
                                      json={"request_id": str(uuid4())}), 201)
        with main.SessionLocal() as db:
            db.get(models.AuditEvent, UUID(reminder["id"])).created_at -= timedelta(hours=2)
            db.commit()
        return {"work_order_id": order["id"], "receipt_id": purchase["id"]}

    sent, read, failed = [prepare_target(code) for code in ("BULK-SENT", "BULK-READ", "BULK-FAILED")]
    checked(colleague.patch(f"/api/part-ready-notifications/{read['receipt_id']}/read"), 204)
    targets = [sent, outsider_target, read, failed]
    payload = {"request_id": str(uuid4()), "targets": targets}
    real_record = main.record_part_ready_reminder

    def fail_after_write(db, job, receipt_id, *args):
        result = real_record(db, job, receipt_id, *args)
        if str(job.id) == failed["work_order_id"]:
            raise SQLAlchemyError("Test rollback after recording reminder")
        return result

    with monkeypatch.context() as temporary:
        temporary.setattr(main, "record_part_ready_reminder", fail_after_write)
        batch = checked(owner.post(history_url, json=payload), 201)
    assert batch["actor_name"] == sender["full_name"] and batch["created_at"].endswith("Z")
    assert batch["can_retry"] and batch["retry_of"] is None
    assigned = {"technician_id": technician["id"], "technician_name": "Atölye Ustası"}
    [already_read] = checked(owner.get(f"/api/work-orders/{read['work_order_id']}/part-notifications"))
    no_read = {"read_at": None, "read_by_name": None, "read_delay_seconds": None}
    read_info = {**no_read, "read_at": already_read["read_at"], "read_by_name": already_read["read_by_name"]}
    assert batch["results"] == [
        {**sent, **assigned, **no_read, "vehicle_code": "BULK-SENT", "vehicle_description": "Test Car",
         "status": "sent", "reason": None, "read_state": "unread"},
        {**outsider_target, **no_read, "technician_id": None, "technician_name": None, "vehicle_code": None,
         "vehicle_description": None, "status": "skipped", "reason": "notFound", "read_state": "not_sent"},
        {**read, **assigned, **read_info, "vehicle_code": "BULK-READ", "vehicle_description": "Test Car",
         "status": "skipped", "reason": "part_reminder_read", "read_state": "read"},
        {**failed, **assigned, **no_read, "vehicle_code": "BULK-FAILED", "vehicle_description": "Test Car",
         "status": "failed", "reason": "unconfirmed", "read_state": "not_sent"},
    ]
    assert checked(owner.post(history_url, json=payload), 201) == batch
    assert checked(owner.get(history_url)) == {
        "batches": [batch], "next_before": None, "senders": [{"id": sender["id"], "name": sender["full_name"]}],
        "technicians": [{"id": technician["id"], "name": "Atölye Ustası"}],
        "summary": mixed_summary,
        "duration_filter_options": None, "next_before_work_order": None,
    }

    def reminder_history(target):
        [notice] = checked(owner.get(f"/api/work-orders/{target['work_order_id']}/part-notifications"))
        return notice["reminders"]

    assert len(reminder_history(failed)) == 1
    assert len(reminder_history(sent)) == 2
    assert len(reminder_history(read)) == 1
    checked(owner.patch(f"/api/team/members/{colleague_id}", json={"role": "advisor"}), 204)
    replacement = checked(owner.post("/api/technicians", json={"full_name": "İkinci Usta"}), 201)
    checked(owner.patch(f"/api/technicians/{replacement['id']}", json={"notification_user_id": sender["id"]}))
    checked(owner.patch(f"/api/work-orders/{failed['work_order_id']}", json={"technician_id": replacement["id"]}))
    assert checked(colleague.get(history_url))["batches"] == [batch]
    retry_payload = {"request_id": str(uuid4()), "retry_of": batch["id"]}
    retried = checked(colleague.post(history_url, json=retry_payload), 201)
    assert retried["actor_name"] == checked(colleague.get("/api/auth/me"))["user"]["full_name"]
    assert retried["retry_of"] == batch["id"] and not retried["can_retry"]
    assert retried["results"] == [{**batch["results"][-1], "status": "sent", "reason": None,
                                  "technician_id": replacement["id"], "technician_name": "İkinci Usta", "read_state": "unread"}]
    assert checked(colleague.post(history_url, json=retry_payload), 201) == retried
    assert owner.post(history_url, json={**retry_payload, "request_id": str(uuid4())}).status_code == 409
    assert checked(owner.get(history_url))["batches"] == [retried, {**batch, "can_retry": False}]
    assert reminder_history(failed)[0]["actor_name"] == retried["actor_name"]
    assert len(reminder_history(failed)) == 2
    assert len(reminder_history(sent)) == 2
    for _ in range(10):
        checked(owner.post(history_url, json={"request_id": str(uuid4()), "targets": [read]}), 201)
    page = checked(colleague.get(history_url))
    assert len(page["batches"]) == 10 and page["next_before"] == page["batches"][-1]["id"]
    assert checked(colleague.get(history_url, params={"before": page["next_before"]})) == {
        "batches": [retried, {**batch, "can_retry": False}], "next_before": None,
        "senders": [], "technicians": [], "summary": None,
        "duration_filter_options": None, "next_before_work_order": None,
    }

    def filtered(**params):
        return checked(owner.get(history_url, params=params))

    assert {item["id"]: item["name"] for item in filtered()["senders"]} == {
        sender["id"]: sender["full_name"], colleague_id: retried["actor_name"],
    }
    assert filtered(sender_id=colleague_id)["batches"] == [retried]
    assert filtered(sender_id=sender["id"], outcome="sent")["batches"] == [{**batch, "can_retry": False}]
    assert filtered(sender_id=sender["id"], outcome="failed")["batches"] == [{**batch, "can_retry": False}]
    assert filtered(sender_id=colleague_id, outcome="skipped")["batches"] == []
    skipped_page = filtered(sender_id=sender["id"], outcome="skipped")
    assert len(skipped_page["batches"]) == 10
    assert skipped_page["summary"] == {**mixed_summary, "skipped": 12, "read": 11}
    assert filtered(sender_id=sender["id"], outcome="skipped", before=skipped_page["next_before"])["batches"] == [
        {**batch, "can_retry": False},
    ]
    response = colleague.get(export_url, params={"sender_id": sender["id"], "outcome": "skipped"})
    assert response.status_code == 200 and response.headers["content-type"].startswith("text/csv")
    assert response.headers["content-disposition"] == 'attachment; filename="toplu-hatirlatma-gecmisi.csv"'
    assert response.headers["cache-control"] == "private, no-store"
    assert response.content.startswith(b"\xef\xbb\xbf")
    details, summary = response.content.decode("utf-8-sig").split("\r\n\r\n", 1)
    reader = DictReader(StringIO(details))
    assert reader.fieldnames == [
        "Gönderen", "Gönderim tarihi", "İş emri", "Sonuç", "Atlanma nedeni", "Usta",
        "Okunma durumu", "Okunma tarihi", "Okunma süresi",
    ]
    exported = list(reader)
    assert len(exported) == 14  # Ten newer rows and all four jobs in the older matching batch.
    assert [row["Sonuç"] for row in exported[-4:]] == ["Gönderildi", "Atlandı", "Atlandı", "Gönderim doğrulanamadı"]
    assert [row["Atlanma nedeni"] for row in exported[-4:]] == [
        "", "İş emrine artık erişilemiyor.", "Usta parça bildirimini okudu.", "",
    ]
    assert [row["Usta"] for row in exported[-4:]] == ["Atölye Ustası", "Belirtilmemiş", "Atölye Ustası", "Atölye Ustası"]
    assert {row["Gönderen"] for row in exported} == {sender["full_name"]}
    assert [row["Okunma durumu"] for row in exported[-4:]] == ["Okunmadı", "Hatırlatma gönderilmedi", "Okundu", "Hatırlatma gönderilmedi"]
    assert exported[-2]["Okunma tarihi"].endswith("+03:00")
    assert all(row["Okunma süresi"] == "" for row in exported)
    empty_summary_cells = [""] * 7
    assert summary_rows(summary) == [
        ["Gönderim özeti", "Adet", *empty_summary_cells],
        ["Gönderilen", "1", *empty_summary_cells],
        ["Atlanan", "12", *empty_summary_cells],
        ["Gönderimi doğrulanamayan", "1", *empty_summary_cells],
        ["Okundu", "11", *empty_summary_cells],
        ["Okunmadı", "1", *empty_summary_cells],
        ["1 saatten geç okunanlar", "0", *empty_summary_cells],
        ["Ortalama okunma süresi", "—", *empty_summary_cells],
        ["En kısa okunma süresi", "—", *empty_summary_cells],
        ["En uzun okunma süresi", "—", *empty_summary_cells],
    ]
    assert [row[:2] for row in list(csv_reader(StringIO(summary)))[-4:]] == [
        ["Uygulanan filtreler", ""], ["Gönderen", sender["full_name"]],
        ["Gönderim sonucu", "Atlandı"], ["Sıralama", "En yeni gönderimler"],
    ]

    day = date(2026, 6, 10)
    midnight = scheduling.local_day_start(day)
    next_day = scheduling.local_day_start(day + timedelta(days=1))
    earliest, latest = skipped_page["batches"][:2]
    send_id = UUID(reminder_history(sent)[0]["id"])
    with main.SessionLocal() as db:
        for item, timestamp in [
            (earliest, midnight - timedelta(seconds=1)), (batch, midnight),
            (retried, next_day - timedelta(seconds=1)), (latest, next_day),
        ]:
            db.get(models.AuditEvent, UUID(item["id"])).created_at = timestamp
        saved_batch = db.get(models.AuditEvent, UUID(batch["id"]))
        db.get(models.AuditEvent, send_id).created_at = midnight + timedelta(seconds=4)
        saved_batch.event_data = {
            **saved_batch.event_data, "actor_name": '=Atölye, "Bir"',
            "results": [
                {**item, "vehicle_code": "İŞ-ÖĞE"} if item["work_order_id"] == sent["work_order_id"] else item
                for item in saved_batch.event_data["results"]
            ],
        }
        db.commit()
    assert [item["id"] for item in filtered(start_date=day, end_date=day)["batches"]] == [retried["id"], batch["id"]]
    assert [item["id"] for item in filtered(start_date=day, end_date=day, sender_id=sender["id"], outcome="skipped")["batches"]] == [batch["id"]]
    assert filtered(end_date=day - timedelta(days=1))["batches"][0]["id"] == earliest["id"]
    assert owner.get(history_url, params={"start_date": day, "end_date": day - timedelta(days=1)}).status_code == 422
    assert owner.get(history_url, params={"outcome": "invalid"}).status_code == 422
    export_filters = {"start_date": day, "end_date": day, "sender_id": sender["id"], "outcome": "skipped"}
    assert filtered(**export_filters)["summary"] == mixed_summary
    assert filtered(start_date=day, end_date=day)["summary"] == {**mixed_summary, "sent": 2, "unread": 2}
    response = owner.get(export_url, params={**export_filters, "language": "en"})
    details, summary = response.content.decode("utf-8-sig").split("\r\n\r\n", 1)
    exported = list(DictReader(StringIO(details)))
    assert len(exported) == 4
    assert exported[0] == {
        "Sender": '\'=Atölye, "Bir"', "Sent at": "2026-06-10T00:00:04+03:00",
        "Work order": f"SE-{sent['work_order_id'][:6].upper()}", "Result": "Sent", "Skip reason": "", "Mechanic": "Atölye Ustası",
        "Read status": "Unread", "Read at": "", "Time to read": "",
    }
    assert exported[2]["Skip reason"] == "The mechanic read the parts notification."
    assert summary_rows(summary) == [
        ["Delivery summary", "Count", *empty_summary_cells],
        ["Sent", "1", *empty_summary_cells],
        ["Skipped", "2", *empty_summary_cells],
        ["Delivery unconfirmed", "1", *empty_summary_cells],
        ["Read", "1", *empty_summary_cells],
        ["Unread", "1", *empty_summary_cells],
        ["Read after more than 1 hour", "0", *empty_summary_cells],
        ["Average time to read", "—", *empty_summary_cells],
        ["Shortest time to read", "—", *empty_summary_cells],
        ["Longest time to read", "—", *empty_summary_cells],
    ]
    assert [row[:2] for row in list(csv_reader(StringIO(summary)))[-5:]] == [
        ["Applied filters", ""], ["Date range", "From 10/06/2026 · Through 10/06/2026"],
        ["Sender", sender["full_name"]], ["Delivery result", "Skipped"], ["Sort by", "Newest sends"],
    ]
    assert owner.get(export_url, params={**export_filters, "end_date": day - timedelta(days=1)}).status_code == 422
    report = " ".join(" ".join(pdf_pages(
        colleague.get(pdf_url, params={**export_filters, "language": "en"}), "toplu-hatirlatma-gecmisi",
    )).split())
    for value in (
        "Bulk reminder history", "Sender", "Sent at", "Work order", "Result", "Skip reason",
        '=Atölye, "Bir"', "2026-06-10 00:00:00", "Sent", "Skipped", "Delivery unconfirmed",
        "The mechanic read the parts notification.", "The work order is no longer accessible.",
        "Delivery summary", "Sent 1", "Skipped 2", "Delivery unconfirmed 1", "Mechanic", "Atölye Ustası",
        "Read status", "Read at", "Time to read", "Unread", "Reminder not sent", "Read 1", "Unread 1",
    ):
        assert value in report
    matching_orders = {f"SE-{target['work_order_id'][:6].upper()}" for target in targets}
    assert all(code in report for code in matching_orders)
    assert "Sender " + sender["full_name"] in report
    assert report.count("2026-06-10 00:00:04") == 1
    assert owner.get(pdf_url, params={**export_filters, "end_date": day - timedelta(days=1)}).status_code == 422

    read_code = f"SE-{read['work_order_id'][:6].upper()}"
    sent_code = f"SE-{sent['work_order_id'][:6].upper()}"
    recent_search = filtered(search="bulk-read")
    assert len(recent_search["batches"]) == 10
    assert recent_search["summary"] == {**empty_summary, "skipped": 11, "read": 11}
    older_search = filtered(search="bulk-read", before=recent_search["next_before"])
    assert [item["id"] for item in older_search["batches"]] == [earliest["id"]]
    search_filters = {**export_filters, "search": f"  {read_code.lower()} "}
    found = filtered(**search_filters)
    assert found["summary"] == {**empty_summary, "skipped": 1, "read": 1}
    [matched_batch] = found["batches"]
    assert matched_batch["id"] == batch["id"] and matched_batch["results"] == [batch["results"][2]]
    assert filtered(**{**search_filters, "search": "bulk-read"}) == found
    assert filtered(**{**search_filters, "search": sent_code})["batches"] == []
    assert filtered(search="BULK%READ")["batches"] == []
    assert filtered(search="BULK_READ")["batches"] == []
    turkish_code = filtered(search="iş-öğe")
    assert turkish_code["summary"] == {**empty_summary, "sent": 1, "unread": 1}
    assert turkish_code["batches"][0]["results"][0]["vehicle_code"] == "İŞ-ÖĞE"
    csv_find = owner.get(export_url, params=search_filters)
    detail, totals = csv_find.content.decode("utf-8-sig").split("\r\n\r\n", 1)
    assert [row["İş emri"] for row in DictReader(StringIO(detail))] == [read_code]
    assert [row[1] for row in summary_rows(totals)[1:]] == ["0", "1", "0", "1", "0", "0", "—", "—", "—"]
    pdf_find = " ".join(" ".join(pdf_pages(
        owner.get(pdf_url, params={**search_filters, "search": "BuLk-ReAd"}), "toplu-hatirlatma-gecmisi",
    )).split())
    assert read_code in pdf_find and sent_code not in pdf_find
    assert "Atlanan 1" in pdf_find and "Usta parça bildirimini okudu." in pdf_find
    mechanic_filters = {"start_date": day, "end_date": day, "technician_id": technician["id"]}
    result = filtered(**mechanic_filters)
    [mechanic_batch] = result["batches"]
    assert [row["work_order_id"] for row in mechanic_batch["results"]] == [
        sent["work_order_id"], read["work_order_id"], failed["work_order_id"],
    ]
    assert result["summary"] == {**mixed_summary, "skipped": 1}
    assert {item["id"]: item["name"] for item in result["technicians"]} == {
        technician["id"]: "Atölye Ustası", replacement["id"]: "İkinci Usta",
    }
    assert filtered(**{**mechanic_filters, "technician_id": replacement["id"]})["summary"] == {
        **empty_summary, "sent": 1, "unread": 1,
    }
    read_filters = {**mechanic_filters, "read_state": "read"}
    unread_filters = {**mechanic_filters, "read_state": "unread"}
    read_page = filtered(**read_filters)
    unread_page = filtered(**unread_filters)
    assert read_page["summary"] == {**empty_summary, "skipped": 1, "read": 1}
    assert unread_page["summary"] == {**empty_summary, "sent": 1, "unread": 1}
    assert read_page["batches"][0]["results"] == [batch["results"][2]]
    assert [row["work_order_id"] for row in unread_page["batches"][0]["results"]] == [sent["work_order_id"]]
    assert not filtered(**{**read_filters, "search": sent_code})["batches"]
    assert not filtered(**{**read_filters, "outcome": "sent"})["batches"]
    for args, order_code, status in [(read_filters, read_code, "Okundu"), (unread_filters, sent_code, "Okunmadı")]:
        csv_response = owner.get(export_url, params=args)
        detail, summary = csv_response.content.decode("utf-8-sig").split("\r\n\r\n", 1)
        [exported_row] = list(DictReader(StringIO(detail)))
        assert exported_row["İş emri"] == order_code
        assert exported_row["Okunma durumu"] == status
        totals = {row[0]: row[1] for row in summary_rows(summary)[1:]}
        assert totals["Okundu"] == ("1" if status == "Okundu" else "0")
        assert totals["Okunmadı"] == ("1" if status == "Okunmadı" else "0")
        assert totals["1 saatten geç okunanlar"] == "0"
        assert totals["Ortalama okunma süresi"] == "—"
        assert totals["En kısa okunma süresi"] == "—"
        assert totals["En uzun okunma süresi"] == "—"
        report = " ".join(" ".join(pdf_pages(owner.get(pdf_url, params=args), "toplu-hatirlatma-gecmisi")).split())
        assert order_code in report and f"{status} 1" in report
        assert (sent_code if order_code == read_code else read_code) not in report
    for url in (history_url, export_url, pdf_url):
        assert owner.get(url, params={"read_state": "other_reader"}).status_code == 422
    params = {**mechanic_filters, "search": "bulk-read", "outcome": "skipped"}
    detail, _ = owner.get(export_url, params=params).content.decode("utf-8-sig").split("\r\n\r\n", 1)
    [mechanic_row] = list(DictReader(StringIO(detail)))
    assert mechanic_row["İş emri"] == read_code and mechanic_row["Usta"] == "Atölye Ustası"
    mechanic_pdf = "\n".join(pdf_pages(owner.get(pdf_url, params=params), "toplu-hatirlatma-gecmisi"))
    assert "Atölye Ustası" in mechanic_pdf and read_code in mechanic_pdf
    assert "İkinci Usta" not in mechanic_pdf and sent_code not in mechanic_pdf
    # A later read by a different account may not be attributed to the earlier recipient.
    checked(owner.patch(f"/api/work-orders/{sent['work_order_id']}", json={"technician_id": replacement["id"]}))
    checked(owner.patch(f"/api/part-ready-notifications/{sent['receipt_id']}/read"), 204)
    [other_reader] = filtered(search=sent_code)["batches"][0]["results"]
    assert other_reader["read_state"] == "other_reader" and other_reader["read_at"]
    assert other_reader["read_by_name"] == sender["full_name"]
    assert other_reader["read_delay_seconds"] is None
    assert not filtered(**unread_filters)["batches"]
    assert [row["work_order_id"] for row in filtered(**read_filters)["batches"][0]["results"]] == [read["work_order_id"]]
    late_filters = {"read_state": "read_late"}
    assert filtered(**late_filters)["batches"] == []
    assert filtered(**late_filters)["summary"] == empty_summary
    checked(owner.patch(f"/api/part-ready-notifications/{failed['receipt_id']}/read"), 204)
    retry_send_id = UUID(reminder_history(failed)[0]["id"])
    hour = timedelta(hours=1)
    with main.SessionLocal() as db:
        read_at = db.get(models.PartReadyNotification, UUID(failed["receipt_id"])).read_at
    for boundary, matches in (
        (hour - timedelta(microseconds=1), False),
        (hour, False),
        (hour + timedelta(microseconds=1), True),
    ):
        with main.SessionLocal() as db:
            db.get(models.AuditEvent, retry_send_id).created_at = read_at - boundary
            db.commit()
        page = filtered(**late_filters)
        assert [item["id"] for item in page["batches"]] == ([retried["id"]] if matches else [])
        assert page["summary"]["read"] == int(matches)
        assert page["summary"]["read_late"] == int(matches)
        assert page["summary"]["average_read_delay_seconds"] == (3600 if matches else None)
        assert page["summary"]["shortest_read_delay_seconds"] == (3600 if matches else None)
        assert page["summary"]["longest_read_delay_seconds"] == (3600 if matches else None)
        assert filtered()["summary"]["read_late"] == int(matches)
    delay = timedelta(days=2, hours=3, minutes=4, seconds=17)
    with main.SessionLocal() as db:
        retry_send = db.get(models.AuditEvent, retry_send_id)
        retry_send.created_at = read_at - delay
        db.get(models.AuditEvent, UUID(retried["id"])).created_at = retry_send.created_at - timedelta(minutes=8)
        db.commit()
    [read_after_retry] = filtered(sender_id=colleague_id)["batches"][0]["results"]
    assert read_after_retry["read_state"] == "read" and read_after_retry["read_at"]
    assert read_after_retry["read_delay_seconds"] == int(delay.total_seconds())
    retry_code = f"SE-{failed['work_order_id'][:6].upper()}"
    late_page = filtered(**late_filters)
    assert [item["results"] for item in late_page["batches"]] == [[read_after_retry]]
    late_summary = {
        **empty_summary, "sent": 1, "read": 1, "read_late": 1, "average_read_delay_seconds": int(delay.total_seconds()),
        "shortest_read_delay_seconds": int(delay.total_seconds()), "longest_read_delay_seconds": int(delay.total_seconds()),
    }
    assert late_page["summary"] == late_summary
    assert filtered(read_state="read")["summary"] == {**late_summary, "skipped": 11, "read": 12}
    assert filtered()["summary"]["read_late"] == 1
    assert filtered(technician_id=technician["id"])["summary"]["read_late"] == 0
    assert not filtered(**late_filters, technician_id=technician["id"])["batches"]
    assert filtered(**late_filters, technician_id=replacement["id"])["batches"] == late_page["batches"]
    assert not filtered(**late_filters, outcome="skipped")["batches"]
    for language, column, expected, late_label, duration_labels in (
        ("tr", "Okunma süresi", "2 gün 3 sa 4 dk 17 sn", "1 saatten geç okunanlar",
         ("Ortalama okunma süresi", "En kısa okunma süresi", "En uzun okunma süresi")),
        ("en", "Time to read", "2 d 3 h 4 min 17 s", "Read after more than 1 hour",
         ("Average time to read", "Shortest time to read", "Longest time to read")),
    ):
        filters = {**late_filters, "language": language}
        detail, totals = owner.get(export_url, params=filters).content.decode("utf-8-sig").split("\r\n\r\n", 1)
        [row] = list(DictReader(StringIO(detail)))
        assert list(row.values())[2] == retry_code
        assert row[column] == expected
        totals_rows = summary_rows(totals)[1:]
        assert [row[1] for row in totals_rows[:-3]] == ["1", "0", "0", "1", "0", "1"]
        assert totals_rows[-4][:2] == [late_label, "1"]
        assert [row[:2] for row in totals_rows[-3:]] == [[label, expected] for label in duration_labels]
        report = " ".join(" ".join(pdf_pages(owner.get(pdf_url, params=filters), "toplu-hatirlatma-gecmisi")).split())
        assert column in report and expected in report and retry_code in report
        assert f"{late_label} 1" in report
        assert all(f"{label} {expected}" in report for label in duration_labels)
        assert sent_code not in report and read_code not in report
    detail, totals = owner.get(export_url).content.decode("utf-8-sig").split("\r\n\r\n", 1)
    assert len(list(DictReader(StringIO(detail)))) > 10
    assert summary_rows(totals)[-4][:2] == ["1 saatten geç okunanlar", "1"]
    # Older batches have no recipient on their row. The matching send event supplies it.
    with main.SessionLocal() as db:
        event = db.get(models.AuditEvent, UUID(retried["id"]))
        event.event_data = {**event.event_data, "results": [
            {key: value for key, value in result.items() if key != "recipient_id"}
            for result in event.event_data["results"]
        ]}
        db.commit()
    assert filtered(sender_id=colleague_id)["batches"][0]["results"] == [read_after_retry]
    assert filtered(sender_id=colleague_id, read_state="read")["batches"][0]["results"] == [read_after_retry]
    assert filtered(**late_filters)["batches"] == late_page["batches"]
    assert filtered(sender_id=colleague_id)["summary"] == late_summary
    retrieved = filtered(search=sent_code)["batches"][0]["results"][0]
    assert retrieved["read_at"] == other_reader["read_at"]

    checked(owner.delete(f"/api/team/members/{colleague_id}"), 204)
    assert filtered(sender_id=colleague_id)["batches"][0]["id"] == retried["id"]
    assert checked(colleague.get(history_url, params={"sender_id": sender["id"]})) == {
        "batches": [], "next_before": None, "senders": [], "technicians": [], "summary": empty_summary,
        "duration_filter_options": None, "next_before_work_order": None,
    }
    assert colleague.get(history_url, params={"before": batch["id"]}).status_code == 404
    assert colleague.post(history_url, json={"request_id": str(uuid4()), "retry_of": batch["id"]}).status_code == 404
    empty_export = colleague.get(export_url, params=export_filters)
    assert empty_export.status_code == 200
    details, summary = empty_export.content.decode("utf-8-sig").split("\r\n\r\n", 1)
    assert list(DictReader(StringIO(details))) == []
    assert [row[1] for row in summary_rows(summary)[1:]] == ["0", "0", "0", "0", "0", "0", "—", "—", "—"]
    empty_pdf = "\n".join(pdf_pages(colleague.get(pdf_url, params=export_filters), "toplu-hatirlatma-gecmisi"))
    assert "Bu filtrelere uyan toplu hatırlatma yok." in empty_pdf
    assert all(value in " ".join(empty_pdf.split()) for value in (
        "Gönderilen 0", "Atlanan 0", "Gönderimi doğrulanamayan 0", "Okundu 0", "Okunmadı 0",
        "1 saatten geç okunanlar 0", "Ortalama okunma süresi —",
        "En kısa okunma süresi —", "En uzun okunma süresi —",
    ))
    assert all(code not in empty_pdf for code in matching_orders)
    assert checked(colleague.get(history_url, params={"search": "BULK-READ"}))["summary"] == empty_summary
    # Two distinct durations, including a zero-second read on a batch beyond the first page.
    oldest_day = date(2000, 1, 1)
    with main.SessionLocal() as db:
        notice = db.get(models.PartReadyNotification, UUID(sent["receipt_id"]))
        notice.read_by_id = UUID(colleague_id)
        db.get(models.AuditEvent, send_id).created_at = notice.read_at
        db.get(models.AuditEvent, UUID(batch["id"])).created_at = scheduling.local_day_start(oldest_day)
        db.commit()
    page = filtered()
    assert page["next_before"] and batch["id"] not in {item["id"] for item in page["batches"]}
    assert page["summary"]["average_read_delay_seconds"] == 91928
    assert page["summary"]["shortest_read_delay_seconds"] == 0
    assert page["summary"]["longest_read_delay_seconds"] == int(delay.total_seconds())
    zero_filters = {"search": sent_code, "end_date": oldest_day}
    zero_summary = filtered(**zero_filters)["summary"]
    without_delay = filtered(search=read_code)["summary"]
    for key in ("average_read_delay_seconds", "shortest_read_delay_seconds", "longest_read_delay_seconds"):
        assert zero_summary[key] == 0
        assert without_delay[key] is None
    for params, average, shortest, longest in (
        ({}, "1 gün 1 sa 32 dk 8 sn", "0 sn", "2 gün 3 sa 4 dk 17 sn"),
        (zero_filters, "0 sn", "0 sn", "0 sn"),
    ):
        expected = [
            ["Ortalama okunma süresi", average], ["En kısa okunma süresi", shortest], ["En uzun okunma süresi", longest],
        ]
        _, totals = owner.get(export_url, params=params).content.decode("utf-8-sig").split("\r\n\r\n", 1)
        assert [row[:2] for row in summary_rows(totals)[-3:]] == expected
        report = " ".join(" ".join(pdf_pages(owner.get(pdf_url, params=params), "toplu-hatirlatma-gecmisi")).split())
        assert all(f"{label} {value}" in report for label, value in expected)

    for kind, expected_batch, target, code, duration, label in (
        ("shortest", batch, sent, sent_code, 0, "0 sn"),
        ("longest", retried, failed, retry_code, int(delay.total_seconds()), "2 gün 3 sa 4 dk 17 sn"),
    ):
        selected = {"read_duration": kind}
        page = filtered(**selected)
        assert page["duration_filter_options"] == {"shortest": 0, "longest": int(delay.total_seconds())}
        [match] = page["batches"]
        assert match["id"] == expected_batch["id"] and page["next_before"] is None
        [result] = match["results"]
        assert result["work_order_id"] == target["work_order_id"]
        assert result["read_delay_seconds"] == duration
        assert page["summary"] == {
            **empty_summary, "sent": 1, "read": 1, "read_late": int(kind == "longest"),
            "average_read_delay_seconds": duration, "shortest_read_delay_seconds": duration,
            "longest_read_delay_seconds": duration,
        }
        assert filtered(**selected, before=expected_batch["id"])["batches"] == []
        detail, totals = owner.get(export_url, params=selected).content.decode("utf-8-sig").split("\r\n\r\n", 1)
        assert [row["İş emri"] for row in DictReader(StringIO(detail))] == [code]
        assert [row[1] for row in summary_rows(totals)[-3:]] == [label, label, label]
        report = " ".join(" ".join(pdf_pages(owner.get(pdf_url, params=selected), "toplu-hatirlatma-gecmisi")).split())
        assert all(f"{title} {label}" in report for title in ("En kısa okunma süresi", "En uzun okunma süresi"))
        assert code in report and read_code not in report
        assert (sent_code if code == retry_code else retry_code) not in report

    # Resolve extremes within the remaining filters, even when they select the opposite overall extreme.
    assert filtered(**zero_filters, read_duration="longest")["batches"][0]["id"] == batch["id"]
    assert filtered(read_state="read_late", read_duration="shortest")["batches"][0]["id"] == retried["id"]
    assert not filtered(read_state="unread", read_duration="shortest")["batches"]
    for url in (history_url, export_url, pdf_url):
        assert owner.get(url, params={"read_duration": "invalid"}).status_code == 422
        assert owner.get(url, params={"sort": "invalid"}).status_code == 422

    def sorted_entries(**params):
        page = filtered(**params)
        entries = list(page["batches"])
        cursors = set()
        while page["next_before"]:
            cursor = page["next_before"], page["next_before_work_order"]
            assert cursor[1] and cursor not in cursors
            cursors.add(cursor)
            page = filtered(**params, before=cursor[0], before_work_order=cursor[1])
            entries.extend(page["batches"])
        assert all(len(entry["results"]) == 1 for entry in entries)
        return [entry["results"][0] for entry in entries]

    for sort, measured in (("read_asc", [0, int(delay.total_seconds())]), ("read_desc", [int(delay.total_seconds()), 0])):
        entries = sorted_entries(sort=sort)
        assert len(entries) == 15
        assert [row["read_delay_seconds"] for row in entries] == [*measured, *([None] * 13)]
        assert [row["work_order_id"] for row in entries[:2]] == (
            [sent["work_order_id"], failed["work_order_id"]] if sort == "read_asc"
            else [failed["work_order_id"], sent["work_order_id"]]
        )
        detail, _ = owner.get(export_url, params={"sort": sort}).content.decode("utf-8-sig").split("\r\n\r\n", 1)
        expected_codes = [f"SE-{entry['work_order_id'][:6].upper()}" for entry in entries]
        assert [row["İş emri"] for row in DictReader(StringIO(detail))] == expected_codes
        report = " ".join(pdf_pages(owner.get(pdf_url, params={"sort": sort}), "toplu-hatirlatma-gecmisi"))
        assert re.findall(r"SE-[A-F0-9]{6}", report) == expected_codes
        assert filtered(sort=sort)["summary"] == filtered()["summary"]
        assert len(sorted_entries(sort=sort, read_state="read_late", read_duration="longest")) == 1

    for params, expected_codes, minimum, maximum in (
        ({"max_read_seconds": 0}, [sent_code], 0, 0),
        ({"min_read_seconds": 1}, [retry_code], int(delay.total_seconds()), int(delay.total_seconds())),
        ({"min_read_seconds": 0, "max_read_seconds": int(delay.total_seconds()), "sort": "read_asc"},
         [sent_code, retry_code], 0, int(delay.total_seconds())),
        ({"min_read_seconds": int(delay.total_seconds()), "max_read_seconds": int(delay.total_seconds()),
          "read_state": "read_late", "technician_id": replacement["id"], "sort": "read_desc"},
         [retry_code], int(delay.total_seconds()), int(delay.total_seconds())),
        ({"min_read_seconds": 1, "max_read_seconds": int(delay.total_seconds()) - 1}, [], None, None),
        ({"max_read_seconds": 0, "read_duration": "longest"}, [sent_code], 0, 0),
    ):
        page = filtered(**params)
        order_codes = [
            f"SE-{row['work_order_id'][:6].upper()}" for item in page["batches"] for row in item["results"]
        ]
        assert order_codes == expected_codes
        assert page["summary"]["shortest_read_delay_seconds"] == minimum
        assert page["summary"]["longest_read_delay_seconds"] == maximum
        assert page["summary"]["sent"] == len(expected_codes)
        assert page["summary"]["read"] == len(expected_codes)
        if params.get("read_duration"):
            assert page["duration_filter_options"] == {"shortest": 0, "longest": 0}
        detail, totals = owner.get(export_url, params=params).content.decode("utf-8-sig").split("\r\n\r\n", 1)
        assert [row["İş emri"] for row in DictReader(StringIO(detail))] == expected_codes
        assert list(csv_reader(StringIO(totals)))[1][:2] == ["Gönderilen", str(len(expected_codes))]
        report = " ".join(pdf_pages(owner.get(pdf_url, params=params), "toplu-hatirlatma-gecmisi"))
        assert re.findall(r"SE-[A-F0-9]{6}", report) == expected_codes

    for bounds, language, label, expected in (
        ({"min_read_seconds": 3600, "min_read_unit": "hours", "max_read_seconds": 192000, "max_read_unit": "minutes"},
         "tr", "Okunma süresi aralığı", "En az 1 saat · En fazla 3200 dakika"),
        ({"min_read_seconds": 3600, "min_read_unit": "hours"},
         "en", "Time-to-read range", "At least 1 hour"),
        ({"max_read_seconds": 3600, "max_read_unit": "minutes"},
         "tr", "Okunma süresi aralığı", "En fazla 60 dakika"),
        ({"max_read_seconds": 0}, "tr", "Okunma süresi aralığı", "En fazla 0 saniye"),
        ({"min_read_seconds": 1, "max_read_seconds": 59, "max_read_unit": "minutes"},
         "en", "Time-to-read range", "At least 1 second · At most 59 seconds"),
    ):
        params = {**bounds, "language": language}
        _, totals = owner.get(export_url, params=params).content.decode("utf-8-sig").split("\r\n\r\n", 1)
        summary_row = list(csv_reader(StringIO(totals)))[-1]
        assert summary_row == [label, expected, *empty_summary_cells]
        report = " ".join(" ".join(pdf_pages(owner.get(pdf_url, params=params), "toplu-hatirlatma-gecmisi")).split())
        filters_heading = "Uygulanan filtreler" if language == "tr" else "Applied filters"
        assert filters_heading in report and f"{label} {expected}" in report

    all_filters = {
        "start_date": "1999-12-31", "end_date": oldest_day, "sender_id": sender["id"],
        "technician_id": technician["id"], "outcome": "sent", "read_state": "read", "search": "İŞ-ÖĞE",
        "sort": "read_desc", "read_duration": "shortest", "max_read_seconds": 3600, "max_read_unit": "hours",
    }
    expected_filters = [
        ["Uygulanan filtreler", ""], ["Tarih aralığı", "Başlangıç 31.12.1999 · Bitiş 01.01.2000"],
        ["Gönderen", sender["full_name"]], ["Usta", "Atölye Ustası"], ["Gönderim sonucu", "Gönderildi"],
        ["Okunma durumu", "Okundu"], ["Okunma süresi seçimi", "En kısa okunma süresi"],
        ["Arama", "İŞ-ÖĞE"], ["Sıralama", "Okunma süresi • En uzundan en kısaya"],
        ["Okunma süresi aralığı", "En fazla 1 saat"],
    ]
    detail, totals = owner.get(export_url, params=all_filters).content.decode("utf-8-sig").split("\r\n\r\n", 1)
    assert [row["İş emri"] for row in DictReader(StringIO(detail))] == [sent_code]
    assert [row[:2] for row in list(csv_reader(StringIO(totals)))[-len(expected_filters):]] == expected_filters
    report = " ".join(" ".join(pdf_pages(owner.get(pdf_url, params=all_filters), "toplu-hatirlatma-gecmisi")).split())
    assert all(f"{label} {value}".strip() in report for label, value in expected_filters)
    assert sent_code in report and retry_code not in report

    unsafe_search = '=HYPERLINK("test")'
    _, totals = owner.get(export_url, params={"search": unsafe_search}).content.decode("utf-8-sig").split("\r\n\r\n", 1)
    assert ["Arama", "'" + unsafe_search, *empty_summary_cells] in list(csv_reader(StringIO(totals)))

    # Names are resolved only from the requesting workshop's reminder history.
    unknown_filters = {"sender_id": str(uuid4()), "technician_id": str(uuid4()), "start_date": day}
    detail, totals = owner.get(export_url, params=unknown_filters).content.decode("utf-8-sig").split("\r\n\r\n", 1)
    assert not list(DictReader(StringIO(detail)))
    assert [row[:2] for row in list(csv_reader(StringIO(totals)))[-4:]] == [
        ["Tarih aralığı", "Başlangıç 10.06.2026"], ["Gönderen", "Adı bulunamadı"],
        ["Usta", "Adı bulunamadı"], ["Sıralama", "En yeni gönderimler"],
    ]

    for url in (history_url, export_url, pdf_url):
        for invalid_range in (
            {"min_read_seconds": -1}, {"max_read_seconds": "0.5"}, {"min_read_seconds": 5, "max_read_seconds": 4},
            {"min_read_seconds": 1, "min_read_unit": "invalid"},
        ):
            assert owner.get(url, params=invalid_range).status_code == 422

    with main.SessionLocal() as db:
        db.get(models.AuditEvent, retry_send_id).created_at = read_at
        db.commit()
    tied = filtered(read_duration="shortest")
    assert tied["duration_filter_options"] == {"shortest": 0, "longest": 0}
    assert [item["id"] for item in tied["batches"]] == [retried["id"], batch["id"]]
    assert all(len(item["results"]) == 1 for item in tied["batches"])
    assert [row["work_order_id"] for row in sorted_entries(sort="read_asc", read_duration="shortest")] == [
        failed["work_order_id"], sent["work_order_id"],
    ]
    # A single batch can straddle a sorted page boundary, even when its durations are all missing.
    tied_ids = sorted(str(uuid4()) for _ in range(12))
    with main.SessionLocal() as db:
        db.add(models.AuditEvent(
            user_id=UUID(sender["id"]), actor_id=UUID(sender["id"]), entity_type="part_reminder_batch",
            event_type=main.PART_REMINDER_BATCH_EVENT, event_data={
                "actor_name": sender["full_name"],
                "results": [
                    {"work_order_id": order, "receipt_id": str(uuid4()), "vehicle_code": "SORTED-CURSOR",
                     "status": "skipped", "reason": "part_reminder_no_recipient"}
                    for order in tied_ids
                ],
            },
        ))
        db.commit()
    assert [row["work_order_id"] for row in sorted_entries(search="SORTED-CURSOR", sort="read_desc")] == tied_ids


def test_bulk_part_reminder_pdf_includes_all_pages_with_repeated_headers(clients):
    owner, _ = clients
    sender = checked(owner.get("/api/auth/me"))["user"]
    sent_at = scheduling.local_day_start(date(2026, 6, 10))
    long_sender = "Ayşe Gül Öztürk & Çağrı Şahin " * 4
    with main.SessionLocal() as db:
        order_codes = []
        for index in range(60):
            work_order_id = uuid4()
            order_codes.append(f"SE-{work_order_id.hex[:6].upper()}")
            db.add(models.AuditEvent(
                user_id=UUID(sender["id"]), actor_id=UUID(sender["id"]),
                event_type=main.PART_REMINDER_BATCH_EVENT, entity_type="part_reminder_batch",
                created_at=sent_at + timedelta(seconds=index),
                event_data={"actor_name": long_sender, "results": [{
                    "work_order_id": str(work_order_id), "receipt_id": str(uuid4()),
                    "status": "skipped", "reason": "part_reminder_no_recipient",
                }]},
            ))
        db.commit()
    response = owner.get("/api/workshop-queue/part-reminder-batches/export.pdf", params={
        "start_date": "2026-06-10", "end_date": "2026-06-10", "sender_id": sender["id"], "outcome": "skipped",
    })
    pages = pdf_pages(response, "toplu-hatirlatma-gecmisi")
    assert len(pages) >= 3
    for page_number, page in enumerate(pages, start=1):
        words = " ".join(page.split())
        for title in ("Gönderen", "Gönderim tarihi", "İş emri", "Sonuç", "Atlanma nedeni", "Usta",
                      "Okunma durumu", "Okunma tarihi", "Okunma süresi"):
            assert title in words
        assert f"Sayfa {page_number}" in page
    report = " ".join(" ".join(pages).split())
    assert "60 iş emri sonucu" in report
    assert all(value in " ".join(pages[0].split()) for value in (
        "Gönderim özeti", "Gönderilen 0", "Atlanan 60", "Gönderimi doğrulanamayan 0", "Okundu 0", "Okunmadı 0",
        "1 saatten geç okunanlar 0", "Ortalama okunma süresi —",
        "En kısa okunma süresi —", "En uzun okunma süresi —",
    ))
    assert "Ayşe Gül Öztürk & Çağrı Şahin" in report
    assert "Sorumlu ustanın aktif bildirim hesabı yok." in report
    assert all(report.count(code) == 1 for code in order_codes)
