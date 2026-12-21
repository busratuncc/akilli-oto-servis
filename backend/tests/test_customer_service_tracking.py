from datetime import datetime, timedelta, timezone
from decimal import Decimal
from urllib.parse import parse_qs, urlsplit
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from app import customer_tracking, main, scheduling
from test_speech_and_estimate_changes import checked, deposit, extra, proposal
from test_team_and_photos import create_invite
from test_work_order_review import clients, create_order, create_vehicle  # noqa: F401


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


def test_delivery_delay_sharing_and_tracking_preview_fields(clients, monkeypatch):
    owner, advisor = clients
    order, _, public, customer, access = proposal(owner)
    order_url = f"/api/work-orders/{order['id']}"
    path = f"{order_url}/customer-progress"
    now = datetime.now(timezone.utc)
    day = str(scheduling.workshop_today() + timedelta(days=1))
    next_day = str(scheduling.workshop_today() + timedelta(days=2))
    reason = "Tedarikçiden beklenen özel parça"
    note = "Parçanın gelmesi için ek süre gerekiyor."
    plan = {
        "expected_delivery_on": day, "expected_delivery_time": "16:20",
        "delivery_delay_reason": f"  {reason}  ", "customer_update_note": note,
        "customer_show_delivery_date": True, "customer_show_delivery_time": True, "customer_show_note": False,
        "version": None,
    }

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now.astimezone(tz) if tz else now.replace(tzinfo=None)

    def public_update():
        response = customer.post(f"{public}/details", json=access)
        assert reason not in response.text
        assert "delivery_delay_reason" not in response.text
        return checked(response)["service_progress"]

    monkeypatch.setattr(main, "datetime", Clock)
    assert advisor.put(path, json=plan).status_code == 404
    _, invite = create_invite(owner, "shop2@example.com", "mechanic")
    member = checked(advisor.post("/api/team/accept", json=invite))["user"]
    assert advisor.put(path, json=plan).status_code == 403
    assert owner.patch(f"/api/team/members/{member['id']}", json={"role": "advisor"}).status_code == 204
    assert advisor.put(path, json={**plan, "expected_delivery_time": None}).status_code == 422
    assert advisor.put(path, json={**plan, "expected_delivery_on": "2000-01-01"}).status_code == 422
    saved = checked(advisor.put(path, json=plan))
    assert saved["delivery_delay_reason"] == reason
    queue = checked(advisor.get("/api/workshop-queue"))
    [row] = queue["orders"]
    assert (row["expected_delivery_on"], row["expected_delivery_time"], row["delivery_delay_reason"]) == (day, "16:20:00", reason)
    shown = public_update()
    assert (shown["expected_delivery_on"], shown["expected_delivery_time"], shown["note"]) == (day, "16:20:00", None)

    now += timedelta(seconds=1)
    edited = checked(advisor.put(path, json={**plan, "delivery_delay_reason": reason + " (güncel)",
                                           "version": saved["customer_updated_at"]}))
    assert edited["customer_updated_at"] != saved["customer_updated_at"]
    assert public_update()["updated_at"] == shown["updated_at"]
    assert owner.put(path, json={**plan, "expected_delivery_on": next_day, "version": saved["customer_updated_at"]}).status_code == 409

    now += timedelta(seconds=1)
    hidden = checked(advisor.put(path, json={**plan, "expected_delivery_on": next_day,
                                            "customer_show_delivery_date": False, "customer_show_note": True,
                                            "version": edited["customer_updated_at"]}))
    assert hidden["customer_show_delivery_time"] is False
    shown = public_update()
    assert (shown["expected_delivery_on"], shown["expected_delivery_time"], shown["note"]) == (None, None, note)

    now += timedelta(seconds=1)
    checked(owner.put(path, json={
        "expected_delivery_on": next_day, "customer_update_note": "Eski istemciden güncellendi.",
        "version": hidden["customer_updated_at"],
    }))
    kept = checked(advisor.get(order_url))
    assert kept["customer_show_delivery_date"] is False
    assert kept["delivery_delay_reason"] == reason and kept["expected_delivery_time"] == "16:20:00"
    assert public_update()["note"] == "Eski istemciden güncellendi."


