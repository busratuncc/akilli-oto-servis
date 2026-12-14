from fastapi.testclient import TestClient

from app import main
from test_team_and_photos import checked, create_invite
from test_work_order_review import clients, create_order, create_vehicle  # noqa: F401


def test_edit_preserves_vehicle_id_code_and_service_history(clients):
    owner, other = clients
    vehicle_id = create_vehicle(owner, "EDIT-01")
    order = create_order(owner, vehicle_id, "P0300")
    path = f"/api/vehicles/{vehicle_id}"
    assert TestClient(main.app).patch(path, json={"mileage": 700}).status_code == 401
    assert other.patch(path, json={"mileage": 700}).status_code == 404
    for invalid in ({"brand": None}, {"model": "   "}, {"model_year": 1949}):
        assert owner.patch(path, json=invalid).status_code == 422

    updated = checked(owner.patch(path, json={
        "brand": " Renault ", "model": "Clio", "model_year": 2020,
        "engine": "1.5 dCi", "fuel_type": "Diesel", "mileage": 110_500,
    }))
    assert updated["id"] == vehicle_id
    assert updated["anonymous_code"] == "EDIT-01"
    assert updated["brand"] == "Renault"
    assert updated["model"] == "Clio"
    assert updated["model_year"] == 2020
    assert updated["engine"] == "1.5 dCi"
    assert updated["fuel_type"] == "Diesel"
    assert checked(owner.get(f"/api/work-orders/{order['id']}"))["vehicle_id"] == vehicle_id

    partial = checked(owner.patch(path, json={"mileage": 111_000, "engine": None}))
    assert partial["mileage"] == 111_000
    assert partial["model"] == "Clio"
    assert partial["engine"] is None
    checked(owner.patch(path, json={"mileage": 111_000}))
    events = [entry for entry in checked(owner.get("/api/auth/activity")) if entry["event_type"] == "vehicle.updated"]
    assert len(events) == 2


def test_existing_vehicle_edit_uses_workshop_roles(clients):
    owner, employee = clients
    vehicle_id = create_vehicle(owner, "EDIT-TEAM")
    path = f"/api/vehicles/{vehicle_id}"
    _, invitation = create_invite(owner, "shop2@example.com", "mechanic")
    checked(employee.post("/api/team/accept", json=invitation))
    assert employee.patch(path, json={"mileage": 100}).status_code == 403
    member = checked(owner.get("/api/team/members"))[0]
    assert owner.patch(f"/api/team/members/{member['id']}", json={"role": "advisor"}).status_code == 204
    updated = checked(employee.patch(path, json={"brand": "Özel Marka", "model": "Katalog dışı", "fuel_type": "Benzin + LPG"}))
    assert updated["brand"] == "Özel Marka"
    assert checked(owner.get(path))["fuel_type"] == "Benzin + LPG"
