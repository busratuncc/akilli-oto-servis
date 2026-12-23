from datetime import datetime, time, timedelta, timezone
from decimal import Decimal
from urllib.parse import parse_qs, urlsplit
from uuid import UUID, uuid4

from fastapi.testclient import TestClient

from app import main, models, scheduling
from test_speech_and_estimate_changes import checked, deposit, extra, proposal
from test_team_and_photos import create_invite, sample_image
from test_work_order_review import clients, create_order, create_vehicle  # noqa: F401


QUEUE = "/api/workshop-queue"


def test_queue_shows_technician_and_orders_pickups_by_local_time(clients, monkeypatch):
    owner, _ = clients
    now = datetime(2026, 12, 20, 13, 35, 20, tzinfo=scheduling.WORKSHOP_TIMEZONE)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now.astimezone(tz) if tz else now.replace(tzinfo=None)

    monkeypatch.setattr(main, "datetime", Clock)
    monkeypatch.setattr(scheduling, "workshop_today", now.date)
    vehicle = create_vehicle(owner, "Q-TIME")
    technician = checked(owner.post("/api/technicians", json={"full_name": "Sorumlu Usta"}), 201)
    late = create_order(owner, vehicle, "P0300", technician_id=technician["id"])
    today = create_order(owner, vehicle, "P0300", status="repairing")
    date_only = create_order(owner, vehicle, "P0300", status="inspection")
    missing = create_order(owner, vehicle, "P0300")

    def path(item):
        return f"/api/work-orders/{item['id']}/customer-progress"

    plan = {"expected_delivery_on": str(now.date()), "customer_update_note": None, "version": None}
    assert owner.put(path(today), json={**plan, "expected_delivery_time": "12:10"}).status_code == 422
    assert owner.put(path(today), json={**plan, "expected_delivery_on": None, "expected_delivery_time": "15:00"}).status_code == 422
    assert owner.put(path(today), json={**plan, "expected_delivery_time": "15:00:30"}).status_code == 422
    with main.SessionLocal.begin() as db:
        order = db.get(models.WorkOrder, UUID(late["id"]))
        order.expected_delivery_on, order.expected_delivery_time = now.date(), time(13, 30)
    saved = checked(owner.put(path(today), json={**plan, "expected_delivery_time": "15:10"}))
    checked(owner.put(path(date_only), json=plan))
    rows = checked(owner.get(QUEUE))["orders"]
    assert [row["work_order_id"] for row in rows] == [late["id"], today["id"], date_only["id"], missing["id"]]
    assert [row["delivery_state"] for row in rows] == ["overdue", "today", "today", "unscheduled"]
    assert [row["customer_notification_state"] for row in rows] == ["pending", None, None, None]
    assert (rows[0]["technician_name"], rows[0]["technician_id"], rows[0]["expected_delivery_time"]) == (
        "Sorumlu Usta", technician["id"], "13:30:00",
    )
    assert rows[1]["technician_name"] is None and rows[2]["expected_delivery_time"] is None
    # Date-only clients can edit the public note without clearing an existing time.
    now += timedelta(seconds=1)
    note = checked(owner.put(path(today), json={
        **plan, "version": saved["customer_updated_at"], "customer_update_note": "Güncel bilgi",
    }))
    assert note["expected_delivery_time"] == "15:10:00"
    assert owner.put(path(today), json={
        **plan, "version": saved["customer_updated_at"], "expected_delivery_time": "16:10",
    }).status_code == 409
    moved = checked(owner.put(path(today), json={
        **plan, "version": note["customer_updated_at"], "expected_delivery_on": str(now.date() + timedelta(days=1)),
    }))
    assert moved["expected_delivery_time"] is None
    row = next(item for item in checked(owner.get(QUEUE))["orders"] if item["work_order_id"] == today["id"])
    assert row["delivery_state"] == "planned"


