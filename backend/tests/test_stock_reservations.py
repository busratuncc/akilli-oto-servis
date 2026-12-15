from csv import DictReader
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from io import StringIO
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

from fastapi.testclient import TestClient

from app import main, models, scheduling
from test_financial_pdf import pdf_pages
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


def csv_totals(rows):
    return {
        row["unit"]: [Decimal(row[field]) for field in ("total_incoming", "total_outgoing", "total_reserved", "total_returned")]
        for row in rows if row["row_type"] == "summary"
    }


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


def test_stock_movement_filters_and_csv_use_the_same_istanbul_dates_and_order(clients):
    shop, other = clients
    vehicle = create_vehicle(shop, "STOCK-CSV")
    order = create_order(shop, vehicle, "P0300")
    unrelated = create_order(shop, vehicle, "P0300")
    item = part(shop, "CSV-FILTER", 4)
    unrelated_part = part(shop, "CSV-OTHER", 4)
    for work_order in (order, unrelated):
        path, public, token = offer(
            shop, work_order, [line(item, 1), line(unrelated_part, 1)], deposit_value="50",
        )
        with TestClient(main.app) as customer:
            checked(customer.post(f"{public}/decision", json={**token, "decision": "approved"}))
            deposit(customer, public, token)
        checked(shop.post(f"{path}/invoice", json={}), 201)
        checked(shop.post(f"{path}/cancel-and-refund", json={
            "reason": "=Örnek iade", "return_unused_parts": True,
        }))

    base = "/api/inventory/movements"
    target = next(row for row in history(shop, item) if row["work_order_id"] == order["id"] and row["reference_type"] == "invoice_refund")
    midnight = datetime(2026, 12, 14, 21, tzinfo=timezone.utc)
    with main.SessionLocal.begin() as db:
        original = db.get(models.StockMovement, UUID(target["id"]))
        original.created_at = midnight
        for created_at in (midnight - timedelta(microseconds=1), midnight + timedelta(hours=23),
                           midnight + timedelta(days=1)):
            db.add(models.StockMovement(
                part_id=original.part_id, movement_type=original.movement_type, quantity_delta=original.quantity_delta,
                balance_after=original.balance_after, reference_type=original.reference_type, reference_id=original.reference_id,
                created_at=created_at, notes=original.notes,
            ))
    filters = {
        "part_id": item["id"], "work_order_id": order["id"], "movement_type": "invoice_refund",
        "start_date": "2026-12-15", "end_date": "2026-12-15",
    }
    all_results = checked(shop.get(base, params=filters))
    assert len(all_results) == 2
    assert [datetime.fromisoformat(row["created_at"]) for row in all_results] == [
        midnight + timedelta(hours=23), midnight,
    ]
    first = checked(shop.get(f"{base}/page", params={**filters, "limit": 1}))
    second = checked(shop.get(f"{base}/page", params={**filters, "limit": 1, "offset": first["next_offset"]}))
    assert first["next_offset"] == 1 and second["next_offset"] is None
    assert first["totals"] == second["totals"]
    assert [{
        "unit": row["unit"], **{field: Decimal(row[field]) for field in ("incoming", "outgoing", "reserved", "returned")}
    } for row in first["totals"]] == [{"unit": "piece", "incoming": 0, "outgoing": 0, "reserved": 0, "returned": 2}]
    paged_results = first["items"] + second["items"]
    assert [row["id"] for row in paged_results] == [row["id"] for row in all_results]
    assert all((row["part_sku"], row["part_name"], row["part_unit"]) == (item["sku"], item["name"], "piece") for row in paged_results)
    assert checked(shop.get(base, params={**filters, "movement_type": "stock_in"})) == []

    export = f"{base}/export.csv"
    response = shop.get(export, params=filters)
    assert response.status_code == 200
    assert response.headers["content-type"] == "text/csv; charset=utf-8"
    assert response.headers["content-disposition"] == 'attachment; filename="stok-hareketleri.csv"'
    assert response.headers["cache-control"] == "private, no-store"
    assert response.content.startswith(b"\xef\xbb\xbf")
    csv_rows = list(DictReader(StringIO(response.content.decode("utf-8-sig"))))
    assert [row["row_type"] for row in csv_rows] == ["movement", "movement", "summary"]
    assert csv_totals(csv_rows) == {"piece": [0, 0, 0, 2]}
    exported = [row for row in csv_rows if row["row_type"] == "movement"]
    assert len(exported) == 2
    assert exported[-1]["date_istanbul"] == "2026-12-15T00:00:00+03:00"
    assert all(row["sku"] == item["sku"] and row["work_order"] == f"SE-{order['id'][:6].upper()}" for row in exported)
    assert all(row["movement_type"] == "invoice_refund" and row["notes"] == "'=Örnek iade" for row in exported)
    assert [row["reference_number"] for row in exported] == [row["reference_number"] for row in all_results]

    across_parts = {"work_order_id": order["id"], "movement_type": "invoice_refund"}
    overview = checked(shop.get(f"{base}/page", params=across_parts))
    assert {row["part_id"] for row in overview["items"]} == {item["id"], unrelated_part["id"]}
    assert all(row["work_order_id"] == order["id"] for row in overview["items"])
    overview_csv = list(DictReader(StringIO(shop.get(export, params=across_parts).content.decode("utf-8-sig"))))
    overview_movements = [row for row in overview_csv if row["row_type"] == "movement"]
    assert {row["sku"] for row in overview_movements} == {item["sku"], unrelated_part["sku"]}
    assert len(overview_movements) == len(overview["items"])
    assert csv_totals(overview_csv) == {"piece": [0, 0, 0, 5]}
    assert checked(other.get(f"{base}/page", params=across_parts))["items"] == []
    assert not list(DictReader(StringIO(other.get(export, params=across_parts).content.decode("utf-8-sig"))))

    for path in (base, f"{base}/page", export):
        assert TestClient(main.app).get(path, params=filters).status_code == 401
        assert shop.get(path, params={**filters, "start_date": "2026-12-16"}).status_code == 422
        assert shop.get(path, params={**filters, "movement_type": "invalid"}).status_code == 422
    assert checked(other.get(f"{base}/page", params=filters))["items"] == []
    assert not list(DictReader(StringIO(other.get(export, params=filters).content.decode("utf-8-sig"))))
    _, invite = create_invite(shop, "shop2@example.com", "advisor")
    checked(other.post("/api/team/accept", json=invite))
    assert other.get(export, params=filters).content == response.content
    pdf_export = f"{base}/export.pdf"
    assert other.get(pdf_export, params=filters).status_code == 200
    member = checked(shop.get("/api/team/members"))[0]
    assert shop.patch(f"/api/team/members/{member['id']}", json={"role": "mechanic"}).status_code == 204
    assert other.get(export, params=filters).status_code == 403
    assert other.get(pdf_export, params=filters).status_code == 403
    pdf = "\n".join(pdf_pages(shop.get(pdf_export, params=filters), "stok-hareketleri"))
    assert all(value in pdf for value in (
        "Stok hareketleri", "Başlangıç 15.12.2026", "Bitiş 15.12.2026", "2 hareket",
        "İptalde stoğa döndü", "Hareket özeti", "Geri dönen", "2,00", "00:00", "23:00", item["sku"],
        f"SE-{order['id'][:6].upper()}", all_results[0]["reference_number"],
    ))
    assert unrelated_part["sku"] not in pdf and f"SE-{unrelated['id'][:6].upper()}" not in pdf
    assert "No stock movements match these filters." in "\n".join(pdf_pages(
        shop.get(pdf_export, params={**filters, "movement_type": "stock_in", "language": "en"}), "stok-hareketleri",
    ))
    assert TestClient(main.app).get(pdf_export, params=filters).status_code == 401
    assert shop.get(pdf_export, params={**filters, "start_date": "2026-12-16"}).status_code == 422


