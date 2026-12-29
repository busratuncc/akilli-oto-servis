import csv
import io
import json
from datetime import datetime, timezone
from hashlib import sha256
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import auth, main, models
from app.config import settings
from app.database import Base


@pytest.fixture
def clients(monkeypatch):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def get_session():
        with sessions() as db:
            yield db

    monkeypatch.setitem(main.app.dependency_overrides, main.get_db, get_session)
    monkeypatch.setattr(main, "SessionLocal", sessions)
    monkeypatch.setattr(main.services, "refresh_work_order_embedding", lambda _: None)
    now = datetime.now(timezone.utc)
    with sessions() as db:
        tokens = []
        for number in (1, 2):
            owner = models.User(
                email=f"shop{number}@example.com", full_name="Test Workshop",
                phone_country_code="+90", phone_number=f"555000000{number}",
                privacy_accepted_at=now, terms_accepted_at=now,
            )
            db.add(owner)
            db.flush()
            _, token = auth._create_session(db, owner, "tr", now)
            tokens.append(token)
    with (
        TestClient(main.app, cookies={settings.auth_cookie_name: tokens[0]}) as first,
        TestClient(main.app, cookies={settings.auth_cookie_name: tokens[1]}) as second,
    ):
        yield first, second
    engine.dispose()


def create_vehicle(client, code):
    response = client.post("/api/vehicles", json={"anonymous_code": code, "brand": "Test", "model": "Car"})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def create_order(client, vehicle_id, dtc_code, **fields):
    response = client.post("/api/work-orders", json={
        "vehicle_id": vehicle_id,
        "customer_complaint": "Araç çekişten düşüyor.",
        "dtc_codes": [{"code": dtc_code}],
        **fields,
    })
    assert response.status_code == 201, response.text
    return response.json()


def test_work_order_create_replays_only_the_same_request_in_the_same_workshop(clients):
    owner, other = clients
    vehicle = create_vehicle(owner, "OFFLINE-01")
    other_vehicle = create_vehicle(other, "OFFLINE-02")
    path = "/api/work-orders"
    data = {
        "client_request_id": str(uuid4()),
        "vehicle_id": vehicle,
        "customer_complaint": "Yük altında tekleme",
        "voice_transcript": "Araç yokuşta tekliyor. P0300 kodu okundu.",
        "dtc_codes": [{"code": "p0300"}],
    }
    response = owner.post(path, json=data)
    assert response.status_code == 201, response.text
    order = response.json()
    retry = owner.post(path, json={**data, "dtc_codes": [{"code": "P0300"}]})
    assert retry.status_code == 201, retry.text
    assert retry.json()["id"] == order["id"]
    assert owner.post(path, json={**data, "customer_complaint": "Başka bir iş emri"}).status_code == 409
    assert other.post(path, json=data).status_code == 404
    second = other.post(path, json={**data, "vehicle_id": other_vehicle})
    assert second.status_code == 201, second.text
    assert second.json()["id"] != order["id"]
    assert [row["id"] for row in owner.get(path).json()] == [order["id"]]
    with main.SessionLocal() as db:
        events = db.query(models.AuditEvent).filter_by(event_type="work_order.created").all()
        assert len(events) == 2
        assert db.query(models.AIExtraction).count() == 2
        assert db.query(models.WorkOrderCreationRequest).count() == 2
        receipt = db.query(models.WorkOrderCreationRequest).filter_by(work_order_id=UUID(order["id"])).one()
        normalized = main.schemas.WorkOrderCreate.model_validate(data).model_dump(
            mode="json", exclude={"client_request_id", "customer_phone", "customer_email", "planned_delivery_minutes"},
        )
        assert receipt.payload_hash == sha256(json.dumps(normalized, sort_keys=True).encode("utf-8")).hexdigest()

    invalid = {**data, "client_request_id": str(uuid4()), "vehicle_id": str(uuid4())}
    assert owner.post(path, json=invalid).status_code == 404
    assert owner.post(path, json={**invalid, "vehicle_id": vehicle}).status_code == 201