def test_queue_notification_follows_the_current_delivery_plan(clients, monkeypatch):
    owner, _ = clients
    job = create_order(owner, create_vehicle(owner, "Q-NOTIFY"), "P0300")
    base = f"/api/work-orders/{job['id']}"
    history = f"{base}/customer-notifications"
    progress = f"{base}/customer-progress"
    today = scheduling.workshop_today()
    day = (today + timedelta(days=2)).isoformat()
    instant = datetime.combine(today + timedelta(days=1), time(9), scheduling.WORKSHOP_TIMEZONE)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return instant.astimezone(tz) if tz else instant.replace(tzinfo=None)

    monkeypatch.setattr(main, "datetime", Clock)
    plan = {
        "expected_delivery_on": day, "expected_delivery_time": "14:00", "version": None,
        "delivery_delay_reason": "Parça bekleniyor", "customer_update_note": None,
    }

    def row():
        return checked(owner.get(QUEUE))["orders"][0]

    saved = checked(owner.put(progress, json=plan))
    assert row()["customer_notification_state"] == "pending"
    assert row()["customer_notified_at"] is None
    first_request = {"request_id": str(uuid4()), "delivery_plan_revision": saved["delivery_plan_revision"]}
    first = checked(owner.post(history, json=first_request), 201)
    assert row()["customer_notification_state"] == "notified"
    assert row()["customer_notified_at"] == first["notified_at"]

    # A note, private reason, or visibility edit keeps the same delivery plan.
    instant += timedelta(seconds=1)
    plan.update(version=saved["customer_updated_at"], customer_update_note="Yeni not", customer_show_delivery_time=True)
    edited = checked(owner.put(progress, json={**plan, "delivery_delay_reason": "Parça sevkiyatı gecikti"}))
    assert edited["delivery_plan_revision"] == first_request["delivery_plan_revision"]
    assert row()["customer_notification_state"] == "notified"

    instant += timedelta(seconds=1)
    moved = checked(owner.put(progress, json={**plan, "version": edited["customer_updated_at"], "expected_delivery_time": "16:00"}))
    assert row()["customer_notification_state"] == "renotify"
    assert row()["customer_notified_at"] == first["notified_at"]
    assert checked(owner.post(history, json=first_request), 201) == first
    assert owner.post(history, json={**first_request, "request_id": str(uuid4())}).status_code == 409
    assert row()["customer_notification_state"] == "renotify"

    instant += timedelta(seconds=1)
    restored = checked(owner.put(progress, json={**plan, "version": moved["customer_updated_at"]}))
    assert row()["customer_notification_state"] == "renotify"
    second = checked(owner.post(history, json={
        "request_id": str(uuid4()), "delivery_plan_revision": restored["delivery_plan_revision"],
    }), 201)
    assert row()["customer_notification_state"] == "notified"
    instant += timedelta(seconds=1)
    checked(owner.put(progress, json={
        **plan, "version": restored["customer_updated_at"], "expected_delivery_on": (today + timedelta(days=3)).isoformat(),
    }))
    assert row()["customer_notification_state"] == "renotify"
    assert checked(owner.get(history)) == [second, first]


