from datetime import datetime, timedelta, timezone
from decimal import Decimal
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

from fastapi.testclient import TestClient

from app import main, models, scheduling
from test_speech_and_estimate_changes import checked, deposit, extra, proposal
from test_team_and_photos import create_invite
from test_work_order_review import clients, create_order, create_vehicle  # noqa: F401


QUEUE = "/api/workshop-queue"


def test_queue_tracks_approved_job_until_delivery_and_isolates_workshops(clients):
    owner, other = clients
    job, estimate_url, public, customer, access = proposal(owner)
    order_url = f"/api/work-orders/{job['id']}"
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
    invoice = checked(owner.post(f"{estimate_url}/invoice", json={}), 201)
    unpaid = current("await_balance")
    assert unpaid["invoice_id"] == invoice["id"]
    assert Decimal(unpaid["balance_due"]) == Decimal(invoice["balance_due"])
    checked(owner.post(f"/api/invoices/{invoice['id']}/payments", json={
        "method": "cash", "amount": invoice["balance_due"],
    }), 201)
    assert Decimal(current("ready_for_pickup")["balance_due"]) == 0
    item = extra(owner, estimate_url)
    current("await_extra_approval")
    checked(owner.post(f"{estimate_url}/extras/{item}/withdraw"))
    checked(owner.post(f"{order_url}/deliver"))
    assert checked(owner.get(QUEUE))["orders"] == []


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
