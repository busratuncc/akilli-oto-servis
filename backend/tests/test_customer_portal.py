from datetime import timedelta
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

from fastapi.testclient import TestClient

from app import auth, customer_portal, customer_tracking, main, models, scheduling
from app.config import settings
from test_speech_and_estimate_changes import checked, proposal
from test_team_and_photos import sample_image
from test_work_order_review import clients, create_order, create_vehicle  # noqa: F401


def sign_in(client, codes, email):
    login = {"email": email, "language": "tr"}
    assert client.post("/api/customer/auth/request-code", json=login).status_code == 204
    code = codes[email.casefold()]
    assert client.post("/api/customer/auth/verify", json={**login, "code": code}).json() == {"email": email.casefold()}
    return code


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
        assert checked(other.get("/api/customer/vehicles"))[0]["visits"][0]["id"] == previous["id"]
        assert "İç teknik not" not in driver.post(f"{public_visit}/details", json={}).text
        assert other.post(f"{public_visit}/details", json={}).status_code == 404
        for order_id in (unlinked["id"], previous["id"]):
            assert driver.post(f"/api/public/service-tracking/{order_id}/details", json={}).status_code == 404
        assert driver.post(f"/api/public/estimates/{draft['id']}/details", json={}).status_code == 404
        assert other.post(f"{public_estimate}/decision", json={"decision": "approved"}).status_code == 404
        assert checked(driver.post(f"{public_estimate}/decision", json={"decision": "approved"}))["status"] == "approved"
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
