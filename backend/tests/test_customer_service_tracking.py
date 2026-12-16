from datetime import timedelta
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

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


def test_production_disables_test_card_routes_and_keeps_cash_payments(clients, monkeypatch):
    owner, _ = clients
    monkeypatch.setattr(main.settings, "test_card_payments_enabled", False)
    order, estimate_url, public, customer, access = proposal(owner)
    public_estimate = checked(customer.post(f"{public}/details", json=access))
    assert public_estimate["deposit_state"] == "awaiting_payment"
    assert public_estimate["service_progress"]["next_action"] is None
    assert customer.post(f"{public}/payment/start", json={**access, "stage": "deposit"}).status_code == 404

    challenge_id = uuid4()
    token = "x" * 64
    for action, fields in (("details", {}), ("verify", {"code": "123456"})):
        assert customer.post(f"{public}/payment/{challenge_id}/{action}", json={
            **access, "challenge_token": token, **fields,
        }).status_code == 404
        assert owner.post(f"/api/card-payment/challenges/{challenge_id}/{action}", json={
            "token": token, **fields,
        }).status_code == 404

    checked(owner.post(f"{estimate_url}/cash-deposit", json={"note": "Atölyede tahsil edildi"}))
    checked(owner.patch(f"/api/work-orders/{order['id']}", json={"status": "completed"}))
    invoice = checked(owner.post(f"{estimate_url}/invoice", json={}), 201)
    public_estimate = checked(customer.post(f"{public}/details", json=access))
    assert public_estimate["balance_payment_available"] is False
    assert public_estimate["service_progress"]["next_action"] is None
    assert customer.post(f"{public}/payment/start", json={**access, "stage": "balance"}).status_code == 404

    endpoint = f"/api/invoices/{invoice['id']}"
    amount = invoice["balance_due"]
    assert owner.post(f"{endpoint}/card-payment/start", json={"amount": amount, "card_last4": "4242"}).status_code == 404
    assert owner.post(f"{endpoint}/payments", json={"method": "test_card", "amount": amount}).status_code == 422
    paid = checked(owner.post(f"{endpoint}/payments", json={"method": "cash", "amount": amount}), 201)
    assert paid["status"] == "paid"
    assert checked(customer.post(f"{public}/details", json=access))["service_progress"]["next_action"] == "collect_vehicle"
