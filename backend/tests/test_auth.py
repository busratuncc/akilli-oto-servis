import uuid
from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError
from sqlalchemy import select

from app import auth, main, models
from app.config import Settings
from app.schemas import OTPVerify, RegistrationRequest, UserProfileUpdate
from test_work_order_review import clients  # noqa: F401


PASSWORD = "Atolye servis notlari 2026"
WRONG_PASSWORD = "Gecerli uzunlukta farkli parola"


def test_email_normalization_and_otp_hashing() -> None:
    challenge_id = uuid.uuid4()

    assert auth.normalize_email("  USTA@Example.COM ") == "usta@example.com"
    assert auth._otp_hash(challenge_id, "USTA@example.com", "123456") == auth._otp_hash(
        challenge_id, "usta@example.com", "123456"
    )
    assert auth._otp_hash(challenge_id, "usta@example.com", "123456") != auth._otp_hash(
        challenge_id, "usta@example.com", "654321"
    )


def test_session_token_is_hashed_before_storage() -> None:
    token = "secret-session-token"

    assert auth._token_hash(token) != token
    assert auth._token_hash(token) == auth._token_hash(token)


def test_password_reset_uses_a_separate_email_code_and_revokes_sessions(clients, monkeypatch) -> None:
    client, _ = clients
    monkeypatch.setattr(auth, "SessionLocal", main.SessionLocal)
    email = "shop1@example.com"
    credentials = {"email": email, "password": PASSWORD, "language": "tr"}
    with main.SessionLocal.begin() as db:
        user = db.scalar(select(models.User).where(models.User.email == email))
        user.password_hash = auth.hash_password(PASSWORD)

    monkeypatch.setattr(auth.settings, "local_auth_enabled", False)
    codes = iter([120111, 120222, 120333])
    monkeypatch.setattr(auth.secrets, "randbelow", lambda _limit: next(codes))
    delivered = []
    monkeypatch.setattr(auth, "_send_otp_email", lambda _email, code, _lang, **options:
                        delivered.append((options.get("purpose", auth.LOGIN_CODE), code)))
    request = "/api/auth/password-reset/request"
    confirm = "/api/auth/password-reset/confirm"
    login = "/api/auth/request-otp"
    assert client.post(login, json=credentials).status_code == 202
    known = client.post(request, json={"email": email})
    assert known.status_code == 202
    assert known.json() == client.post(request, json={"email": "unknown@example.com"}).json()
    assert known.json() == client.post(request, json={"email": email}).json()
    assert delivered == [(auth.LOGIN_CODE, "120111"), (auth.PASSWORD_RESET_CODE, "120222")]
    assert client.post("/api/auth/verify", json={**credentials, "code": "120222"}).status_code == 401
    assert client.post(confirm, json={"email": email, "code": "120111", "password": "Secured8"}).status_code == 400
    reset = {"email": email, "code": "120222", "password": "Secured8"}
    assert client.post(confirm, json={**reset, "password": "Short07"}).status_code == 422
    assert client.post(confirm, json=reset).status_code == 204
    assert client.get("/api/auth/me").status_code == 401
    assert client.post(confirm, json=reset).status_code == 400
    assert client.post(login, json=credentials).status_code == 401
    with main.SessionLocal.begin() as db:
        login_challenge = auth._latest_challenge(db, email, auth.LOGIN_CODE)
        login_challenge.created_at -= timedelta(minutes=5)
    new_credentials = {**credentials, "password": reset["password"]}
    assert client.post(login, json=new_credentials).status_code == 202
    assert client.post("/api/auth/verify", json={**new_credentials, "code": "120333"}).status_code == 200


