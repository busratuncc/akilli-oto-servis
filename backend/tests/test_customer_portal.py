from datetime import timedelta
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

from fastapi.testclient import TestClient

from app import auth, customer_portal, customer_tracking, main, models, scheduling
from app.config import settings
from test_speech_and_estimate_changes import checked, proposal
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
