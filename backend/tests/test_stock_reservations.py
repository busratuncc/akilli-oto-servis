from datetime import datetime, timedelta, timezone
from decimal import Decimal
from urllib.parse import parse_qs, urlsplit

from fastapi.testclient import TestClient

from app import main, scheduling
from test_speech_and_estimate_changes import checked, deposit, extra
from test_team_and_photos import create_invite
from test_work_order_review import clients, create_order, create_vehicle  # noqa: F401


def part(shop, sku, quantity):
    return checked(shop.post("/api/inventory/parts", json={
        "sku": sku, "name": f"Parça {sku}", "initial_quantity": quantity,
    }), 201)


def line(item, quantity):
    return {
        "item_type": "part", "inventory_part_id": item["id"],
        "description": item["name"], "quantity": quantity, "unit_price": "100",
    }


def offer(shop, order, lines, deposit_value="0"):
    record = checked(shop.post(f"/api/work-orders/{order['id']}/estimates", json={
        "valid_until": str(scheduling.workshop_today() + timedelta(days=5)),
        "deposit_mode": "fixed" if deposit_value != "0" else "full",
        "deposit_value": deposit_value, "line_items": lines,
    }), 201)
    path = f"/api/estimates/{record['id']}"
    share = checked(shop.post(f"{path}/send"))
    access = {"token": parse_qs(urlsplit(share["approval_url"]).fragment)["token"][0]}
    return path, f"/api/public/estimates/{record['id']}", access


def quantity(shop, item):
    current = next(row for row in checked(shop.get("/api/inventory/parts")) if row["id"] == item["id"])
    return tuple(Decimal(current[field]) for field in ("stock_quantity", "reserved_quantity", "available_quantity"))


def history(shop, item):
    return checked(shop.get("/api/inventory/movements", params={"part_id": item["id"]}))


def test_approval_reserves_once_blocks_other_stock_uses_and_cancel_releases(clients):
    shop, other = clients
    vehicle = create_vehicle(shop, "RSV-01")
    first = create_order(shop, vehicle, "P0300")
    second = create_order(shop, vehicle, "P0300")
    standalone = create_order(shop, vehicle, "P0300")
    oil_filter = part(shop, "RSV-FILTER", "3.5")
    independent = part(shop, "RSV-BOLTS", "5")
    second_path, second_public, second_access = offer(shop, second, [line(oil_filter, 2), line(independent, 1)], deposit_value="50")
    first_path, first_public, first_access = offer(shop, first, [line(oil_filter, 1), line(oil_filter, 1)])
    assert quantity(shop, oil_filter) == (Decimal("3.5"), 0, Decimal("3.5"))
    reservation_path = f"/api/inventory/parts/{oil_filter['id']}/reservations"
    first_parts = f"/api/work-orders/{first['id']}/reserved-parts"
    second_parts = f"/api/work-orders/{second['id']}/reserved-parts"
    assert checked(shop.get(reservation_path)) == []
    assert checked(shop.get(first_parts)) == []
    assert checked(other.get("/api/inventory/parts")) == []

    with TestClient(main.app) as customer:
        for _ in range(2):
            checked(customer.post(f"{first_public}/decision", json={**first_access, "decision": "approved"}))
        assert quantity(shop, oil_filter) == (Decimal("3.5"), 2, Decimal("1.5"))
        rows = checked(shop.get(reservation_path))
        assert [row["work_order_id"] for row in rows] == [first["id"]]
        assert rows[0]["estimate_id"] == first_path.rsplit("/", 1)[-1]
        assert rows[0]["vehicle_code"] == "RSV-01"
        assert Decimal(rows[0]["quantity"]) == 2
        assert {row["part_id"]: Decimal(row["quantity"]) for row in checked(shop.get(first_parts))} == {
            oil_filter["id"]: Decimal("2"),
        }
        assert checked(shop.get(second_parts)) == []
        assert shop.patch(f"/api/inventory/parts/{oil_filter['id']}", json={"active": False}).status_code == 409
        assert shop.post(f"/api/inventory/parts/{oil_filter['id']}/movements", json={
            "movement_type": "stock_out", "quantity": 2,
        }).status_code == 409
        assert shop.post(f"/api/work-orders/{standalone['id']}/invoice", json={
            "line_items": [line(oil_filter, 2)],
        }).status_code == 409
        assert customer.post(f"{second_public}/decision", json={**second_access, "decision": "approved"}).status_code == 409
        assert checked(customer.post(f"{second_public}/details", json=second_access))["status"] == "sent"
        assert quantity(shop, independent) == (5, 0, 5)

        for _ in range(2):
            checked(shop.patch(f"/api/work-orders/{first['id']}", json={"status": "cancelled"}))
        assert quantity(shop, oil_filter) == (Decimal("3.5"), 0, Decimal("3.5"))
        assert checked(shop.get(reservation_path)) == []
        assert checked(shop.get(first_parts)) == []
        checked(customer.post(f"{second_public}/decision", json={**second_access, "decision": "approved"}))
        assert shop.patch(f"/api/work-orders/{first['id']}", json={"status": "inspection"}).status_code == 409
        assert shop.post(f"{first_path}/invoice", json={}).status_code == 409
        deposit(customer, second_public, second_access)
        invoice = checked(shop.post(f"{second_path}/invoice", json={}), 201)
        assert quantity(shop, oil_filter) == (Decimal("1.5"), 0, Decimal("1.5"))
        assert checked(shop.get(reservation_path)) == []
        assert checked(shop.get(second_parts)) == []
        assert quantity(shop, independent) == (4, 0, 4)
        assert shop.post(f"{second_path}/invoice", json={}).status_code == 409
        assert quantity(shop, oil_filter) == (Decimal("1.5"), 0, Decimal("1.5"))
        movements = history(shop, oil_filter)
        assert {row["movement_type"] for row in movements} == {
            "initial", "reservation_created", "reservation_released", "invoice_sale",
        }
        assert len(movements) == 5
        assert [
            (row["movement_type"], row["work_order_id"], Decimal(row["quantity_delta"]), Decimal(row["balance_after"]))
            for row in movements if row["movement_type"] != "initial"
        ] == [
            ("invoice_sale", second["id"], Decimal("-2"), Decimal("1.5")),
            ("reservation_created", second["id"], Decimal("-2"), Decimal("3.5")),
            ("reservation_released", first["id"], Decimal("2"), Decimal("3.5")),
            ("reservation_created", first["id"], Decimal("-2"), Decimal("3.5")),
        ]
        assert movements[0]["reference_number"] == invoice["invoice_number"]
        assert all(row["reference_number"].startswith("TKL-") for row in movements[1:4])
        times = [datetime.fromisoformat(row["created_at"]) for row in movements]
        assert times == sorted(times, reverse=True)
        assert all(stamp.utcoffset() == timedelta(0) and stamp <= datetime.now(timezone.utc) for stamp in times)
        assert history(other, oil_filter) == []


