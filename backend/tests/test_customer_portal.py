from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

from fastapi.testclient import TestClient

from app import auth, customer_portal, customer_tracking, main, models, scheduling
from app.config import settings
from test_financial_pdf import pdf_pages
from test_speech_and_estimate_changes import checked, extra, proposal
from test_team_and_photos import create_invite, sample_image
from test_work_order_review import clients, create_order, create_vehicle  # noqa: F401


def sign_in(client, codes, email):
    login = {"email": email, "language": "tr"}
    assert client.post("/api/customer/auth/request-code", json=login).status_code == 204
    code = codes[email.casefold()]
    assert client.post("/api/customer/auth/verify", json={**login, "code": code}).json() == {"email": email.casefold()}
    return code


def test_customer_notification_filters_persist_and_are_private(clients, monkeypatch):
    owner, _ = clients
    codes = {}
    monkeypatch.setattr(auth, "_send_otp_email", lambda email, code, *_, **_kwargs: codes.update({email: code}))
    path = "/api/customer/notifications/saved-filters"
    payload = {"name": "  Okunmamış faturalar  ", "filters": {
        "search": "  FTR-123  ", "notice_type": "invoice", "read_status": "unread",
        "start": "2026-12-01", "end": "2026-12-31",
    }}
    assert owner.get(path).status_code == 401
    assert owner.post(path, json=payload).status_code == 401
    with TestClient(main.app) as customer, TestClient(main.app) as other, TestClient(main.app) as fresh:
        sign_in(customer, codes, "filter-owner@example.com")
        sign_in(other, codes, "filter-other@example.com")
        assert checked(customer.get(path)) == []
        response = customer.post(path, json={**payload, "filters": {}})
        assert response.status_code == 422
        assert customer.post(path, json={**payload, "name": "  "}).status_code == 422
        filters = payload["filters"]
        assert customer.post(path, json={**payload, "filters": {**filters, "start": "2027-01-01"}}).status_code == 422
        assert customer.post(path, json={**payload, "filters": {**filters, "notice_type": "archive"}}).status_code == 422
        response = customer.post(path, json=payload)
        assert response.headers["cache-control"] == "private, no-store"
        saved = checked(response, 201)
        assert saved == {
            "id": saved["id"], "name": "Okunmamış faturalar", "filters": {**filters, "search": "FTR-123"},
            "is_default": False,
        }
        assert customer.post(path, json={**payload, "name": "okunmamış faturalar"}).status_code == 409
        assert customer.post(path, json={**payload, "name": "OKUNMAMIŞ FATURALAR"}).status_code == 409
        fresh.cookies.set(customer_portal.COOKIE_NAME, customer.cookies.get(customer_portal.COOKIE_NAME))
        response = fresh.get(path)
        assert response.headers["cache-control"] == "private, no-store"
        assert checked(response) == [saved]
        assert checked(other.get(path)) == []
        other_saved = checked(other.post(path, json={"name": payload["name"], "filters": {"notice_type": "service"}}), 201)
        assert other_saved["id"] != saved["id"]
        assert checked(other.get(path)) == [other_saved]
        assert checked(fresh.get(path)) == [saved]

        endpoint = f"{path}/{saved['id']}"
        updated_payload = {"name": "  Yeni servis kayıtları  ", "filters": {
            "search": " SE-123 ", "notice_type": "service", "read_status": "read", "start": None, "end": "2026-12-31",
        }}
        assert owner.put(endpoint, json=updated_payload).status_code == 401
        assert other.put(endpoint, json=updated_payload).status_code == 404
        assert customer.put(endpoint, json={**updated_payload, "filters": {}}).status_code == 422
        conflicting = checked(customer.post(path, json={"name": updated_payload["name"], "filters": {"notice_type": "payment"}}), 201)
        assert customer.put(endpoint, json=updated_payload).status_code == 409
        assert {item["id"]: item for item in checked(fresh.get(path))} == {conflicting["id"]: conflicting, saved["id"]: saved}

        updated_payload["name"] = "  Servis geçmişi  "
        response = customer.put(endpoint, json=updated_payload)
        assert response.headers["cache-control"] == "private, no-store"
        updated = checked(response)
        assert updated == {
            "id": saved["id"], "name": "Servis geçmişi",
            "filters": {**updated_payload["filters"], "search": "SE-123"},
            "is_default": False,
        }
        assert checked(customer.put(endpoint, json=updated_payload)) == updated
        assert {item["id"]: item for item in checked(fresh.get(path))} == {conflicting["id"]: conflicting, updated["id"]: updated}
        assert checked(other.get(path)) == [other_saved]

        def defaults(client):
            return [item["id"] for item in checked(client.get(path)) if item["is_default"]]

        default_endpoint = endpoint + "/default"
        select_default = {"is_default": True}
        assert owner.put(default_endpoint, json=select_default).status_code == 401
        assert other.put(default_endpoint, json=select_default).status_code == 404
        assert defaults(fresh) == []
        assert customer.put(default_endpoint, json=select_default).status_code == 204
        assert customer.put(default_endpoint, json=select_default).status_code == 204
        assert defaults(fresh) == [saved["id"]]
        assert defaults(other) == []

        assert checked(customer.put(endpoint, json=updated_payload))["is_default"] is True
        conflict_default = f"{path}/{conflicting['id']}/default"
        assert customer.put(conflict_default, json=select_default).status_code == 204
        assert defaults(fresh) == [conflicting["id"]]
        assert customer.put(default_endpoint, json={"is_default": False}).status_code == 204
        assert defaults(fresh) == [conflicting["id"]]
        assert customer.put(conflict_default, json={"is_default": False}).status_code == 204
        assert defaults(fresh) == []

        assert customer.put(default_endpoint, json=select_default).status_code == 204
        assert owner.delete(endpoint).status_code == 401
        assert other.delete(endpoint).status_code == 404
        assert defaults(fresh) == [saved["id"]]
        assert customer.delete(endpoint).status_code == 204
        assert customer.delete(endpoint).status_code == 404
        assert checked(fresh.get(path)) == [conflicting]
        assert defaults(fresh) == []
        assert checked(other.get(path)) == [other_saved]
        assert customer.delete(f"{path}/{conflicting['id']}").status_code == 204
        assert checked(fresh.get(path)) == []