def test_queue_preserves_first_plan_and_tracks_repair_separately_from_pickup(clients, monkeypatch):
    owner, other = clients
    job, estimate_url, public, customer, access = proposal(owner)
    deposit(customer, public, access)
    path = f"/api/work-orders/{job['id']}"
    now = datetime.now(scheduling.WORKSHOP_TIMEZONE).replace(hour=9, minute=0, second=0, microsecond=0)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now.astimezone(tz) if tz else now.replace(tzinfo=None)

    monkeypatch.setattr(main, "datetime", Clock)
    plan = {"expected_delivery_on": now.date().isoformat(), "customer_update_note": None}

    def save_plan(hour, prior=None):
        return checked(owner.put(f"{path}/customer-progress", json={
            **plan, "expected_delivery_time": hour, "version": prior["customer_updated_at"] if prior else None,
        }))

    initial = save_plan("15:00")
    now += timedelta(minutes=1)
    without_plan = checked(owner.put(f"{path}/customer-progress", json={
        **plan, "expected_delivery_on": None, "version": initial["customer_updated_at"],
    }))
    now += timedelta(minutes=1)
    revised = save_plan("16:30", without_plan)
    assert revised["initial_delivery_on"] == revised["expected_delivery_on"] == now.date().isoformat()
    assert (revised["initial_delivery_time"], revised["expected_delivery_time"]) == ("15:00:00", "16:30:00")
    assert checked(owner.get(QUEUE))["orders"][0]["repair_vs_initial_seconds"] is None

    now = now.replace(hour=16, minute=20)
    finished = checked(owner.patch(path, json={"status": "completed"}))
    [row] = checked(owner.get(QUEUE))["orders"]
    assert datetime.fromisoformat(row["completed_at"]) == datetime.fromisoformat(finished["completed_at"])
    assert row["delivered_at"] is None and row["handover_vs_current_seconds"] is None
    assert row["repair_vs_initial_seconds"] == 80 * 60
    assert row["repair_vs_current_seconds"] == -10 * 60
    reason = {"reason": "  Parça geç geldi.  ", "previous_reason": None, "completed_at": row["completed_at"]}
    assert other.patch(f"{path}/repair-delay", json=reason).status_code == 404
    assert owner.patch(f"{path}/repair-delay", json={
        **reason, "completed_at": (now - timedelta(minutes=1)).isoformat(),
    }).status_code == 409
    assert checked(owner.patch(f"{path}/repair-delay", json=reason))["repair_delay_reason"] == "Parça geç geldi."
    assert checked(owner.patch(f"{path}/repair-delay", json=reason))["repair_delay_reason"] == "Parça geç geldi."
    assert owner.patch(f"{path}/repair-delay", json={**reason, "reason": "Başka sebep"}).status_code == 409

    invoice = checked(owner.post(f"{estimate_url}/invoice", json={}), 201)
    checked(owner.post(f"/api/invoices/{invoice['id']}/payments", json={"method": "cash", "amount": invoice["balance_due"]}), 201)
    now += timedelta(days=1, minutes=10)
    delivered = checked(owner.post(f"{path}/deliver"))
    [row] = checked(owner.get(QUEUE))["delivered_orders"]
    assert datetime.fromisoformat(row["delivered_at"]) == datetime.fromisoformat(delivered["delivered_at"]) == now
    assert datetime.fromisoformat(row["completed_at"]) == datetime.fromisoformat(finished["completed_at"])
    assert row["repair_vs_initial_seconds"] == 80 * 60
    assert row["repair_vs_current_seconds"] == -10 * 60
    assert row["handover_vs_current_seconds"] == 24 * 60 * 60
    assert row["repair_delay_reason"] == "Parça geç geldi."
    customer_record = checked(customer.post(f"{public}/details", json=access))
    assert "repair_delay_reason" not in customer_record and "Parça geç geldi." not in str(customer_record)


def test_queue_does_not_estimate_a_difference_for_a_date_only_plan(clients):
    owner, _ = clients
    job = create_order(owner, create_vehicle(owner, "Q-DATE-ONLY"), "P0300")
    path = f"/api/work-orders/{job['id']}"
    checked(owner.put(f"{path}/customer-progress", json={
        "expected_delivery_on": scheduling.workshop_today().isoformat(), "customer_update_note": None, "version": None,
    }))
    checked(owner.patch(path, json={"status": "completed"}))
    [row] = checked(owner.get(QUEUE))["orders"]
    assert row["initial_delivery_on"] == row["expected_delivery_on"]
    assert row["initial_delivery_time"] is None and row["completed_at"] is not None
    assert row["repair_vs_initial_seconds"] is None and row["repair_vs_current_seconds"] is None
    assert owner.patch(f"{path}/repair-delay", json={
        "reason": "Parça", "previous_reason": None, "completed_at": row["completed_at"],
    }).status_code == 409