def test_approved_extra_reserves_until_refund_cancels_unbilled_job(clients):
    shop, _ = clients
    order = create_order(shop, create_vehicle(shop, "RSV-02"), "P0300")
    filter_part = part(shop, "RSV-AIR", 2)
    path, public, access = offer(shop, order, [line(filter_part, 1)], deposit_value="50")
    with TestClient(main.app) as customer:
        checked(customer.post(f"{public}/decision", json={**access, "decision": "approved"}))
        deposit(customer, public, access)
        extra_id = extra(shop, path, **line(filter_part, 1))
        assert quantity(shop, filter_part) == (2, 1, 1)
        for _ in range(2):
            checked(customer.post(f"{public}/extras/{extra_id}/decision", json={**access, "decision": "approved"}))
        assert quantity(shop, filter_part) == (2, 2, 0)
        assert checked(shop.get("/api/inventory/summary"))["out_of_stock_parts"] == 1
        checked(shop.post(f"{path}/cancel-and-refund", json={
            "reason": "Müşteri iptali", "return_unused_parts": False,
        }))
        assert quantity(shop, filter_part) == (2, 0, 2)
        movements = history(shop, filter_part)
        assert [(row["movement_type"], Decimal(row["quantity_delta"])) for row in movements] == [
            ("reservation_released", Decimal("2")), ("reservation_created", Decimal("-1")),
            ("reservation_created", Decimal("-1")), ("initial", Decimal("2")),
        ]


def test_part_reservation_list_shows_each_job_and_respects_stock_permissions(clients):
    shop, employee = clients
    first = create_order(shop, create_vehicle(shop, "RSV-LIST-01"), "P0300")
    second = create_order(shop, create_vehicle(shop, "RSV-LIST-02"), "P0300")
    filter_part = part(shop, "RSV-SHARED", "4.5")
    other_part = part(shop, "RSV-OTHER", 2)
    _, first_public, first_access = offer(shop, first, [line(filter_part, 1), line(other_part, 1)])
    _, second_public, second_access = offer(shop, second, [line(filter_part, "2.5")])
    with TestClient(main.app) as customer:
        checked(customer.post(f"{first_public}/decision", json={**first_access, "decision": "approved"}))
        checked(customer.post(f"{second_public}/decision", json={**second_access, "decision": "approved"}))
        path = f"/api/inventory/parts/{filter_part['id']}/reservations"
        order_parts = f"/api/work-orders/{first['id']}/reserved-parts"
        assert customer.get(path).status_code == 401
        assert customer.get(order_parts).status_code == 401
    assert employee.get(path).status_code == 404
    assert employee.get(order_parts).status_code == 404
    response = shop.get(path)
    assert response.headers["cache-control"] == "private, no-store"
    rows = checked(response)
    assert len(rows) == 2
    assert {(row["vehicle_code"], row["work_order_id"], Decimal(row["quantity"])) for row in rows} == {
        ("RSV-LIST-01", first["id"], Decimal("1")), ("RSV-LIST-02", second["id"], Decimal("2.5")),
    }
    assert all(row["estimate_number"].startswith("TKL-") and row["vehicle_brand"] == "Test" for row in rows)
    order_response = shop.get(order_parts)
    assert order_response.headers["cache-control"] == "private, no-store"
    expected = [
        {"part_id": item["id"], "name": item["name"], "sku": item["sku"], "unit": "piece", "quantity": "1.00"}
        for item in (other_part, filter_part)
    ]
    assert checked(order_response) == expected

    _, invite = create_invite(shop, "shop2@example.com", "advisor")
    checked(employee.post("/api/team/accept", json=invite))
    assert checked(employee.get(path)) == rows
    assert checked(employee.get(order_parts)) == expected
    member = checked(shop.get("/api/team/members"))[0]
    assert shop.patch(f"/api/team/members/{member['id']}", json={"role": "mechanic"}).status_code == 204
    assert employee.get(path).status_code == 403
    assert checked(employee.get(order_parts)) == expected