def test_customer_session_and_saved_links_are_separate_from_workshop_access(clients, monkeypatch):
    owner, other_workshop = clients
    codes = {}

    def capture_code(email, code, language, *, purpose):
        assert purpose == auth.CUSTOMER_LOGIN_CODE
        codes[email] = code

    monkeypatch.setattr(auth, "_send_otp_email", capture_code)
    monkeypatch.setattr(settings, "local_auth_enabled", True)
    order = create_order(owner, create_vehicle(owner, "PORTAL-01"), "P0299", diagnosis="İç servis kaydı")
    plan = checked(owner.put(f"/api/work-orders/{order['id']}/customer-progress", json={
        "expected_delivery_on": str(scheduling.workshop_today() + timedelta(days=2)),
        "expected_delivery_time": "16:30", "delivery_delay_reason": "Parça teslimatı gecikti",
        "customer_update_note": "Servis paylaşımı", "version": None,
    }))
    tracking_url = checked(owner.get(f"/api/work-orders/{order['id']}/delivery-share"))["tracking_url"]
    tracking = {
        "kind": "tracking", "resource_id": order["id"],
        "token": parse_qs(urlsplit(tracking_url).fragment)["token"][0],
    }
    unrelated = create_order(other_workshop, create_vehicle(other_workshop, "PRIVATE-01"), "P0300")
    assert owner.get("/api/customer/links").status_code == 401

    with TestClient(main.app) as customer, TestClient(main.app) as other_customer:
        assert customer.post("/api/customer/links", json=tracking).status_code == 401
        code = sign_in(customer, codes, "Shop1@example.com")
        assert customer.post("/api/customer/auth/verify", json={"email": "shop1@example.com", "code": code}).status_code == 400
        assert customer.post("/api/customer/auth/request-code", json={"email": "shop1@example.com"}).status_code == 429
        assert customer.get("/api/auth/me").status_code == 401
        assert customer.get("/api/work-orders").status_code == 401
        assert customer.post("/api/customer/links", json={**tracking, "resource_id": unrelated["id"]}).status_code == 404
        response = customer.post("/api/customer/links", json=tracking)
        assert response.headers["cache-control"] == "private, no-store"
        assert tracking["token"] not in response.text
        assert "İç servis kaydı" not in response.text
        saved = checked(response)
        assert saved["vehicle_code"] == "PORTAL-01"
        assert checked(customer.post("/api/customer/links", json=tracking))["id"] == saved["id"]
        assert checked(customer.get("/api/customer/links")) == [saved]
        with main.SessionLocal() as db:
            stored = db.get(models.CustomerSavedLink, UUID(saved["id"]))
            assert tracking["token"].encode() not in stored.encrypted_token

        path = f"/api/customer/links/{saved['id']}"
        sign_in(other_customer, codes, "other@example.com")
        assert checked(other_customer.get("/api/customer/links")) == []
        assert other_customer.get(f"{path}/open").status_code == 404
        assert other_customer.delete(path).status_code == 404
        opened = checked(customer.get(f"{path}/open"))["path"]
        assert opened == urlsplit(tracking_url).path + "#" + urlsplit(tracking_url).fragment
        progress = checked(customer.post(f"/api/public{urlsplit(opened).path}/details", json={"token": tracking["token"]}))
        assert progress["service_progress"]["note"] == plan["customer_update_note"]

        monkeypatch.setattr(customer_tracking, "LINK_MAX_AGE", -1)
        [expired] = checked(customer.get("/api/customer/links"))
        assert expired["id"] == saved["id"] and not expired["available"] and expired["vehicle_code"] is None
        assert customer.get(f"{path}/open").status_code == 404
        assert customer.delete(path).status_code == 204
        token = customer.cookies.get(customer_portal.COOKIE_NAME)
        assert customer.post("/api/customer/auth/logout").status_code == 204
        assert customer.get("/api/customer/auth/me").status_code == 401
        assert customer.get("/api/customer/links", headers={"Cookie": f"{customer_portal.COOKIE_NAME}={token}"}).status_code == 401

    assert owner.get("/api/auth/me").status_code == 200


def test_customer_must_update_saved_offer_link_after_workshop_reissues_it(clients, monkeypatch):
    owner, _ = clients
    codes = {}
    monkeypatch.setattr(auth, "_send_otp_email", lambda email, code, *_, **_kwargs: codes.update({email: code}))
    _, estimate_url, public, original_customer, access = proposal(owner)
    offer = {"kind": "estimate", "resource_id": estimate_url.rsplit("/", 1)[-1], **access}

    with TestClient(main.app) as customer:
        sign_in(customer, codes, "driver@example.com")
        saved = checked(customer.post("/api/customer/links", json=offer))
        path = f"/api/customer/links/{saved['id']}/open"
        assert checked(customer.get(path))["path"].endswith(f"#token={access['token']}")
        sent = checked(owner.post(f"{estimate_url}/send"))
        new_token = parse_qs(urlsplit(sent["approval_url"]).fragment)["token"][0]
        assert customer.get(path).status_code == 404
        assert original_customer.post(f"{public}/details", json=access).status_code == 404
        updated = checked(customer.post("/api/customer/links", json={**offer, "token": new_token}))
        assert updated["id"] == saved["id"] and updated["available"]
        assert checked(customer.get(path))["path"].endswith(f"#token={new_token}")


def test_verified_customer_sees_only_assigned_visits_and_shared_estimates(clients, monkeypatch):
    owner, other_workshop = clients
    codes = {}
    monkeypatch.setattr(auth, "_send_otp_email", lambda email, code, *_, **_kwargs: codes.update({email: code}))
    vehicle = create_vehicle(owner, "PORTAL-SHARED")
    previous = create_order(owner, vehicle, "P0299", customer_email="previous@example.com")
    visit = create_order(owner, vehicle, "P0299", customer_email=" Driver@EXAMPLE.COM ", diagnosis="İç teknik not")
    extra_visit = create_order(other_workshop, create_vehicle(other_workshop, "PORTAL-SECOND"), "P0300",
                               customer_email="driver@example.com")
    unlinked = create_order(owner, vehicle, "P0299")
    assert "customer_email" not in visit
    email_path = f"/api/work-orders/{visit['id']}/customer-email"
    assert checked(owner.get(email_path)) == {"customer_email": "driver@example.com"}
    assert other_workshop.get(email_path).status_code == 404

    def make_estimate(order):
        return checked(owner.post(f"/api/work-orders/{order['id']}/estimates", json={
            "valid_until": str(scheduling.workshop_today() + timedelta(days=5)),
            "deposit_mode": "fixed", "deposit_value": "300",
            "line_items": [{"item_type": "labor", "description": "İşçilik", "quantity": 1, "unit_price": 1000}],
        }), 201)

    sent = make_estimate(visit)
    draft = make_estimate(visit)
    public_estimate = f"/api/public/estimates/{sent['id']}"
    public_visit = f"/api/public/service-tracking/{visit['id']}"
    checked(owner.post(f"/api/estimates/{sent['id']}/send"))
    with TestClient(main.app) as driver, TestClient(main.app) as other, TestClient(main.app) as anonymous:
        sign_in(driver, codes, "driver@example.com")
        sign_in(other, codes, "previous@example.com")
        assert anonymous.get("/api/customer/vehicles").status_code == 401
        assert anonymous.post(f"{public_visit}/details", json={}).status_code == 401
        rows = checked(driver.get("/api/customer/vehicles"))
        assert {row["code"] for row in rows} == {"PORTAL-SHARED", "PORTAL-SECOND"}
        shared = next(row for row in rows if row["id"] == vehicle)
        assert [entry["id"] for entry in shared["visits"]] == [visit["id"]]
        assert [offer["id"] for offer in shared["estimates"]] == [sent["id"]]
        assert shared["estimates"][0]["can_respond"]
        assert checked(other.get("/api/customer/vehicles"))[0]["visits"][0]["id"] == previous["id"]
        assert "İç teknik not" not in driver.post(f"{public_visit}/details", json={}).text
        assert other.post(f"{public_visit}/details", json={}).status_code == 404
        for order_id in (unlinked["id"], previous["id"]):
            assert driver.post(f"/api/public/service-tracking/{order_id}/details", json={}).status_code == 404
        assert driver.post(f"/api/public/estimates/{draft['id']}/details", json={}).status_code == 404
        assert other.post(f"{public_estimate}/decision", json={"decision": "approved"}).status_code == 404
        assert checked(driver.post(f"{public_estimate}/decision", json={"decision": "approved"}))["status"] == "approved"
        owner_estimates = checked(owner.get("/api/estimates"))
        approved = next(item for item in owner_estimates if item["id"] == sent["id"])
        assert approved["status"] == "approved" and approved["responded_at"]
        assert other.post(f"{public_estimate}/photos", json={}).status_code == 404
        assert driver.get(email_path).status_code == 401

        payment = checked(driver.post(f"{public_estimate}/payment/start", json={"stage": "deposit"}), 201)
        challenge = parse_qs(urlsplit(payment["redirect_url"]).fragment)["token"][0]
        verify = f"{public_estimate}/payment/{payment['challenge_id']}/verify"
        payload = {"challenge_token": challenge, "code": settings.test_3d_secure_code}
        assert other.post(verify, json=payload).status_code == 404
        assert checked(driver.post(verify, json=payload))["redirect_url"] == f"/estimate-approval/{sent['id']}"

        order_path = f"/api/work-orders/{visit['id']}"
        checked(owner.patch(order_path, json={"status": "completed"}))
        invoice = checked(owner.post(f"/api/estimates/{sent['id']}/invoice", json={}), 201)
        checked(owner.post(f"/api/invoices/{invoice['id']}/payments", json={"method": "cash", "amount": invoice["balance_due"]}), 201)
        photo_path = f"{order_path}/photos"
        private, shared = [checked(owner.post(photo_path, data={"stage": stage},
            files={"image": ("photo.jpg", sample_image(), "image/jpeg")}), 201) for stage in ("before", "after")]
        assert owner.patch(f"{photo_path}/{shared['id']}", json={"shared_with_customer": True}).status_code == 204
        checked(owner.post(f"{order_path}/deliver", json={"service_summary": "Yağ değiştirildi"}))
        assert driver.post(f"{public_visit}/photos/{private['id']}", json={}).status_code == 404
        assert driver.post(f"{public_visit}/photos/{shared['id']}", json={}).status_code == 200
        assert other.post(f"{public_visit}/photos/{shared['id']}", json={}).status_code == 404
        assert driver.post(f"{public_visit}/handover/pdf", json={}).content.startswith(b"%PDF")
        assert other.post(f"{public_visit}/handover/pdf", json={}).status_code == 404

        # Correcting the intake address changes live access without changing unrelated visits.
        changed = {"customer_email": "previous@example.com", "previous_email": "driver@example.com"}
        assert checked(owner.patch(email_path, json=changed))["customer_email"] == "previous@example.com"
        assert owner.patch(email_path, json={**changed, "customer_email": None}).status_code == 409
        assert driver.post(f"{public_visit}/details", json={}).status_code == 404
        assert driver.post(f"{public_estimate}/details", json={}).status_code == 404
        assert checked(other.post(f"{public_estimate}/details", json={}))["status"] == "converted"
        assert checked(driver.get("/api/customer/vehicles"))[0]["visits"][0]["id"] == extra_visit["id"]