@pytest.mark.parametrize(("phone", "whatsapp_recipient"), [
    (None, None), ("0 (555) 010-20-30", "905550102030"), ("0044 7700 900123", "447700900123"),
])
def test_delay_share_works_without_an_estimate_and_shares_only_visible_details(clients, monkeypatch, phone, whatsapp_recipient):
    owner, advisor = clients
    order = create_order(owner, create_vehicle(owner, "DELAY-SHARE"), "P0299", customer_phone=phone)
    assert "customer_phone" not in order
    other_order = create_order(advisor, create_vehicle(advisor, "OTHER"), "P0299")
    path = f"/api/work-orders/{order['id']}"
    share_path = f"{path}/delivery-share"
    assert owner.get(share_path).status_code == 409
    assert advisor.get(share_path).status_code == 404
    with TestClient(main.app) as customer:
        assert customer.get(share_path).status_code == 401
        day = str(scheduling.workshop_today() + timedelta(days=2))
        plan = {
            "expected_delivery_on": day, "expected_delivery_time": "16:45",
            "delivery_delay_reason": "Özel tedarikçi bilgisi", "customer_update_note": "Parçayı bekliyoruz.",
            "customer_show_delivery_date": True, "customer_show_delivery_time": False, "customer_show_note": True,
            "version": None,
        }
        saved = checked(owner.put(f"{path}/customer-progress", json=plan))
        _, invite = create_invite(owner, "shop2@example.com", "mechanic")
        member = checked(advisor.post("/api/team/accept", json=invite))["user"]
        assert advisor.get(share_path).status_code == 403
        assert owner.patch(f"/api/team/members/{member['id']}", json={"role": "advisor"}).status_code == 204

        share_response = advisor.get(share_path)
        assert share_response.headers["cache-control"] == "private, no-store"
        share = checked(share_response)
        assert share["whatsapp_recipient"] == whatsapp_recipient
        assert (share["expected_delivery_on"], share["expected_delivery_time"], share["note"]) == (day, None, plan["customer_update_note"])
        assert plan["delivery_delay_reason"] not in share_response.text
        url = urlsplit(share["tracking_url"])
        assert url.path == f"/service-tracking/{order['id']}"
        assert not url.query
        token = parse_qs(url.fragment)["token"][0]
        public = f"/api/public{url.path}/details"
        response = customer.post(public, json={"token": token})
        assert response.headers["cache-control"] == "private, no-store"
        assert plan["delivery_delay_reason"] not in response.text
        assert "whatsapp_recipient" not in response.text and "customer_phone" not in response.text
        if whatsapp_recipient:
            assert whatsapp_recipient not in response.text
        tracking = checked(response)["service_progress"]
        assert tracking["status"] == "received"
        assert (tracking["expected_delivery_on"], tracking["expected_delivery_time"], tracking["note"]) == (day, None, plan["customer_update_note"])
        assert customer.post(public, json={"token": "x" * 40}).status_code == 404
        assert customer.post(f"/api/public/service-tracking/{other_order['id']}/details", json={"token": token}).status_code == 404

        checked(owner.put(f"{path}/customer-progress", json={
            **plan, "customer_show_delivery_date": False, "customer_show_note": False,
            "version": saved["customer_updated_at"],
        }))
        hidden = checked(advisor.get(share_path))
        assert hidden["note"] is hidden["expected_delivery_on"] is hidden["expected_delivery_time"] is None
        tracking = checked(customer.post(public, json={"token": token}))["service_progress"]
        assert tracking["note"] is tracking["expected_delivery_on"] is tracking["expected_delivery_time"] is None
        checked(owner.patch(path, json={"status": "cancelled"}))
        assert advisor.get(share_path).status_code == 409
        assert checked(customer.post(public, json={"token": token}))["service_progress"]["status"] == "cancelled"
        with monkeypatch.context() as expired:
            expired.setattr(customer_tracking, "LINK_MAX_AGE", -1)
            assert customer.post(public, json={"token": token}).status_code == 404