def test_queue_tracks_approved_job_until_delivery_and_isolates_workshops(clients):
    owner, other = clients
    job, estimate_url, public, customer, access = proposal(owner)
    order_url = f"/api/work-orders/{job['id']}"
    handover_url = f"{order_url}/handover"
    other_job = create_order(other, create_vehicle(other, "Q-OTHER"), "P0300")

    def current(action):
        queue = checked(owner.get(QUEUE))
        assert queue["workshop_date"] == scheduling.workshop_today().isoformat()
        assert [item["work_order_id"] for item in queue["orders"]] == [job["id"]]
        item = queue["orders"][0]
        assert item["vehicle_code"] == "EXT-01"
        assert item["action"] == action
        return item

    assert current("await_deposit")["has_estimate"]
    assert checked(owner.get(handover_url))["state"] == "await_repair"
    assert other.get(handover_url).status_code == 404
    assert [item["work_order_id"] for item in checked(other.get(QUEUE))["orders"]] == [other_job["id"]]
    assert TestClient(main.app).get(QUEUE).status_code == 401
    deposit(customer, public, access)
    checked(owner.patch(order_url, json={"status": "waiting_parts"}))
    current("waiting_parts")
    item = extra(owner, estimate_url)
    assert current("await_extra_approval")["status"] == "waiting_parts"
    checked(customer.post(f"{public}/extras/{item}/decision", json={**access, "decision": "rejected"}))
    checked(owner.patch(order_url, json={"status": "completed"}))
    assert current("create_invoice")["invoice_id"] is None
    waiting_invoice = checked(owner.get(handover_url))
    assert waiting_invoice["state"] == "await_invoice"
    assert waiting_invoice["balance_due"] is None
    assert owner.post(f"{order_url}/deliver").status_code == 409
    for stage in ("before", "after"):
        checked(owner.post(f"{order_url}/photos", data={"stage": stage, "caption": stage},
                           files={"image": ("teslim.jpg", sample_image(), "image/jpeg")}), 201)
    invoice = checked(owner.post(f"{estimate_url}/invoice", json={}), 201)
    unpaid = current("await_balance")
    assert unpaid["invoice_id"] == invoice["id"]
    assert Decimal(unpaid["balance_due"]) == Decimal(invoice["balance_due"])
    waiting_payment = checked(owner.get(handover_url))
    assert waiting_payment["state"] == "await_balance"
    assert Decimal(waiting_payment["balance_due"]) == Decimal(invoice["balance_due"])
    assert {photo["stage"] for photo in waiting_payment["photos"]} == {"before", "after"}
    assert all(not photo["shared_with_customer"] for photo in waiting_payment["photos"])
    assert owner.post(f"{order_url}/deliver").status_code == 409
    checked(owner.post(f"/api/invoices/{invoice['id']}/payments", json={
        "method": "cash", "amount": invoice["balance_due"],
    }), 201)
    assert Decimal(current("ready_for_pickup")["balance_due"]) == 0
    item = extra(owner, estimate_url)
    current("await_extra_approval")
    assert checked(owner.get(handover_url))["state"] == "await_extra_approval"
    assert owner.post(f"{order_url}/deliver").status_code == 409
    checked(owner.post(f"{estimate_url}/extras/{item}/withdraw"))

    _, invite = create_invite(owner, "shop2@example.com", "mechanic")
    member = checked(other.post("/api/team/accept", json=invite))["user"]
    assert other.post(f"{order_url}/deliver").status_code == 403
    assert other.get(handover_url).status_code == 403
    assert owner.patch(f"/api/team/members/{member['id']}", json={"role": "advisor"}).status_code == 204
    with main.SessionLocal.begin() as db:
        db.get(models.User, UUID(member["id"])).full_name = "Teslim Danışmanı"
    assert checked(other.get(handover_url))["state"] == "ready_for_pickup"
    recorded = checked(other.post(f"{order_url}/deliver"))
    assert recorded["delivered_at"]
    assert recorded["delivered_by_name"] == "Teslim Danışmanı"
    repeated = checked(owner.post(f"{order_url}/deliver"))
    assert (repeated["delivered_at"], repeated["delivered_by_name"]) == (recorded["delivered_at"], "Teslim Danışmanı")
    result = checked(owner.get(handover_url))
    assert result["state"] == "delivered"
    assert Decimal(result["balance_due"]) == 0
    assert "Teslim Danışmanı" not in customer.post(f"{public}/details", json=access).text
    queue = checked(owner.get(QUEUE))
    assert queue["orders"] == []
    [row] = queue["delivered_orders"]
    assert (row["work_order_id"], row["action"], row["delivered_by_name"]) == (job["id"], "delivered", "Teslim Danışmanı")
    assert row["delivered_at"] is not None and row["delivery_state"] != "overdue"
    with main.SessionLocal() as db:
        assert db.get(models.WorkOrder, UUID(job["id"])).delivered_by_id == UUID(member["id"])
        assert db.query(models.AuditEvent).filter_by(event_type="work_order.delivered", entity_id=UUID(job["id"])).count() == 1