def test_customer_can_reject_and_closed_estimates_cannot_be_answered(clients, monkeypatch):
    owner, other_workshop = clients
    codes = {}
    monkeypatch.setattr(auth, "_send_otp_email", lambda email, code, *_, **_kwargs: codes.update({email: code}))
    email = "driver@example.com"
    vehicle = create_vehicle(owner, "PORTAL-DECISIONS")

    def send_estimate():
        order = create_order(owner, vehicle, "P0299", customer_email=email)
        created = checked(owner.post(f"/api/work-orders/{order['id']}/estimates", json={
            "valid_until": str(scheduling.workshop_today() + timedelta(days=5)),
            "line_items": [{"item_type": "labor", "description": "İşçilik", "quantity": 1, "unit_price": 500}],
        }), 201)
        checked(owner.post(f"/api/estimates/{created['id']}/send"))
        return order["id"], created["id"]

    _, rejected_id = send_estimate()
    _, expired_id = send_estimate()
    cancelled_order, cancelled_id = send_estimate()
    delivered_order, delivered_id = send_estimate()
    checked(owner.patch(f"/api/work-orders/{cancelled_order}", json={"status": "cancelled"}))
    with main.SessionLocal() as db:
        now = datetime.now(timezone.utc)
        db.get(models.Estimate, UUID(expired_id)).approval_expires_at = now - timedelta(days=1)
        db.get(models.WorkOrder, UUID(delivered_order)).delivered_at = now
        db.commit()

    payload = {"decision": "rejected", "note": "  Daha sonra yaptıracağım.  "}
    path = f"/api/public/estimates/{rejected_id}/decision"
    with TestClient(main.app) as driver, TestClient(main.app) as anonymous:
        assert anonymous.post(path, json=payload).status_code == 401
        sign_in(driver, codes, email)
        rejected = checked(driver.post(path, json=payload))
        assert rejected["status"] == "rejected" and rejected["responded_at"]
        assert rejected["response_note"] == "Daha sonra yaptıracağım."
        assert checked(driver.post(path, json={"decision": "rejected", "note": "Yeni not"})) == rejected
        assert driver.post(path, json={"decision": "approved"}).status_code == 409
        for estimate_id, status_code in ((expired_id, 410), (cancelled_id, 409), (delivered_id, 409)):
            assert driver.post(f"/api/public/estimates/{estimate_id}/decision", json=payload).status_code == status_code
        [entry] = checked(driver.get("/api/customer/vehicles"))
        assert not any(offer["can_respond"] for offer in entry["estimates"])

    manager_view = next(item for item in checked(owner.get("/api/estimates")) if item["id"] == rejected_id)
    for field in ("status", "responded_at", "response_note"):
        assert manager_view[field] == rejected[field]
    assert checked(other_workshop.get("/api/estimates")) == []


def test_estimate_decisions_notify_only_the_estimate_team_and_reads_are_per_account(clients, monkeypatch):
    owner, teammate = clients
    notices_path = "/api/estimate-decision-notifications"
    codes = {}
    monkeypatch.setattr(auth, "_send_otp_email", lambda email, code, *_, **_kwargs: codes.update({email: code}))
    email = "notification-driver@example.com"
    vehicle = create_vehicle(owner, "NOTICE-ESTIMATE")
    _, invite = create_invite(owner, "shop2@example.com", "mechanic")
    checked(teammate.post("/api/team/accept", json=invite))
    [member] = checked(owner.get("/api/team/members"))
    assert teammate.get(notices_path).status_code == 403

    offers = []
    with TestClient(main.app) as customer:
        sign_in(customer, codes, email)
        assert customer.get(notices_path).status_code == 401
        for decision in ("approved", "rejected"):
            order = create_order(owner, vehicle, "P0299", customer_email=email)
            offer = checked(owner.post(f"/api/work-orders/{order['id']}/estimates", json={
                "valid_until": str(scheduling.workshop_today() + timedelta(days=5)),
                "line_items": [{"item_type": "labor", "description": "Bakım", "quantity": 1, "unit_price": 500}],
            }), 201)
            checked(owner.post(f"/api/estimates/{offer['id']}/send"))
            path = f"/api/public/estimates/{offer['id']}/decision"
            reply = checked(customer.post(path, json={"decision": decision}))
            replay = checked(customer.post(path, json={"decision": decision}))
            assert replay["status"] == reply["status"] == decision
            assert replay["responded_at"] == reply["responded_at"]
            offers.append((offer, reply))

    result = owner.get(notices_path)
    assert result.headers["cache-control"] == "private, no-store"
    notifications = checked(result)
    assert [notice["decision"] for notice in notifications] == ["rejected", "approved"]
    for notice, (offer, reply) in zip(notifications, reversed(offers), strict=True):
        assert notice["estimate_id"] == offer["id"]
        assert notice["estimate_number"] == offer["estimate_number"]
        assert notice["created_at"] == reply["responded_at"]

    read_path = f"{notices_path}/{notifications[0]['id']}/read"
    assert teammate.patch(read_path).status_code == 403
    assert owner.patch(read_path).status_code == 204
    assert owner.patch(read_path).status_code == 204
    assert checked(owner.get(notices_path)) == notifications[1:]

    assert owner.patch(f"/api/team/members/{member['id']}", json={"role": "advisor"}).status_code == 204
    assert checked(teammate.get(notices_path)) == notifications
    assert teammate.patch(read_path).status_code == 204
    assert checked(teammate.get(notices_path)) == notifications[1:]
    assert owner.delete(f"/api/team/members/{member['id']}").status_code == 204
    assert checked(teammate.get(notices_path)) == []
    assert teammate.patch(read_path).status_code == 404