def test_staff_can_add_update_and_clear_order_phone_for_whatsapp(clients):
    owner, colleague = clients
    order = create_order(owner, create_vehicle(owner, "EDIT-PHONE"), "P0299")
    path = f"/api/work-orders/{order['id']}"
    phone = f"{path}/customer-phone"
    share = f"{path}/delivery-share"
    assert checked(owner.get(phone)) == {"customer_phone": None}
    first = {"customer_phone": "+90 555 010 20 30", "previous_phone": None}
    assert colleague.get(phone).status_code == 404
    assert colleague.patch(phone, json=first).status_code == 404
    _, invite = create_invite(owner, "shop2@example.com", "mechanic")
    member = checked(colleague.post("/api/team/accept", json=invite))["user"]
    assert colleague.get(phone).status_code == 403
    assert colleague.patch(phone, json=first).status_code == 403
    assert owner.patch(f"/api/team/members/{member['id']}", json={"role": "advisor"}).status_code == 204

    checked(owner.put(f"{path}/customer-progress", json={
        "expected_delivery_on": str(scheduling.workshop_today() + timedelta(days=2)),
        "expected_delivery_time": "16:30", "delivery_delay_reason": "Parça bekleniyor",
        "customer_update_note": "Yeni teslim planı hazır.", "version": None,
    }))
    assert checked(owner.get(share))["whatsapp_recipient"] is None
    added = checked(colleague.patch(phone, json=first))
    assert added == {"customer_phone": "+905550102030"}
    response = owner.get(phone)
    assert response.headers["cache-control"] == "private, no-store"
    assert checked(response) == added
    assert checked(owner.get(share))["whatsapp_recipient"] == "905550102030"
    assert checked(colleague.patch(phone, json=first)) == added
    assert owner.patch(phone, json={**first, "customer_phone": "555abc"}).status_code == 422
    assert owner.patch(phone, json={"customer_phone": None}).status_code == 422

    replacement = {"customer_phone": "0044 7700 900123", "previous_phone": added["customer_phone"]}
    updated = checked(owner.patch(phone, json=replacement))
    assert updated == {"customer_phone": "+447700900123"}
    stale = colleague.patch(phone, json={"customer_phone": None, "previous_phone": added["customer_phone"]})
    assert stale.status_code == 409
    shared = checked(colleague.get(share))
    assert shared["whatsapp_recipient"] == "447700900123"
    assert shared["note"] == "Yeni teslim planı hazır."
    assert "customer_phone" not in checked(owner.get(path))
    url = urlsplit(shared["tracking_url"])
    with TestClient(main.app) as customer:
        assert customer.get(phone).status_code == 401
        assert customer.patch(phone, json=first).status_code == 401
        public = customer.post(f"/api/public{url.path}/details", json={"token": parse_qs(url.fragment)["token"][0]})
        assert "447700900123" not in public.text and "customer_phone" not in checked(public)

    cleared = checked(colleague.patch(phone, json={"customer_phone": None, "previous_phone": updated["customer_phone"]}))
    assert cleared == {"customer_phone": None}
    assert checked(owner.get(share))["whatsapp_recipient"] is None


def test_staff_record_whatsapp_confirmation_and_see_order_history(clients, monkeypatch):
    owner, colleague = clients
    vehicle = create_vehicle(owner, "WHATSAPP-HISTORY")
    order = create_order(owner, vehicle, "P0299", customer_phone="+905550102030")
    other = create_order(owner, vehicle, "P0300")
    base = f"/api/work-orders/{order['id']}"
    path = f"{base}/customer-notifications"
    payload = {"request_id": str(uuid4())}
    assert colleague.get(path).status_code == 404
    assert colleague.post(path, json=payload).status_code == 404
    assert owner.post(path, json=payload).status_code == 409
    _, invite = create_invite(owner, "shop2@example.com", "mechanic")
    member = checked(colleague.post("/api/team/accept", json=invite))["user"]
    assert colleague.get(path).status_code == 403
    assert colleague.post(path, json=payload).status_code == 403
    assert owner.patch(f"/api/team/members/{member['id']}", json={"role": "advisor"}).status_code == 204
    with main.SessionLocal() as db:
        db.get(main.models.User, UUID(member["id"])).full_name = "Test Servis Danışmanı"
        db.commit()

    checked(colleague.put(f"{base}/customer-progress", json={
        "expected_delivery_on": str(scheduling.workshop_today() + timedelta(days=2)),
        "expected_delivery_time": "16:00", "delivery_delay_reason": "Parça bekleniyor",
        "customer_update_note": "Yeni teslim planı hazır.", "version": None,
    }))
    share = checked(colleague.get(f"{base}/delivery-share"))
    response = owner.get(path)
    assert response.headers["cache-control"] == "private, no-store"
    assert checked(response) == []
    assert colleague.post(path, json={**payload, "actor_name": "Başka kişi"}).status_code == 422

    instant = datetime.now(timezone.utc).replace(microsecond=0)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return instant.astimezone(tz) if tz else instant.replace(tzinfo=None)

    monkeypatch.setattr(main, "datetime", Clock)
    first = checked(colleague.post(path, json=payload), 201)
    assert first["actor_name"] == "Test Servis Danışmanı"
    assert datetime.fromisoformat(first["notified_at"]) == instant
    instant += timedelta(minutes=1)
    assert checked(colleague.post(path, json=payload), 201) == first
    second = checked(owner.post(path, json={"request_id": str(uuid4())}), 201)
    assert second["id"] != first["id"]
    assert datetime.fromisoformat(second["notified_at"]) == instant
    assert checked(colleague.get(path)) == [second, first]
    assert checked(owner.get(f"/api/work-orders/{other['id']}/customer-notifications")) == []
    events = [row for row in checked(owner.get("/api/auth/activity")) if row["event_type"] == "work_order.customer_notified_whatsapp"]
    assert len(events) == 2
    assert {row["actor_name"] for row in events} == {"Test Servis Danışmanı", checked(owner.get("/api/auth/me"))["user"]["full_name"]}
    assert "905550102030" not in str(events)
    with TestClient(main.app) as customer:
        assert customer.get(path).status_code == 401
        assert customer.post(path, json=payload).status_code == 401
        url = urlsplit(share["tracking_url"])
        public = checked(customer.post(f"/api/public{url.path}/details", json={"token": parse_qs(url.fragment)["token"][0]}))
        assert first["id"] not in str(public) and second["id"] not in str(public)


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