def test_mobile_panel_uses_the_native_session_without_allowing_an_external_redirect(clients) -> None:
    native, browser = clients
    token = native.cookies.get(main.settings.auth_cookie_name)
    browser.cookies.clear()
    path = "/api/auth/mobile-web"
    headers = {"Authorization": f"Bearer {token}"}

    assert browser.get(path).status_code == 401
    assert browser.get(path, params={"page": "//example.org"}, headers=headers).status_code == 400
    response = browser.get(path, params={"page": "/inventory"}, headers=headers, follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/inventory"
    assert "httponly" in response.headers["set-cookie"].lower()
    assert response.headers["cache-control"] == "private, no-store"
    assert browser.get("/api/auth/me").json()["user"]["id"] == native.get("/api/auth/me").json()["user"]["id"]

    quality = browser.get(path, params={"page": "/quality"}, headers=headers, follow_redirects=False)
    assert quality.status_code == 303
    assert quality.headers["location"] == "/quality"

    assert browser.post("/api/auth/logout").status_code == 204
    assert native.get("/api/auth/me").status_code == 401
    assert browser.get(path, headers=headers).status_code == 401


def test_review_account_setting_is_optional() -> None:
    assert Settings(play_review_account_id="").play_review_account_id is None
    account_id = uuid.uuid4()
    assert Settings(play_review_account_id=str(account_id)).play_review_account_id == account_id
    with pytest.raises(ValidationError):
        Settings(play_review_account_id="not-an-account-id")


def test_play_reviewer_login_is_limited_to_one_workshop(clients, monkeypatch) -> None:
    reviewer, ordinary = clients
    reviewer_email = "shop1@example.com"
    ordinary_email = "shop2@example.com"
    with main.SessionLocal.begin() as db:
        reviewer_user = db.scalar(select(models.User).where(models.User.email == reviewer_email))
        ordinary_user = db.scalar(select(models.User).where(models.User.email == ordinary_email))
        reviewer_user.password_hash = ordinary_user.password_hash = auth.hash_password(PASSWORD)
        reviewer_id = reviewer_user.id

    monkeypatch.setattr(auth.settings, "local_auth_enabled", False)
    monkeypatch.setattr(auth.settings, "play_review_account_id", reviewer_id)
    delivered = []
    monkeypatch.setattr(auth, "_send_otp_email", lambda address, code, lang: delivered.append(address))
    ordinary_vehicle = ordinary.post("/api/vehicles", json={
        "anonymous_code": "ORDINARY-01", "brand": "Test", "model": "Car",
    })
    assert ordinary_vehicle.status_code == 201
    reviewer.cookies.clear()
    ordinary.cookies.clear()

    sign_in = "/api/auth/request-otp"
    review_credentials = {"email": reviewer_email, "password": PASSWORD, "language": "en"}
    assert reviewer.post(sign_in, json={**review_credentials, "password": WRONG_PASSWORD}).status_code == 401
    response = reviewer.post(sign_in, json=review_credentials)
    assert response.status_code == 202
    assert response.json()["user"]["workshop_id"] == str(reviewer_id)
    assert response.json()["user"]["role"] == "owner"
    assert response.json()["local_code"] is None
    assert "HttpOnly" in response.headers["set-cookie"]
    assert reviewer.get("/api/vehicles").json() == []
    assert reviewer.post("/api/team/accept", json={"token": "a" * 64}).status_code == 403
    assert delivered == []

    response = ordinary.post(sign_in, json={**review_credentials, "email": ordinary_email})
    assert response.status_code == 202
    assert response.json()["user"] is None
    assert "set-cookie" not in response.headers
    assert ordinary.get("/api/vehicles").status_code == 401
    assert delivered == [ordinary_email]

    monkeypatch.setattr(auth.settings, "play_review_account_id", None)
    reviewer.cookies.clear()
    response = reviewer.post(sign_in, json=review_credentials)
    assert response.status_code == 202
    assert response.json()["user"] is None
    assert "set-cookie" not in response.headers
    assert delivered == [ordinary_email, reviewer_email]


def test_otp_schema_requires_exactly_six_digits() -> None:
    assert OTPVerify(email="usta@example.com", password=PASSWORD, code="001234").code == "001234"

    with pytest.raises(ValidationError):
        OTPVerify(email="usta@example.com", password=PASSWORD, code="12345")
    with pytest.raises(ValidationError):
        OTPVerify(email="usta@example.com", password=PASSWORD, code="12A456")


def test_registration_requires_numeric_phone_and_mandatory_consents() -> None:
    valid = {
        "full_name": "Büşra Tunç",
        "email": "busra@example.com",
        "password": PASSWORD,
        "phone_country_code": "+90",
        "phone_number": "5551112233",
        "privacy_accepted": True,
        "terms_accepted": True,
    }

    assert RegistrationRequest(**valid).phone_number == "5551112233"

    with pytest.raises(ValidationError):
        RegistrationRequest(**{**valid, "phone_number": "555-ABC"})
    with pytest.raises(ValidationError):
        RegistrationRequest(**{**valid, "privacy_accepted": False})


def test_profile_update_rejects_non_numeric_phone() -> None:
    with pytest.raises(ValidationError):
        UserProfileUpdate(
            full_name="Büşra Tunç",
            phone_country_code="+90",
            phone_number="555-ABC",
        )


def test_email_login_uses_only_the_newest_code(clients, monkeypatch) -> None:
    client, _ = clients
    email = "shop1@example.com"
    monkeypatch.setattr(auth.settings, "local_auth_enabled", False)
    monkeypatch.setattr(auth.settings, "smtp_host", "smtp.example.com")
    monkeypatch.setattr(auth.settings, "otp_request_interval_seconds", 60)
    delivered = []
    codes = iter([123456, 789012])
    monkeypatch.setattr(auth.secrets, "randbelow", lambda _: next(codes))
    monkeypatch.setattr(auth, "_send_otp_email", lambda address, code, lang: delivered.append(code))

    request_code = "/api/auth/request-otp"
    payload = {"email": email, "language": "tr", "password": PASSWORD}
    response = client.post(request_code, json=payload)
    assert response.status_code == 202
    assert response.json()["needs_password_setup"] is True
    assert response.json()["local_code"] is None
    assert response.json()["mailpit_url"] is None
    assert client.post(request_code, json=payload).status_code == 429
    with main.SessionLocal.begin() as db:
        challenge = db.scalar(select(models.OTPChallenge).where(models.OTPChallenge.email == email))
        challenge.created_at = datetime.now(timezone.utc) - timedelta(seconds=90)
    assert client.post(request_code, json=payload).status_code == 202
    assert delivered == ["123456", "789012"]

    verify = "/api/auth/verify"
    assert client.post(verify, json={**payload, "code": delivered[0]}).status_code == 401
    assert client.post(verify, json={**payload, "code": delivered[1]}).status_code == 200
    assert client.post(verify, json={**payload, "code": delivered[0]}).status_code == 401
    assert client.post(verify, json={**payload, "code": delivered[1]}).status_code == 401

    with main.SessionLocal() as db:
        user = db.scalar(select(models.User).where(models.User.email == email))
        assert user.password_hash.startswith("scrypt-v1$")
        assert PASSWORD not in user.password_hash
    assert client.post(request_code, json={**payload, "password": WRONG_PASSWORD}).status_code == 401


def test_registration_password_and_local_code_are_both_required(clients, monkeypatch) -> None:
    client, _ = clients
    monkeypatch.setattr(auth.settings, "local_auth_enabled", True)
    monkeypatch.setattr(auth.settings, "local_login_code", "111111")
    email = "new-auth@example.com"
    registration = {
        "full_name": "Atölye Testi", "email": email, "password": PASSWORD,
        "phone_country_code": "+90", "phone_number": "5559991122",
        "privacy_accepted": True, "terms_accepted": True,
    }
    rejected = client.post("/api/auth/register", json={**registration, "password": "secret7"})
    assert rejected.status_code == 422
    assert "secret7" not in rejected.text
    created = client.post("/api/auth/register", json=registration)
    assert created.status_code == 201, created.text
    assert "password_hash" not in created.json()["user"]

    request_code = "/api/auth/request-otp"
    verify = "/api/auth/verify"
    credentials = {"email": email, "password": PASSWORD}
    assert client.post(verify, json={"email": email, "code": "111111"}).status_code == 422
    assert client.post(verify, json={**credentials, "password": WRONG_PASSWORD, "code": "111111"}).status_code == 401
    challenge = client.post(request_code, json=credentials)
    assert challenge.status_code == 202
    assert challenge.json()["needs_password_setup"] is False
    assert client.post(verify, json={**credentials, "code": "111112"}).status_code == 401
    verified = client.post(verify, json={**credentials, "code": "111111"})
    assert verified.status_code == 200
    assert "HttpOnly" in verified.headers["set-cookie"]

    for _ in range(5):
        assert client.post(request_code, json={**credentials, "password": WRONG_PASSWORD}).status_code == 401
    blocked = client.post(verify, json={**credentials, "code": "111111"})
    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) > 0