def test_shared_estimate_notifies_only_intake_customer_and_read_survives_link_renewal(clients, monkeypatch):
    owner, _ = clients
    codes = {}
    monkeypatch.setattr(auth, "_send_otp_email", lambda email, code, *_, **_kwargs: codes.update({email: code}))
    recipient, other_email = "offer-driver@example.com", "other-driver@example.com"
    vehicle = create_vehicle(owner, "PORTAL-OFFER-NOTICE")
    order = create_order(owner, vehicle, "P0299", customer_email=recipient)
    create_order(owner, vehicle, "P0300", customer_email=other_email)
    offer = checked(owner.post(f"/api/work-orders/{order['id']}/estimates", json={
        "valid_until": str(scheduling.workshop_today() + timedelta(days=5)),
        "line_items": [{"item_type": "labor", "description": "Bakım", "quantity": 1, "unit_price": 500}],
    }), 201)
    list_path = "/api/customer/estimate-notifications"
    read_path = f"{list_path}/{offer['id']}/read"
    send_path = f"/api/estimates/{offer['id']}/send"
    public = f"/api/public/estimates/{offer['id']}"
    assert owner.get(list_path).status_code == 401

    with TestClient(main.app) as recipient_client, TestClient(main.app) as other, TestClient(main.app) as fresh_session:
        sign_in(other, codes, other_email)
        assert checked(other.get(list_path)) == []
        assert recipient_client.get(list_path).status_code == 401
        assert recipient_client.patch(read_path).status_code == 401

        checked(owner.post(send_path))
        sign_in(recipient_client, codes, recipient)
        result = recipient_client.get(list_path)
        assert result.headers["cache-control"] == "private, no-store"
        [notice] = checked(result)
        assert notice["estimate_id"] == offer["id"] and notice["estimate_number"] == offer["estimate_number"]
        assert recipient not in result.text and "token" not in result.text
        assert checked(other.get(list_path)) == []
        assert other.patch(read_path).status_code == 404
        assert other.post(f"{public}/details", json={}).status_code == 404
        assert checked(recipient_client.post(f"{public}/details", json={}))["id"] == offer["id"]
        checked(owner.post(send_path))
        assert checked(recipient_client.get(list_path)) == [notice]

        assert recipient_client.patch(read_path).status_code == 204
        assert recipient_client.patch(read_path).status_code == 204
        fresh_session.cookies.set(customer_portal.COOKIE_NAME, recipient_client.cookies.get(customer_portal.COOKIE_NAME))
        assert checked(fresh_session.get(list_path)) == []
        [read_notice] = checked(fresh_session.get(f"{list_path}?include_read=true"))
        assert read_notice["read_at"] and read_notice["shared_at"] == notice["shared_at"]
        checked(owner.post(send_path))
        assert checked(fresh_session.get(list_path)) == []

        assert checked(recipient_client.post(f"{public}/decision", json={"decision": "rejected"}))["status"] == "rejected"
        checked(owner.post(send_path))
        [resent] = checked(fresh_session.get(list_path))
        assert resent["estimate_id"] == notice["estimate_id"]
        assert resent["shared_at"] > notice["shared_at"]
        [archived] = checked(fresh_session.get("/api/customer/archived-notifications"))
        assert archived["estimate_id"] == offer["id"]
        assert archived["kind"] == "estimate" and archived["read_at"] == read_notice["read_at"]
        assert checked(other.get("/api/customer/archived-notifications")) == []

        email_path = f"/api/work-orders/{order['id']}/customer-email"
        checked(owner.patch(email_path, json={"customer_email": other_email, "previous_email": recipient}))
        assert checked(recipient_client.get(list_path)) == []
        assert checked(recipient_client.get("/api/customer/archived-notifications")) == []
        assert recipient_client.patch(read_path).status_code == 404
        assert checked(other.get(list_path)) == []
        checked(owner.post(send_path))
        assert checked(other.get(list_path))[0]["estimate_id"] == offer["id"]
        assert checked(other.post(f"{public}/decision", json={"decision": "approved"}))["status"] == "approved"
        assert checked(other.get(list_path)) == []
        checked(owner.post(send_path))
        assert checked(other.get(list_path)) == []