def export_rows(client):
    response = client.get("/api/work-orders/reviews/export.csv")
    assert response.status_code == 200
    assert response.headers["content-disposition"].startswith("attachment")
    assert response.content.startswith(b"\xef\xbb\xbf")
    return list(csv.DictReader(io.StringIO(response.content.decode("utf-8-sig"))))


def test_draft_and_revisions_survive_edits_and_export_only_for_owner(clients):
    shop, other = clients
    vehicle_id = create_vehicle(shop, "REV-001")
    order = create_order(
        shop, vehicle_id, "P0299",
        voice_transcript="Araç 120 bin kilometrede, P0299 kodu verdi. Çekişten düşüyor.",
        mileage=120_000,
    )
    order_url = f"/api/work-orders/{order['id']}"
    first = shop.patch(order_url, json={
        "review_version": order["updated_at"],
        "approved_by_mechanic": True,
        "mileage": 121_000,
        "dtc_codes": [{"code": "P0587"}],
        "result": '=HYPERLINK("test","test")',
    })
    assert first.status_code == 200, first.text
    stale = shop.patch(order_url, json={
        "review_version": order["updated_at"], "approved_by_mechanic": True, "mileage": 1,
    })
    assert stale.status_code == 409
    assert shop.patch(order_url, json={"approved_by_mechanic": True}).status_code == 200
    assert shop.patch(order_url, json={
        "approved_by_mechanic": True, "result": "Sorun giderildi.\nUsta kontrolü tamamlandı.",
    }).status_code == 200
    review = shop.get(f"{order_url}/review").json()
    assert review["draft"]["dtc_codes"] == ["P0299"]
    assert review["draft"]["mileage"] == 120_000
    assert len(review["revisions"]) == 2

    exported = export_rows(shop)
    assert len(exported) == 12
    assert all(row["vehicle_code"] == "REV-001" for row in exported)
    codes = [row for row in exported if row["field"] == "dtc_codes"]
    assert all((row["draft"], row["verified"], row["changed"]) == ("P0299", "P0587", "1") for row in codes)
    results = [row["verified"] for row in exported if row["field"] == "result"]
    assert '\'=HYPERLINK("test","test")' in results
    assert "Sorun giderildi.\nUsta kontrolü tamamlandı." in results
    assert other.get(f"{order_url}/review").status_code == 404
    assert export_rows(other) == []
    assert TestClient(main.app).get("/api/work-orders/reviews/export.csv").status_code == 401

    unapproved = shop.patch(order_url, json={"result": "Yeni kontrol gerekli."})
    assert unapproved.status_code == 200
    assert not unapproved.json()["approved_by_mechanic"]
    assert len(export_rows(shop)) == 12


def test_obd_history_matches_both_vehicle_and_exact_code(clients):
    shop, other = clients
    vehicle_id = create_vehicle(shop, "OBD-001")
    different_vehicle = create_vehicle(shop, "OBD-002")
    first = create_order(shop, vehicle_id, "P0587")
    second = create_order(shop, vehicle_id, "P0587", actions="Kontrol edildi.")
    create_order(shop, vehicle_id, "P0299")
    create_order(shop, different_vehicle, "P0587")

    url = f"/api/vehicles/{vehicle_id}/obd"
    result = shop.get(f"{url}/p0587/history")
    assert result.status_code == 200, result.text
    assert {item["id"] for item in result.json()} == {first["id"], second["id"]}
    assert shop.get(f"{url}/P0401/history").json() == []
    assert shop.get(f"{url}/invalid/history").status_code == 422
    assert other.get(f"{url}/P0587/history").status_code == 404


def test_first_manual_correction_preserves_existing_values(clients):
    shop, _ = clients
    vehicle_id = create_vehicle(shop, "MAN-001")
    order = create_order(shop, vehicle_id, "P0587", mileage=89_000)
    path = f"/api/work-orders/{order['id']}"
    assert shop.get(f"{path}/review").json() == {"draft": None, "revisions": []}
    assert shop.patch(path, json={
        "review_version": order["updated_at"], "approved_by_mechanic": True, "mileage": 90_000,
    }).status_code == 200
    mileage_row = next(row for row in export_rows(shop) if row["field"] == "mileage")
    assert mileage_row["provider"] == "manual-entry"
    assert (mileage_row["draft"], mileage_row["verified"]) == ("89000", "90000")