def test_manual_transfer_deposit_flows_into_invoice_without_test_bank(clients, monkeypatch):
    owner, outsider = clients
    monkeypatch.setattr(main.settings, "test_card_payments_enabled", False)
    order, estimate_url, public, customer, access = proposal(owner)
    order_url = f"/api/work-orders/{order['id']}"
    endpoint = f"{estimate_url}/deposit"
    payload = {"amount": "1000", "method": "bank_transfer", "reference": "FAST-8472", "note": "Banka hareketinden görüldü"}
    assert owner.patch(order_url, json={"status": "repairing"}).status_code == 409
    assert outsider.post(endpoint, json=payload).status_code == 404
    assert customer.post(endpoint, json=payload).status_code == 401
    assert owner.post(endpoint, json={**payload, "method": "test_card"}).status_code == 422
    assert owner.post(endpoint, json={**payload, "reference": "   "}).status_code == 422
    assert owner.post(endpoint, json={**payload, "amount": "900"}).status_code == 409

    quote = checked(owner.post(endpoint, json=payload))
    assert quote["deposit_state"] == "paid"
    assert quote["deposit_payment"]["reference"] == payload["reference"]
    assert quote["deposit_payment"]["method"] == "bank_transfer"
    assert owner.post(endpoint, json=payload).status_code == 409

    response = customer.post(f"{public}/details", json=access)
    assert checked(response)["deposit_paid"] == quote["deposit_paid"]
    assert payload["reference"] not in response.text
    assert payload["note"] not in response.text
    checked(owner.patch(order_url, json={"status": "completed"}))
    invoice = checked(owner.post(f"{estimate_url}/invoice", json={}), 201)
    assert [payment["id"] for payment in invoice["payments"]] == [quote["deposit_payment"]["id"]]
    assert Decimal(invoice["balance_due"]) == Decimal(invoice["total_amount"]) - 1000

    payment_url = f"/api/invoices/{invoice['id']}/payments"
    paid = checked(owner.post(payment_url, json={
        "method": "bank_transfer", "amount": invoice["balance_due"], "reference": "EFT-8473",
    }), 201)
    assert paid["status"] == "paid"
    assert checked(customer.post(f"{public}/details", json=access))["service_progress"]["next_action"] == "collect_vehicle"


def test_manual_deposit_refund_requires_confirmation_and_records_a_single_refund(clients):
    owner, employee = clients
    order, estimate_url, public, customer, access = proposal(owner)
    _, token = create_invite(owner, "shop2@example.com", "advisor")
    checked(employee.post("/api/team/accept", json=token))
    deposit_data = {"amount": "1000", "method": "card_pos", "note": "POS üzerinden tahsil edildi"}
    assert employee.post(f"{estimate_url}/deposit", json=deposit_data).status_code == 403
    checked(owner.post(f"{estimate_url}/deposit", json=deposit_data))
    endpoint = f"{estimate_url}/cancel-and-refund"
    refund_data = {"reason": "İş iptal edildi", "manual_refund_confirmed": True}
    assert employee.post(endpoint, json=refund_data).status_code == 403
    assert owner.post(endpoint, json={"reason": refund_data["reason"]}).status_code == 422
    work_order_url = f"/api/work-orders/{order['id']}"
    assert checked(owner.get(work_order_url))["status"] != "cancelled"
    checked(owner.patch(work_order_url, json={"status": "completed"}))
    invoice = checked(owner.post(f"{estimate_url}/invoice", json={}), 201)

    cancelled = checked(owner.post(endpoint, json=refund_data))
    assert cancelled["status"] == "cancelled"
    assert cancelled["deposit_state"] == "refunded"
    assert Decimal(cancelled["refund"]["amount"]) == 1000
    assert cancelled["refund"]["reference"].startswith("REF-")
    assert checked(owner.post(endpoint, json=refund_data))["refund"] == cancelled["refund"]
    cancelled_invoice = checked(owner.get(f"/api/invoices/{invoice['id']}"))
    assert cancelled_invoice["status"] == "cancelled"
    assert cancelled_invoice["payments"][0]["refund"] == cancelled["refund"]
    assert "refunded" in {item["event"] for item in checked(customer.post(f"{public}/details", json=access))["service_progress"]["milestones"]}
