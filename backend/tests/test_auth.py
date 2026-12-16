import uuid
from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError
from sqlalchemy import select

from app import auth, main, models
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
    rejected = client.post("/api/auth/register", json={**registration, "password": "secret-short"})
    assert rejected.status_code == 422
    assert "secret-short" not in rejected.text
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
