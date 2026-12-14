from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

from fastapi.testclient import TestClient

from app import main, scheduling
from test_speech_and_estimate_changes import checked, deposit, extra, proposal
from test_team_and_photos import create_invite
from test_work_order_review import clients  # noqa: F401


def test_customer_sees_progress_through_payment_and_delivery(clients):
    owner, outsider = clients
    order, estimate_url, public, customer, access = proposal(owner)
    order_url = f"/api/work-orders/{order['id']}"
    update_path = f"{order_url}/customer-progress"

    def tracking():
        response = customer.post(f"{public}/details", json=access)
        assert response.headers["cache-control"] == "private, no-store"
        assert "İşletme içi teknik kayıt" not in response.text
        return checked(response)["service_progress"]

    assert tracking()["next_action"] == "pay_deposit"
    assert customer.post(f"{public}/details", json={"token": "x" * 40}).status_code == 404
    date = str(scheduling.workshop_today() + timedelta(days=1))
    payload = {"expected_delivery_on": date, "customer_update_note": "Parça yarın gelecek.", "version": None}
    assert outsider.put(update_path, json=payload).status_code == 404
    assert customer.put(update_path, json=payload).status_code == 401
    saved = checked(owner.put(update_path, json=payload))
    assert checked(owner.put(update_path, json=payload))["customer_updated_at"] == saved["customer_updated_at"]
    checked(owner.patch(order_url, json={"diagnosis": "İşletme içi teknik kayıt"}))
    assert tracking()["expected_delivery_on"] == date
    assert tracking()["note"] == "Parça yarın gelecek."

    deposit(customer, public, access)
    for stage in ("repairing", "waiting_parts"):
        checked(owner.patch(order_url, json={"status": stage}))
        assert tracking()["status"] == stage
        assert tracking()["next_action"] == "await_workshop"

    item = extra(owner, estimate_url)
    assert tracking()["next_action"] == "review_extra"
    decision = checked(customer.post(f"{public}/extras/{item}/decision", json={**access, "decision": "approved"}))
    assert decision["service_progress"]["next_action"] == "await_workshop"

    checked(owner.patch(order_url, json={"status": "completed"}))
    assert tracking()["next_action"] == "await_invoice"
    invoice = checked(owner.post(f"{estimate_url}/invoice", json={}), 201)
    assert tracking()["next_action"] == "pay_balance"
    assert owner.post(f"{order_url}/deliver").status_code == 409
    checked(owner.post(f"/api/invoices/{invoice['id']}/payments", json={
        "method": "cash", "amount": invoice["balance_due"],
    }), 201)
    assert tracking()["next_action"] == "collect_vehicle"
    checked(owner.post(f"{order_url}/deliver"))
    progress = tracking()
    assert progress["status"] == "delivered"
    assert progress["next_action"] is progress["expected_delivery_on"] is None
    assert {item["event"] for item in progress["milestones"]} == {
        "opened", "approved", "deposit_paid", "repair_completed", "delivered",
    }
    assert owner.put(update_path, json=payload).status_code == 409


def test_tracking_link_visibility_and_role_concurrency(clients):
    owner, employee = clients
    order, estimate_url, public, customer, access = proposal(owner)
    path = f"/api/work-orders/{order['id']}/customer-progress"
    date = str(scheduling.workshop_today() + timedelta(days=1))
    payload = {"expected_delivery_on": date, "customer_update_note": "  Teslim için hazırlanıyor.  ", "version": None}
    _, token = create_invite(owner, "shop2@example.com", "mechanic")
    checked(employee.post("/api/team/accept", json=token))
    assert employee.put(path, json=payload).status_code == 403
    member = checked(owner.get("/api/team/members"))[0]
    assert owner.patch(f"/api/team/members/{member['id']}", json={"role": "advisor"}).status_code == 204
    past_date = str(scheduling.workshop_today() - timedelta(days=1))
    assert employee.put(path, json={**payload, "expected_delivery_on": past_date}).status_code == 422
    saved = checked(employee.put(path, json=payload))
    assert saved["customer_update_note"] == "Teslim için hazırlanıyor."
    assert owner.put(path, json={**payload, "customer_update_note": "Eski kayıt"}).status_code == 409

    renewed = checked(owner.post(f"{estimate_url}/send"))
    new_token = parse_qs(urlsplit(renewed["approval_url"]).fragment)["token"][0]
    new_access = {"token": new_token}
    assert customer.post(f"{public}/details", json=access).status_code == 404
    assert checked(customer.post(f"{public}/details", json=new_access))["service_progress"]["note"] == saved["customer_update_note"]
    checked(owner.put(path, json={
        "expected_delivery_on": None, "customer_update_note": "   ", "version": saved["customer_updated_at"],
    }))
    cleared = checked(customer.post(f"{public}/details", json=new_access))["service_progress"]
    assert cleared["note"] is cleared["expected_delivery_on"] is cleared["updated_at"] is None

    deposit(customer, public, new_access)
    checked(owner.post(f"{estimate_url}/cancel-and-refund", json={"reason": "Servis iptal edildi"}))
    cancelled = checked(TestClient(main.app).post(f"{public}/details", json=new_access))["service_progress"]
    assert cancelled["status"] == "cancelled"
    assert cancelled["next_action"] is None
    assert "refunded" in {item["event"] for item in cancelled["milestones"]}