def test_customer_invoice_status_balance_and_pdf_follow_the_intake_account(clients, monkeypatch):
    owner, outsider = clients
    with main.SessionLocal() as db:
        connection = db.connection()
        connection.exec_driver_sql("PRAGMA foreign_keys=ON")
    codes = {}
    monkeypatch.setattr(auth, "_send_otp_email", lambda email, code, *_, **_kwargs: codes.update({email: code}))
    vehicle = create_vehicle(owner, "PORTAL-INVOICES")
    order, previous, unlinked = [create_order(owner, vehicle, "P0299", customer_email=email)
                                 for email in ("driver@example.com", "previous@example.com", None)]
    due = str(scheduling.workshop_today() + timedelta(days=5))
    line = {"item_type": "labor", "description": "Fren sistemi kontrolü", "quantity": 1, "unit_price": 1000, "tax_rate": 20}
    direct_path = f"/api/work-orders/{previous['id']}/invoice"
    direct = checked(owner.post(direct_path, json={"line_items": [line]}), 201)
    assert owner.post(direct_path, json={"line_items": [line]}).status_code == 409
    without_recipient = checked(owner.post(f"/api/work-orders/{unlinked['id']}/invoice", json={"line_items": [line]}), 201)
    with main.SessionLocal() as db:
        assert db.get(models.CustomerInvoiceNotification, UUID(without_recipient["id"])) is None
    quote = checked(owner.post(f"/api/work-orders/{order['id']}/estimates", json={
        "valid_until": due, "deposit_mode": "fixed", "deposit_value": 300, "line_items": [line],
    }), 201)
    estimate_path = f"/api/estimates/{quote['id']}"
    checked(owner.post(f"{estimate_path}/send"))

    with TestClient(main.app) as driver, TestClient(main.app) as previous_driver, TestClient(main.app) as anonymous:
        sign_in(driver, codes, "driver@example.com")
        sign_in(previous_driver, codes, "previous@example.com")
        assert checked(driver.get("/api/customer/vehicles"))[0]["invoices"] == []
        notices_path = "/api/customer/invoice-notifications"
        assert checked(driver.get(notices_path)) == []
        [direct_notice] = checked(previous_driver.get(notices_path))
        assert direct_notice["invoice_id"] == direct["id"]
        assert anonymous.get(notices_path).status_code == 401
        assert owner.get(notices_path).status_code == 401
        checked(driver.post(f"/api/public/estimates/{quote['id']}/decision", json={"decision": "approved"}))
        checked(owner.post(f"{estimate_path}/deposit", json={
            "method": "bank_transfer", "amount": 300, "reference": "PRIVATE-FAST-REF", "note": "İşletme içi tahsilat notu",
        }))
        invoice = checked(owner.post(f"{estimate_path}/invoice", json={"due_date": due}), 201)
        details_path = f"/api/customer/invoices/{invoice['id']}"
        path = f"{details_path}/pdf"
        read_path = f"{notices_path}/{invoice['id']}/read"
        payment = f"/api/invoices/{invoice['id']}/payments"
        [row] = checked(driver.get("/api/customer/vehicles"))[0]["invoices"]
        assert set(row) == {"id", "number", "status", "total", "paid", "balance_due", "currency", "issued_at", "due_date"}
        assert (row["id"], row["status"], row["total"], row["paid"], row["balance_due"], row["due_date"]) == (
            invoice["id"], "partially_paid", "1200.00", "300.00", "900.00", due,
        )
        [other] = checked(previous_driver.get("/api/customer/vehicles"))[0]["invoices"]
        assert other["id"] != row["id"] and other["status"] == "issued"
        assert anonymous.get(path).status_code == 401
        assert outsider.get(path).status_code == 401
        assert previous_driver.get(path).status_code == 404
        assert driver.get(f"/api/customer/invoices/{other['id']}/pdf").status_code == 404
        assert driver.get(f"/api/invoices/{invoice['id']}/pdf").status_code == 401
        assert previous_driver.get(details_path).status_code == 404
        assert previous_driver.patch(read_path).status_code == 404
        assert anonymous.get(details_path).status_code == 401
        notice_response = driver.get(notices_path)
        assert notice_response.headers["cache-control"] == "private, no-store"
        [notice] = checked(notice_response)
        assert notice["invoice_id"] == invoice["id"] and notice["invoice_number"] == invoice["invoice_number"]
        assert "driver@example.com" not in notice_response.text
        detail_response = driver.get(details_path)
        assert detail_response.headers["cache-control"] == "private, no-store"
        details = checked(detail_response)
        assert (details["id"], details["number"], details["balance_due"], details["vehicle_code"]) == (
            invoice["id"], invoice["invoice_number"], "900.00", "PORTAL-INVOICES",
        )
        assert details["line_items"][0]["description"] == "Fren sistemi kontrolü"
        assert details["line_items"][0]["tax_rate"] == "20.00"
        assert details["tax_breakdown"][0]["tax_amount"] == "200.00"
        assert "notes" not in details and "payments" not in details
        assert "inventory_part_id" not in details["line_items"][0]
        assert driver.patch(read_path).status_code == 204
        assert driver.patch(read_path).status_code == 204
        assert checked(driver.get(notices_path)) == []
        assert checked(previous_driver.get(notices_path)) == [direct_notice]

        document = " ".join(" ".join(pdf_pages(driver.get(path), invoice["invoice_number"])).split())
        assert all(value in document for value in ("Fren sistemi kontrolü", "KDV dökümü", "1.200,00", "Tahsil edilen 300,00", "Kalan bakiye 900,00"))
        assert "PRIVATE-FAST-REF" not in document and "İşletme içi tahsilat notu" not in document
        checked(owner.post(payment, json={"method": "cash", "amount": 900}), 201)
        [paid] = checked(driver.get("/api/customer/vehicles"))[0]["invoices"]
        assert (paid["status"], paid["paid"], paid["balance_due"]) == ("paid", "1200.00", "0.00")
        assert checked(driver.get(details_path))["balance_due"] == "0.00"
        latest = " ".join(" ".join(pdf_pages(driver.get(path + "?language=en"), invoice["invoice_number"])).split())
        assert "Amount paid 1,200.00" in latest and "Balance due 0.00" in latest

        checked(owner.patch(f"/api/work-orders/{order['id']}/customer-email", json={
            "previous_email": "driver@example.com", "customer_email": None,
        }))
        assert checked(driver.get("/api/customer/vehicles")) == []
        assert driver.get(path).status_code == 404
        assert driver.get(details_path).status_code == 404
        assert driver.patch(read_path).status_code == 404


def test_invoice_payment_notices_preserve_each_payment_and_verify_current_customer(clients, monkeypatch):
    owner, _ = clients
    codes = {}
    monkeypatch.setattr(auth, "_send_otp_email", lambda email, code, *_, **_kwargs: codes.update({email: code}))
    vehicle = create_vehicle(owner, "PORTAL-PAYMENT-NOTICE")
    order = create_order(owner, vehicle, "P0299", customer_email="driver@example.com")
    line = {"item_type": "labor", "description": "Fren kontrolü", "quantity": 1, "unit_price": 1000, "tax_rate": 20}
    invoice = checked(owner.post(f"/api/work-orders/{order['id']}/invoice", json={"line_items": [line]}), 201)
    no_email = create_order(owner, vehicle, "P0299")
    unlinked = checked(owner.post(f"/api/work-orders/{no_email['id']}/invoice", json={"line_items": [line]}), 201)
    paid_unlinked = checked(owner.post(f"/api/invoices/{unlinked['id']}/payments", json={"method": "cash", "amount": 100}), 201)
    with main.SessionLocal() as db:
        assert db.get(models.CustomerInvoicePaymentNotification, UUID(paid_unlinked["payments"][0]["id"])) is None

    inbox = "/api/customer/invoice-payment-notifications"
    payment_path = f"/api/invoices/{invoice['id']}/payments"
    assert owner.get(inbox).status_code == 401
    with TestClient(main.app) as driver, TestClient(main.app) as other:
        sign_in(driver, codes, "driver@example.com")
        sign_in(other, codes, "other@example.com")
        assert checked(driver.get(inbox)) == []
        assert owner.post(payment_path, json={"method": "cash", "amount": 1201}).status_code == 409
        assert checked(driver.get(inbox)) == []
        checked(owner.post(payment_path, json={"method": "bank_transfer", "amount": 300, "reference": "PRIVATE-REF"}), 201)
        checked(owner.post(payment_path, json={"method": "cash", "amount": 900, "notes": "İç tahsilat notu"}), 201)
        response = driver.get(inbox)
        assert response.headers["cache-control"] == "private, no-store"
        final, partial = checked(response)
        assert [(item["amount"], item["balance_due"]) for item in (final, partial)] == [("900.00", "0.00"), ("300.00", "900.00")]
        assert all(item["invoice_id"] == invoice["id"] and item["invoice_number"] == invoice["invoice_number"] for item in (final, partial))
        assert "PRIVATE-REF" not in response.text and "İç tahsilat notu" not in response.text
        assert checked(other.get(inbox)) == []
        read_path = f"{inbox}/{final['payment_id']}/read"
        assert other.patch(read_path).status_code == 404
        assert driver.patch(read_path).status_code == 204
        assert driver.patch(read_path).status_code == 204
        assert checked(driver.get(inbox)) == [partial]
        history = checked(driver.get(f"{inbox}?include_read=true"))
        assert history[0]["payment_id"] == final["payment_id"] and history[0]["read_at"]
        assert history[1] == partial and history[1]["read_at"] is None
        assert checked(driver.get(f"/api/customer/invoices/{invoice['id']}"))["balance_due"] == "0.00"

        checked(owner.patch(f"/api/work-orders/{order['id']}/customer-email", json={
            "previous_email": "driver@example.com", "customer_email": "other@example.com",
        }))
        assert checked(driver.get(inbox)) == checked(other.get(inbox)) == []
        assert driver.patch(f"{inbox}/{partial['payment_id']}/read").status_code == 404
        assert other.patch(f"{inbox}/{partial['payment_id']}/read").status_code == 404


