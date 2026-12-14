from datetime import datetime, timedelta, timezone
from decimal import Decimal

from fastapi.testclient import TestClient

from app import main
from test_team_and_photos import checked, create_invite
from test_work_order_review import clients, create_order, create_vehicle  # noqa: F401


def test_history_joins_only_selected_vehicle_and_preserves_archive_access(clients):
    owner, outsider = clients
    vehicle = create_vehicle(owner, "HISTORY-01")
    other = create_vehicle(owner, "HISTORY-02")
    order = create_order(owner, vehicle, "P0300", status="completed", diagnosis="Ateşleme arızası")
    other_order = create_order(owner, other, "P0299", status="completed", diagnosis="Diğer aracın arızası")
    order_api = f"/api/work-orders/{order['id']}"
    invoice_payload = {
        "line_items": [{"item_type": "labor", "description": "Servis işlemi", "quantity": "1", "unit_price": "1000"}],
    }
    invoice = checked(owner.post(f"{order_api}/invoice", json=invoice_payload), 201)
    checked(owner.post(f"/api/work-orders/{other_order['id']}/invoice", json=invoice_payload), 201)
    invoice_api = f"/api/invoices/{invoice['id']}"
    checked(owner.post(f"{invoice_api}/payments", json={"method": "cash", "amount": "200"}), 201)

    inspection = checked(owner.post(f"{order_api}/inspection"), 201)
    tomorrow = datetime.now(timezone.utc) + timedelta(days=1)
    appointment = checked(owner.post("/api/appointments", json={
        "vehicle_id": vehicle, "work_order_id": order["id"],
        "scheduled_start": tomorrow.isoformat(), "scheduled_end": (tomorrow + timedelta(hours=1)).isoformat(),
        "service_type": "Bakım", "customer_complaint": "Periyodik bakım",
    }), 201)
    reminder = checked(owner.post("/api/maintenance-reminders", json={
        "vehicle_id": vehicle, "title": "Yağ değişimi", "due_mileage": 30_000,
    }), 201)
    api = f"/api/vehicles/{vehicle}/history"
    assert TestClient(main.app).get(api).status_code == 401
    assert outsider.get(api).status_code == 404
    history = checked(owner.get(api))
    assert not history["vehicle"]["archived_at"]
    assert [row["id"] for row in history["work_orders"]] == [order["id"]]
    assert history["work_orders"][0]["dtc_codes"][0]["code"] == "P0300"
    assert history["work_orders"][0]["diagnosis"] == "Ateşleme arızası"
    assert [row["id"] for row in history["invoices"]] == [invoice["id"]]
    amounts = history["invoices"][0]
    assert Decimal(amounts["total_amount"]) == 1200
    assert Decimal(amounts["paid_amount"]) == 200
    assert Decimal(amounts["balance_due"]) == 1000
    assert {(row["kind"], row["id"]) for row in history["events"]} == {
        ("inspection", inspection["id"]), ("appointment", appointment["id"]),
        ("reminder", reminder["id"]), ("repair_completed", order["id"]),
    }
    dates = [datetime.fromisoformat(event["occurred_at"]) for event in history["events"]]
    assert dates == sorted(dates, reverse=True)

    checked(owner.post(f"{invoice_api}/payments", json={"method": "cash", "amount": "1000"}), 201)
    checked(owner.post(f"{order_api}/deliver"))
    checked(owner.patch(f"/api/vehicles/{vehicle}/archive", json={"archived": True}))
    archived = checked(owner.get(api))
    assert archived["vehicle"]["archived_at"]
    assert archived["work_orders"][0]["delivered_at"]
    assert any(event["kind"] == "delivered" for event in archived["events"])
    assert Decimal(archived["invoices"][0]["balance_due"]) == 0
    assert len(archived["work_orders"]) == len(archived["invoices"]) == 1


def test_vehicle_history_respects_finance_permissions(clients):
    owner, employee = clients
    vehicle = create_vehicle(owner, "HISTORY-TEAM")
    order = create_order(owner, vehicle, "P0299", status="completed")
    invoice = checked(owner.post(f"/api/work-orders/{order['id']}/invoice", json={
        "line_items": [{"item_type": "labor", "description": "Servis", "quantity": 1, "unit_price": 50}],
    }), 201)
    api = f"/api/vehicles/{vehicle}/history"
    _, invitation = create_invite(owner, "shop2@example.com", "mechanic")
    checked(employee.post("/api/team/accept", json=invitation))

    history = checked(employee.get(api))
    assert [row["id"] for row in history["work_orders"]] == [order["id"]]
    assert history["invoices"] is None
    assert all(event["kind"] not in {"appointment", "reminder"} for event in history["events"])
    assert invoice["invoice_number"] not in employee.get(api).text
    assert employee.get(f"/api/invoices/{invoice['id']}").status_code == 403

    member = checked(owner.get("/api/team/members"))[0]
    assert owner.patch(f"/api/team/members/{member['id']}", json={"role": "advisor"}).status_code == 204
    assert checked(employee.get(api))["invoices"][0]["id"] == invoice["id"]


def test_empty_vehicle_history(clients):
    owner, _ = clients
    vehicle = create_vehicle(owner, "HISTORY-EMPTY")
    history = checked(owner.get(f"/api/vehicles/{vehicle}/history"))
    assert history["vehicle"]["id"] == vehicle
    assert history["events"] == history["work_orders"] == history["invoices"] == []