def test_stock_movement_pdf_repeats_headers_and_includes_rows_beyond_first_page(clients):
    shop, other = clients
    item = part(shop, "PDF-STOCK", 1)
    part(other, "OTHER-PRIVATE-STOCK", 5)
    with main.SessionLocal.begin() as db:
        db.add_all([
            models.StockMovement(
                part_id=UUID(item["id"]), movement_type="stock_in", quantity_delta=Decimal("1"),
                balance_after=Decimal(i + 1), created_at=datetime(2026, 12, 15, tzinfo=timezone.utc) + timedelta(minutes=i),
                notes=f"Ölçüm kaydı {i:03d} " + "çok uzun satır " * (260 if i == 43 else 0),
            )
            for i in range(1, 109)
        ])
    pages = pdf_pages(shop.get("/api/inventory/movements/export.pdf"), "stok-hareketleri")
    pdf = "\n".join(pages)
    assert len(pages) > 2
    assert "109 hareket" in pages[0]
    assert "Ölçüm kaydı 108" in pages[0]
    assert "Ölçüm kaydı 001" in pages[-1]
    assert all("Tarih ve saat" in page and f"Sayfa {index}" in page for index, page in enumerate(pages, 1))
    assert "OTHER-PRIVATE-STOCK" not in pdf