def test_queue_prioritizes_delivery_dates_and_current_offer_and_enforces_roles(clients):
    owner, employee = clients
    vehicle = create_vehicle(owner, "Q-DATES")
    dated = create_order(owner, vehicle, "P0300")
    next_up = create_order(owner, vehicle, "P0300", status="completed")
    undated = create_order(owner, vehicle, "P0300")
    cancelled = create_order(owner, vehicle, "P0300", status="cancelled")
    workshop_date = scheduling.workshop_today()

    for job, day in ((dated, workshop_date), (next_up, workshop_date + timedelta(days=1))):
        checked(owner.put(f"/api/work-orders/{job['id']}/customer-progress", json={
            "expected_delivery_on": day.isoformat(), "customer_update_note": "Müşteriye özel not", "version": None,
        }))

    def actions():
        response = owner.get(QUEUE)
        assert "Müşteriye özel not" not in response.text
        return [row["action"] for row in checked(response)["orders"]]

    assert actions() == ["in_workshop", "create_invoice", "in_workshop"]
    assert [row["work_order_id"] for row in checked(owner.get(QUEUE))["orders"]] == [
        dated["id"], next_up["id"], undated["id"],
    ]
    payload = {
        "valid_until": (workshop_date + timedelta(days=3)).isoformat(),
        "line_items": [{"item_type": "labor", "description": "Bakım", "quantity": 1, "unit_price": "1000"}],
    }
    path = f"/api/work-orders/{dated['id']}/estimates"
    first = checked(owner.post(path, json=payload), 201)
    assert actions()[0] == "send_estimate"
    link = checked(owner.post(f"/api/estimates/{first['id']}/send"))["approval_url"]
    checked(owner.post(path, json=payload), 201)
    assert actions()[0] == "await_approval"
    token = parse_qs(urlsplit(link).fragment)["token"][0]
    checked(TestClient(main.app).post(f"/api/public/estimates/{first['id']}/decision", json={
        "token": token, "decision": "approved",
    }))
    assert actions()[0] == "await_deposit"
    with main.SessionLocal.begin() as db:
        db.get(models.Estimate, UUID(first["id"])).deposit_due_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    assert actions()[0] == "renew_deposit"

    _, invite = create_invite(owner, "shop2@example.com", "mechanic")
    checked(employee.post("/api/team/accept", json=invite))
    assert employee.get(QUEUE).status_code == 403
    member = checked(owner.get("/api/team/members"))[0]
    assert owner.patch(f"/api/team/members/{member['id']}", json={"role": "advisor"}).status_code == 204
    rows = checked(employee.get(QUEUE))["orders"]
    assert rows[0]["work_order_id"] == dated["id"]
    assert cancelled["id"] not in {row["work_order_id"] for row in rows}