def test_service_status_notices_follow_the_linked_customer_and_open_their_visit(clients, monkeypatch):
    owner, _ = clients
    codes = {}
    monkeypatch.setattr(auth, "_send_otp_email", lambda email, code, *_, **_kwargs: codes.update({email: code}))
    vehicle = create_vehicle(owner, "PORTAL-SERVICE-NOTICE")
    order = create_order(owner, vehicle, "P0299", customer_email="driver@example.com")
    unlinked = create_order(owner, vehicle, "P0299")
    path = f"/api/work-orders/{order['id']}"
    tracking = f"/api/public/service-tracking/{order['id']}/details"
    inbox = "/api/customer/service-status-notifications"
    assert owner.get(inbox).status_code == 401

    with TestClient(main.app) as driver, TestClient(main.app) as other:
        sign_in(driver, codes, "driver@example.com")
        sign_in(other, codes, "other@example.com")
        assert checked(driver.get(inbox)) == []
        checked(owner.patch(f"/api/work-orders/{unlinked['id']}", json={"status": "inspection"}))
        checked(owner.patch(path, json={"diagnosis": "Teknik not"}))
        assert checked(driver.get(inbox)) == []
        for status in ("inspection", "inspection", "repairing"):
            checked(owner.patch(path, json={"status": status}))
        response = driver.get(inbox)
        assert response.headers["cache-control"] == "private, no-store"
        repairing, inspection = checked(response)
        assert [n["status"] for n in (repairing, inspection)] == ["repairing", "inspection"]
        visit = checked(driver.get("/api/customer/vehicles"))[0]["visits"][0]
        assert all(n["work_order_id"] == visit["id"] and n["reference"] == visit["reference"]
                   for n in (repairing, inspection))
        assert "Teknik not" not in response.text
        assert checked(driver.post(tracking, json={}))["service_progress"]["status"] == "repairing"
        assert other.post(tracking, json={}).status_code == 404
        assert checked(other.get(inbox)) == []
        read_path = f"{inbox}/{repairing['id']}/read"
        assert other.patch(read_path).status_code == 404
        assert driver.patch(read_path).status_code == driver.patch(read_path).status_code == 204
        assert checked(driver.get(inbox)) == [inspection]

        checked(owner.patch(f"{path}/customer-email", json={
            "previous_email": "driver@example.com", "customer_email": "other@example.com",
        }))
        assert checked(driver.get(inbox)) == checked(other.get(inbox)) == []
        assert driver.patch(f"{inbox}/{inspection['id']}/read").status_code == 404
        assert driver.post(tracking, json={}).status_code == 404
        checked(owner.patch(path, json={"status": "cancelled"}))
        [cancelled] = checked(other.get(inbox))
        assert cancelled["status"] == "cancelled"
        assert checked(other.post(tracking, json={}))["service_progress"]["status"] == "cancelled"


def test_automatic_service_status_changes_notify_for_parts_and_handover(clients, monkeypatch):
    owner, _ = clients
    codes = {}
    monkeypatch.setattr(auth, "_send_otp_email", lambda email, code, *_, **_kwargs: codes.update({email: code}))
    order = create_order(owner, create_vehicle(owner, "PORTAL-SERVICE-AUTO"), "P0299",
                         customer_email="driver@example.com")
    path = f"/api/work-orders/{order['id']}"
    timer = f"{path}/repair-timer"
    part = checked(owner.post("/api/inventory/parts", json={"sku": "NOTICE-PART", "name": "Filtre", "unit": "adet"}), 201)
    purchase = checked(owner.post(f"{path}/part-orders", json={
        "part_id": part["id"], "quantity": 1, "expected_on": str(scheduling.workshop_today()), "supplier": "Tedarikçi",
    }), 201)
    checked(owner.post(timer, json={"action": "start", "revision": 0}))
    checked(owner.post(timer, json={"action": "pause", "revision": 1, "reason": "parts"}))
    assert owner.post(timer, json={"action": "finish", "revision": 2}).status_code == 409
    checked(owner.patch(f"{path}/part-orders/{purchase['id']}", json={"status": "received"}))
    checked(owner.post(timer, json={"action": "resume", "revision": 2}))
    checked(owner.post(timer, json={"action": "finish", "revision": 3}))
    invoice = checked(owner.post(f"{path}/invoice", json={"line_items": [
        {"item_type": "labor", "description": "İşçilik", "quantity": 1, "unit_price": 1000},
    ]}), 201)
    assert owner.post(f"{path}/deliver").status_code == 409
    checked(owner.post(f"/api/invoices/{invoice['id']}/payments", json={"method": "cash", "amount": invoice["balance_due"]}), 201)
    checked(owner.post(f"{path}/deliver"))
    checked(owner.post(f"{path}/deliver"))

    with TestClient(main.app) as driver:
        sign_in(driver, codes, "driver@example.com")
        notices = checked(driver.get("/api/customer/service-status-notifications"))
        assert [notice["status"] for notice in notices] == [
            "delivered", "completed", "repairing", "waiting_parts", "repairing",
        ]
        assert all(notice["work_order_id"] == order["id"] for notice in notices)
        tracking = checked(driver.post(f"/api/public/service-tracking/{order['id']}/details", json={}))
        assert tracking["service_progress"]["status"] == "delivered"