def test_stock_movement_totals_separate_units_and_movement_types(clients):
    shop, _ = clients
    oil = checked(shop.post("/api/inventory/parts", json={
        "sku": "OIL-TOTAL", "name": "Motor yağı", "unit": "liter", "initial_quantity": "8.5",
    }), 201)
    item = part(shop, "PIECE-TOTAL", 10)
    order = create_order(shop, create_vehicle(shop, "TOTAL-01"), "P0300")
    cancelled = create_order(shop, create_vehicle(shop, "TOTAL-02"), "P0300")
    path, public, access = offer(shop, order, [line(item, 2), line(oil, "2.5")], deposit_value="50")
    _, cancel_public, cancel_access = offer(shop, cancelled, [line(item, 3)], deposit_value="50")
    with TestClient(main.app) as customer:
        checked(customer.post(f"{public}/decision", json={**access, "decision": "approved"}))
        deposit(customer, public, access)
        checked(customer.post(f"{cancel_public}/decision", json={**cancel_access, "decision": "approved"}))
    checked(shop.post(f"/api/inventory/parts/{item['id']}/movements", json={"movement_type": "stock_in", "quantity": "4"}), 201)
    checked(shop.post(f"/api/inventory/parts/{oil['id']}/movements", json={"movement_type": "stock_out", "quantity": "1.25"}), 201)
    checked(shop.patch(f"/api/work-orders/{cancelled['id']}", json={"status": "cancelled"}))
    checked(shop.post(f"{path}/invoice", json={}), 201)
    checked(shop.post(f"{path}/cancel-and-refund", json={
        "reason": "Parçalar kullanılmadı", "return_unused_parts": True,
    }))

    base = "/api/inventory/movements"
    page = checked(shop.get(f"{base}/page", params={"limit": 1}))
    assert len(page["items"]) == 1
    assert {row["unit"]: [Decimal(row[field]) for field in ("incoming", "outgoing", "reserved", "returned")]
            for row in page["totals"]} == {
        "piece": [14, 2, 5, 5],
        "liter": [Decimal("8.5"), Decimal("3.75"), Decimal("2.5"), Decimal("2.5")],
    }
    csv_rows = list(DictReader(StringIO(shop.get(f"{base}/export.csv").content.decode("utf-8-sig"))))
    assert csv_totals(csv_rows) == {
        row["unit"]: [Decimal(row[field]) for field in ("incoming", "outgoing", "reserved", "returned")]
        for row in page["totals"]
    }
    assert [row["unit"] for row in csv_rows[-2:]] == ["liter", "piece"]
    assert all(not row["sku"] for row in csv_rows[-2:])
    empty = checked(shop.get(f"{base}/page", params={"part_id": item["id"], "start_date": "2999-12-31"}))
    assert empty["totals"] == []
    assert not list(DictReader(StringIO(shop.get(f"{base}/export.csv", params={
        "part_id": item["id"], "start_date": "2999-12-31",
    }).content.decode("utf-8-sig"))))
    pdf = "\n".join(pdf_pages(shop.get(f"{base}/export.pdf?language=en"), "stok-hareketleri"))
    assert all(value in pdf for value in ("Movement summary", "Total in", "Total out", "14.00", "8.50", "3.75", "5.00", "litres", "pcs"))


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
