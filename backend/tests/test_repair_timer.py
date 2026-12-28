from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import select

from app import main, models, scheduling
from test_speech_and_estimate_changes import deposit, proposal
from test_team_and_photos import checked, create_invite
from test_work_order_review import clients, create_order, create_vehicle  # noqa: F401


def test_mechanic_tracks_repair_and_waiting_on_the_workshop_board(clients, monkeypatch):
    owner, worker = clients
    order = create_order(owner, create_vehicle(owner, "CLOCK-01"), "P0299")
    base = f"/api/work-orders/{order['id']}"
    path = f"{base}/repair-timer"
    assert worker.get(path).status_code == 404
    _, invitation = create_invite(owner, "shop2@example.com", "mechanic")
    worker_user = checked(worker.post("/api/team/accept", json=invitation))["user"]
    now = datetime.now(timezone.utc)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now.astimezone(tz) if tz else now.replace(tzinfo=None)

    monkeypatch.setattr(main, "datetime", Clock)

    def tick(seconds):
        nonlocal now
        now += timedelta(seconds=seconds)

    def action(name, revision, **fields):
        return worker.post(path, json={"action": name, "revision": revision, **fields})

    def board():
        return checked(owner.get("/api/workshop-queue"))["orders"][0]["repair_timer"]

    assert board() is None
    assert checked(worker.get(path))["state"] == "idle"
    assert action("resume", 0).status_code == 409
    assert checked(action("start", 0))["work_order_status"] == "repairing"
    tick(4800.250)
    assert action("start", 0).status_code == 409
    assert action("pause", 1).status_code == 422
    assert action("pause", 1, reason="invalid").status_code == 422
    assert checked(action("pause", 1, reason="parts"))["work_order_status"] == "waiting_parts"
    tick(9600.750)
    timer = checked(worker.get(path))
    assert timer == board()
    assert (timer["active_seconds"], timer["waiting_seconds"], timer["wait_reason"]) == (4800, 9600, "parts")
    assert checked(action("resume", 2))["state"] == "active"
    tick(1.800)
    assert checked(action("pause", 3, reason="other_job"))["state"] == "waiting"
    tick(2.250)
    assert checked(action("resume", 4))["wait_reason"] is None
    tick(0.300)
    finished = checked(action("finish", 5))
    assert (finished["active_seconds"], finished["waiting_seconds"]) == (4802, 9603)
    assert (finished["state"], finished["can_change"], finished["work_order_status"]) == ("idle", False, "completed")
    assert main.schemas.to_utc(datetime.fromisoformat(checked(owner.get(base))["completed_at"])) == now
    tick(3600)
    assert board() == finished
    assert action("start", 6).status_code == 409
    member = checked(owner.get("/api/team/members"))[0]
    checked(owner.patch(f"/api/team/members/{member['id']}", json={"role": "advisor"}), 204)
    assert checked(worker.get(path)) == finished
    assert action("start", 6).status_code == 403
    with main.SessionLocal() as db:
        events = db.scalars(select(models.AuditEvent).where(
            models.AuditEvent.entity_id == UUID(order["id"]),
            models.AuditEvent.event_type == "work_order.repair_timer_changed",
        ).order_by(models.AuditEvent.created_at)).all()
        assert [event.event_data["action"] for event in events] == ["start", "pause", "resume", "pause", "resume", "finish"]
        assert {str(event.actor_id) for event in events} == {worker_user["id"]}


def test_timer_respects_deposit_open_parts_and_refund(clients):
    owner, _ = clients
    order, estimate, public, customer, access = proposal(owner)
    base = f"/api/work-orders/{order['id']}"
    path = f"{base}/repair-timer"

    def change(action, revision, **fields):
        return owner.post(path, json={"action": action, "revision": revision, **fields})

    assert change("start", 0).status_code == 409
    deposit(customer, public, access)
    checked(change("start", 0))
    part = checked(owner.post("/api/inventory/parts", json={
        "sku": "CLOCK-PART", "name": "Filtre", "unit": "adet",
    }), 201)
    part_order = checked(owner.post(f"{base}/part-orders", json={
        "part_id": part["id"], "quantity": 1, "expected_on": str(scheduling.workshop_today()), "supplier": "Test Tedarikçi",
    }), 201)
    checked(change("pause", 1, reason="parts"))
    assert change("finish", 2).status_code == 409
    checked(owner.patch(f"{base}/part-orders/{part_order['id']}", json={"status": "received"}))
    waiting = checked(owner.get(path))
    assert (waiting["state"], waiting["work_order_status"]) == ("waiting", "repairing")
    checked(change("resume", 2))
    checked(owner.post(f"{estimate}/cancel-and-refund", json={"reason": "Müşteri işi iptal etti"}))
    timer = checked(owner.get(path))
    assert (timer["revision"], timer["state"], timer["work_order_status"], timer["can_change"]) == (4, "idle", "cancelled", False)


def test_existing_status_edit_stops_a_running_timer(clients):
    owner, _ = clients
    order = create_order(owner, create_vehicle(owner, "CLOCK-02"), "P0299")
    base = f"/api/work-orders/{order['id']}"
    path = f"{base}/repair-timer"
    checked(owner.post(path, json={"action": "start", "revision": 0}))
    checked(owner.patch(base, json={"status": "completed"}))
    timer = checked(owner.get(path))
    assert (timer["revision"], timer["state"], timer["work_order_status"], timer["can_change"]) == (2, "idle", "completed", False)
    assert owner.post(path, json={"action": "pause", "revision": 1, "reason": "other"}).status_code == 409