def test_delivery_plan_notice_tracks_the_latest_shared_date_and_time(clients, monkeypatch):
    owner, _ = clients
    codes = {}
    monkeypatch.setattr(auth, "_send_otp_email", lambda email, code, *_, **_kwargs: codes.update({email: code}))
    order = create_order(owner, create_vehicle(owner, "PORTAL-DELIVERY-NOTICE"), "P0299", customer_email="driver@example.com")
    path = f"/api/work-orders/{order['id']}"
    tracking = f"/api/public/service-tracking/{order['id']}/details"
    inbox = "/api/customer/delivery-plan-notifications"
    today = scheduling.workshop_today()
    first_date = str(today + timedelta(days=1))
    new_date = str(today + timedelta(days=2))
    plan = {
        "expected_delivery_on": first_date, "expected_delivery_time": "14:30",
        "customer_show_delivery_date": True, "customer_show_delivery_time": False,
        "customer_update_note": "İç kullanım için not", "customer_show_note": False, "version": None,
    }

    def change(**fields):
        plan.update(fields)
        saved = checked(owner.put(f"{path}/customer-progress", json=plan))
        plan["version"] = saved["customer_updated_at"]

    assert owner.get(inbox).status_code == 401
    with TestClient(main.app) as driver, TestClient(main.app) as other:
        sign_in(driver, codes, "driver@example.com")
        sign_in(other, codes, "other@example.com")
        assert checked(driver.get(inbox)) == []
        change()
        response = driver.get(inbox)
        assert response.headers["cache-control"] == "private, no-store"
        [date_only] = checked(response)
        assert (date_only["expected_delivery_on"], date_only["expected_delivery_time"]) == (first_date, None)
        assert "İç kullanım" not in response.text
        assert checked(other.get(inbox)) == []

        change(expected_delivery_time="15:45", customer_update_note="Yeni iç not")
        change()
        assert checked(driver.get(inbox)) == [date_only]
        assert owner.put(f"{path}/customer-progress", json={**plan, "expected_delivery_on": new_date, "version": None}).status_code == 409
        assert checked(driver.get(inbox)) == [date_only]
        change(expected_delivery_on=new_date, customer_show_delivery_time=True)
        [shared] = checked(driver.get(inbox))
        assert shared["id"] != date_only["id"]
        assert shared["work_order_id"] == order["id"]
        assert (shared["expected_delivery_on"], shared["expected_delivery_time"]) == (new_date, "15:45:00")
        assert driver.patch(f"{inbox}/{date_only['id']}/read").status_code == 404
        assert other.patch(f"{inbox}/{shared['id']}/read").status_code == 404
        assert driver.patch(f"{inbox}/{shared['id']}/read").status_code == 204
        assert driver.patch(f"{inbox}/{shared['id']}/read").status_code == 204
        assert checked(driver.get(inbox)) == []
        [read_notice] = checked(driver.get(f"{inbox}?include_read=true"))
        assert read_notice["id"] == shared["id"] and read_notice["read_at"]
        progress = checked(driver.post(tracking, json={}))["service_progress"]
        assert (progress["expected_delivery_on"], progress["expected_delivery_time"]) == (new_date, "15:45:00")

        change(expected_delivery_time="16:20")
        [rescheduled] = checked(driver.get(inbox))
        assert rescheduled["id"] != shared["id"] and rescheduled["expected_delivery_time"] == "16:20:00"
        [archived] = checked(driver.get("/api/customer/archived-notifications"))
        assert archived["kind"] == "delivery" and archived["work_order_id"] == order["id"]
        assert archived["read_at"] == read_notice["read_at"] and "expected_delivery_time" not in archived
        change(customer_show_delivery_date=False)
        assert checked(driver.get(inbox)) == []
        assert driver.patch(f"{inbox}/{rescheduled['id']}/read").status_code == 404
        change(customer_show_delivery_date=True, customer_show_delivery_time=True)
        [visible_again] = checked(driver.get(inbox))
        checked(owner.patch(f"{path}/customer-email", json={
            "previous_email": "driver@example.com", "customer_email": "other@example.com",
        }))
        assert checked(driver.get(inbox)) == checked(other.get(inbox)) == []
        assert driver.patch(f"{inbox}/{visible_again['id']}/read").status_code == 404
        change(expected_delivery_time="17:00")
        [new_customer] = checked(other.get(inbox))
        assert new_customer["expected_delivery_time"] == "17:00:00"
        checked(owner.patch(path, json={"status": "cancelled"}))
        assert checked(other.get(inbox)) == []
        assert other.patch(f"{inbox}/{new_customer['id']}/read").status_code == 404


def test_pickup_notification_requires_completed_repair_and_a_settled_invoice(clients, monkeypatch):
    owner, _ = clients
    codes = {}
    monkeypatch.setattr(auth, "_send_otp_email", lambda email, code, *_, **_kwargs: codes.update({email: code}))
    order = create_order(owner, create_vehicle(owner, "PORTAL-PICKUP"), "P0299", customer_email="driver@example.com")
    path = f"/api/work-orders/{order['id']}"
    tracking = f"/api/public/service-tracking/{order['id']}/details"
    inbox = "/api/customer/pickup-notifications"
    expected_date = str(scheduling.workshop_today() + timedelta(days=1))
    checked(owner.put(f"{path}/customer-progress", json={
        "expected_delivery_on": expected_date, "expected_delivery_time": "16:20",
        "customer_show_delivery_time": True, "customer_update_note": "Teslimde servis danışmanına uğrayın.", "version": None,
    }))
    invoice = checked(owner.post(f"{path}/invoice", json={"line_items": [
        {"item_type": "labor", "description": "İşçilik", "quantity": 1, "unit_price": 1000, "tax_rate": 20},
    ]}), 201)
    payment = f"/api/invoices/{invoice['id']}/payments"
    assert owner.get(inbox).status_code == 401
    with TestClient(main.app) as driver, TestClient(main.app) as other:
        sign_in(driver, codes, "driver@example.com")
        sign_in(other, codes, "other@example.com")
        checked(owner.post(payment, json={"method": "cash", "amount": 300}), 201)
        assert checked(driver.get(inbox)) == []
        checked(owner.patch(path, json={"status": "completed"}))
        assert checked(driver.get(inbox)) == []
        assert checked(driver.post(tracking, json={}))["pickup"] is None
        checked(owner.post(payment, json={"method": "bank_transfer", "amount": 900}), 201)
        response = driver.get(inbox)
        assert response.headers["cache-control"] == "private, no-store"
        [ready] = checked(response)
        assert ready["work_order_id"] == order["id"]
        assert checked(other.get(inbox)) == []
        read = f"{inbox}/{ready['id']}/read"
        assert other.patch(read).status_code == 404
        assert other.post(tracking, json={}).status_code == 404
        details = checked(driver.post(tracking, json={}))
        assert details["pickup"]["work_order_code"] == ready["reference"]
        assert details["handover"] is None
        assert details["service_progress"]["expected_delivery_on"] == expected_date
        assert details["service_progress"]["expected_delivery_time"] == "16:20:00"
        assert driver.patch(read).status_code == 204
        assert driver.patch(read).status_code == 204
        [read_notice] = checked(driver.get(f"{inbox}?include_read=true"))
        assert read_notice["id"] == ready["id"] and read_notice["read_at"]
        checked(owner.patch(path, json={"status": "completed"}))
        assert checked(driver.get(inbox)) == []

        checked(owner.patch(path, json={"status": "repairing"}))
        assert driver.patch(read).status_code == 404
        [archived] = checked(driver.get("/api/customer/archived-notifications"))
        assert archived["kind"] == "pickup" and archived["work_order_id"] == order["id"]
        checked(owner.patch(path, json={"status": "completed"}))
        [ready_again] = checked(driver.get(inbox))
        assert ready_again["id"] != ready["id"]
        checked(owner.patch(f"{path}/customer-email", json={
            "previous_email": "driver@example.com", "customer_email": "other@example.com",
        }))
        assert checked(driver.get(inbox)) == []
        assert checked(driver.get("/api/customer/archived-notifications")) == []
        [transferred] = checked(other.get(inbox))
        assert transferred["id"] != ready_again["id"]
        checked(owner.post(f"{path}/deliver"))
        assert checked(other.get(inbox)) == []
        assert other.patch(f"{inbox}/{transferred['id']}/read").status_code == 404
        delivered = checked(other.post(tracking, json={}))
        assert delivered["pickup"] is None and delivered["handover"] is not None


def test_pending_extra_revokes_pickup_notice_until_the_work_order_is_ready_again(clients, monkeypatch):
    owner, _ = clients
    codes = {}
    monkeypatch.setattr(auth, "_send_otp_email", lambda email, code, *_, **_kwargs: codes.update({email: code}))
    order, quote, public, customer_link, access = proposal(owner)
    path = f"/api/work-orders/{order['id']}"
    checked(owner.patch(f"{path}/customer-email", json={"previous_email": None, "customer_email": "driver@example.com"}))
    checked(owner.post(f"{quote}/deposit", json={"method": "cash", "amount": 1000, "note": "Kapora alındı"}))
    invoice = checked(owner.post(f"{quote}/invoice", json={}), 201)
    payment = f"/api/invoices/{invoice['id']}/payments"
    checked(owner.post(payment, json={"method": "cash", "amount": invoice["balance_due"]}), 201)

    with TestClient(main.app) as driver:
        sign_in(driver, codes, "driver@example.com")
        inbox = "/api/customer/pickup-notifications"
        assert checked(driver.get(inbox)) == []
        checked(owner.patch(path, json={"status": "completed"}))
        [first] = checked(driver.get(inbox))
        item = extra(owner, quote)
        assert checked(driver.get(inbox)) == []
        assert driver.patch(f"{inbox}/{first['id']}/read").status_code == 404
        checked(customer_link.post(f"{public}/extras/{item}/decision", json={**access, "decision": "rejected"}))
        [second] = checked(driver.get(inbox))
        assert second["id"] != first["id"]

        item = extra(owner, quote)
        checked(customer_link.post(f"{public}/extras/{item}/decision", json={**access, "decision": "approved"}))
        assert checked(driver.get(inbox)) == []
        balance = checked(owner.get(f"/api/invoices/{invoice['id']}"))["balance_due"]
        checked(owner.post(payment, json={"method": "cash", "amount": balance}), 201)
        [third] = checked(driver.get(inbox))
        assert third["id"] != second["id"]


def test_customer_marks_all_notification_types_read_without_changing_other_accounts(clients, monkeypatch):
    owner, _ = clients
    codes = {}
    monkeypatch.setattr(auth, "_send_otp_email", lambda email, code, *_, **_kwargs: codes.update({email: code}))
    email, other_email = "driver@example.com", "other@example.com"
    vehicle = create_vehicle(owner, "PORTAL-READ-ALL")
    order = create_order(owner, vehicle, "P0299", customer_email=email)
    offer_order = create_order(owner, vehicle, "P0299", customer_email=email)
    other_order = create_order(owner, vehicle, "P0299", customer_email=other_email)
    path = f"/api/work-orders/{order['id']}"
    checked(owner.patch(f"/api/work-orders/{other_order['id']}", json={"status": "inspection"}))
    offer = checked(owner.post(f"/api/work-orders/{offer_order['id']}/estimates", json={
        "valid_until": str(scheduling.workshop_today() + timedelta(days=5)),
        "line_items": [{"item_type": "labor", "description": "Bakım", "quantity": 1, "unit_price": 500}],
    }), 201)
    checked(owner.post(f"/api/estimates/{offer['id']}/send"))
    checked(owner.put(f"{path}/customer-progress", json={
        "expected_delivery_on": str(scheduling.workshop_today() + timedelta(days=1)),
        "customer_update_note": None, "version": None,
    }))
    checked(owner.patch(path, json={"status": "completed"}))
    invoice = checked(owner.post(f"{path}/invoice", json={"line_items": [
        {"item_type": "labor", "description": "İşçilik", "quantity": 1, "unit_price": 1000, "tax_rate": 20},
    ]}), 201)
    checked(owner.post(f"/api/invoices/{invoice['id']}/payments", json={"amount": 1200, "method": "cash"}), 201)
    endpoints = {
        "estimate": ("estimate-notifications", "estimate_id"),
        "invoice": ("invoice-notifications", "invoice_id"),
        "payment": ("invoice-payment-notifications", "payment_id"),
        "service": ("service-status-notifications", "id"),
        "delivery": ("delivery-plan-notifications", "id"),
        "pickup": ("pickup-notifications", "id"),
    }
    mark_all = "/api/customer/notifications/read-all"
    unread = "/api/customer/notifications/{kind}/{notice_id}/unread"
    assert owner.patch(mark_all).status_code == 401
    with TestClient(main.app) as driver, TestClient(main.app) as other:
        assert driver.patch(mark_all).status_code == 401
        sign_in(driver, codes, email)
        sign_in(other, codes, other_email)
        other_inbox = "/api/customer/service-status-notifications"
        [other_notice] = checked(other.get(other_inbox))
        before = {}
        for kind, (endpoint, key) in endpoints.items():
            [notice] = checked(driver.get(f"/api/customer/{endpoint}"))
            before[kind] = notice[key]
        all_read = {**{kind: [notice_id] for kind, notice_id in before.items()}, "archive": []}
        none_changed = {kind: [] for kind in all_read}
        assert checked(driver.patch(mark_all)) == all_read
        assert checked(driver.patch(mark_all)) == none_changed
        for kind, (endpoint, key) in endpoints.items():
            assert checked(driver.get(f"/api/customer/{endpoint}")) == []
            [notice] = checked(driver.get(f"/api/customer/{endpoint}?include_read=true"))
            assert notice[key] == before[kind] and notice["read_at"]
        assert checked(other.get(other_inbox)) == [other_notice]

        invoice_unread = unread.format(kind="invoice", notice_id=invoice["id"])
        assert owner.patch(invoice_unread).status_code == 401
        for kind, (endpoint, key) in endpoints.items():
            action = unread.format(kind=kind, notice_id=before[kind])
            assert other.patch(action).status_code == 404
            assert driver.patch(action).status_code == 204
            assert driver.patch(action).status_code == 204
            [notice] = checked(driver.get(f"/api/customer/{endpoint}"))
            assert notice[key] == before[kind] and notice["read_at"] is None
        assert checked(other.get(other_inbox)) == [other_notice]

        checked(owner.post(f"{path}/deliver"))
        delivered_notices = checked(driver.get(other_inbox))
        assert any(notice["status"] == "delivered" and notice["read_at"] is None for notice in delivered_notices)
        archive_path = "/api/customer/archived-notifications"
        [archived_pickup] = checked(driver.get(archive_path))
        assert archived_pickup["kind"] == "pickup" and archived_pickup["read_at"] is None
        changed = checked(driver.patch(mark_all))
        assert changed["pickup"] == [] and changed["archive"] == [archived_pickup["id"]]
        archive_unread = unread.format(kind="archive", notice_id=archived_pickup["id"])
        assert other.patch(archive_unread).status_code == 404
        assert driver.patch(archive_unread).status_code == 204
        [archived_pickup] = checked(driver.get(archive_path))
        assert archived_pickup["read_at"] is None
        assert driver.patch(f"{archive_path}/{archived_pickup['id']}/read").status_code == 204
        [archived_pickup] = checked(driver.get(archive_path))
        assert archived_pickup["read_at"]


def test_cancelled_invoice_returns_zero_balance_and_a_cancelled_pdf(clients, monkeypatch):
    owner, _ = clients
    codes = {}
    monkeypatch.setattr(auth, "_send_otp_email", lambda email, code, *_, **_kwargs: codes.update({email: code}))
    order, quote, _, _, _ = proposal(owner)
    checked(owner.patch(f"/api/work-orders/{order['id']}/customer-email", json={
        "previous_email": None, "customer_email": "driver@example.com",
    }))
    checked(owner.post(f"{quote}/deposit", json={"method": "cash", "amount": 1000, "note": "Nakit kapora"}))
    invoice = checked(owner.post(f"{quote}/invoice", json={}), 201)
    checked(owner.post(f"{quote}/cancel-and-refund", json={"reason": "Servis iptal edildi", "manual_refund_confirmed": True}))
    with TestClient(main.app) as driver:
        sign_in(driver, codes, "driver@example.com")
        [row] = checked(driver.get("/api/customer/vehicles"))[0]["invoices"]
        assert (row["status"], row["paid"], row["balance_due"]) == ("cancelled", "0.00", "0.00")
        document = " ".join(" ".join(pdf_pages(driver.get(f"/api/customer/invoices/{invoice['id']}/pdf"), invoice["invoice_number"])).split())
        assert "İptal edildi" in document and "Kalan bakiye 0,00" in document
