from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID

from fastapi.testclient import TestClient

from app import main, models
from test_financial_pdf import pdf_pages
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
    other_invoice = checked(owner.post(f"/api/work-orders/{other_order['id']}/invoice", json=invoice_payload), 201)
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
    assert TestClient(main.app).get(f"{api}/pdf").status_code == 401
    assert outsider.get(f"{api}/pdf").status_code == 404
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

    pdf = "\n".join(pdf_pages(owner.get(f"{api}/pdf"), "vehicle-history-HISTORY-01"))
    for value in (
        "Araç geçmişi", "Servis geçmişi", "İş emirleri", "Faturalar", "Servis randevusu", "Kontrol raporu",
        "Yağ değişimi", "Ateşleme arızası", "P0300", invoice["invoice_number"],
        "1.200,00 TRY", "Ödenen 200,00 TRY", "Kalan bakiye 1.000,00 TRY",
    ):
        assert value in pdf
    assert all(value not in pdf for value in (other_invoice["invoice_number"], "P0299", "Diğer aracın arızası", "Arşiv"))

    checked(owner.post(f"{invoice_api}/payments", json={"method": "cash", "amount": "1000"}), 201)
    checked(owner.post(f"{order_api}/deliver"))
    checked(owner.patch(f"/api/vehicles/{vehicle}/archive", json={"archived": True}))
    archived = checked(owner.get(api))
    assert archived["vehicle"]["archived_at"]
    assert archived["work_orders"][0]["delivered_at"]
    assert any(event["kind"] == "delivered" for event in archived["events"])
    assert Decimal(archived["invoices"][0]["balance_due"]) == 0
    assert len(archived["work_orders"]) == len(archived["invoices"]) == 1
    pdf = "\n".join(pdf_pages(owner.get(f"{api}/pdf"), "vehicle-history-HISTORY-01"))
    assert all(value in pdf for value in ("Arşiv", "Araç teslim edildi", invoice["invoice_number"], "Kalan bakiye 0,00 TRY"))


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
    pdf = "\n".join(pdf_pages(employee.get(f"{api}/pdf"), "vehicle-history-HISTORY-TEAM"))
    assert "İş emirleri" in pdf and "P0299" in pdf
    assert "Faturalar" not in pdf and invoice["invoice_number"] not in pdf

    member = checked(owner.get("/api/team/members"))[0]
    assert owner.patch(f"/api/team/members/{member['id']}", json={"role": "advisor"}).status_code == 204
    assert checked(employee.get(api))["invoices"][0]["id"] == invoice["id"]
    pdf = "\n".join(pdf_pages(employee.get(f"{api}/pdf?language=en"), "vehicle-history-HISTORY-TEAM"))
    assert all(value in pdf for value in ("Service history", "Work orders", "Invoices", invoice["invoice_number"], "60.00 TRY"))


def test_empty_vehicle_history(clients):
    owner, _ = clients
    vehicle = create_vehicle(owner, "HISTORY-EMPTY")
    history = checked(owner.get(f"/api/vehicles/{vehicle}/history"))
    assert history["vehicle"]["id"] == vehicle
    assert history["events"] == history["work_orders"] == history["invoices"] == []
    pdf = "\n".join(pdf_pages(owner.get(f"/api/vehicles/{vehicle}/history/pdf"), "vehicle-history-HISTORY-EMPTY"))
    assert all(value in pdf for value in ("henüz kayıt yok", "iş emri yok", "fatura yok"))


def test_vehicle_history_pdf_preserves_long_technical_notes(clients):
    owner, _ = clients
    vehicle = create_vehicle(owner, "HISTORY-LONG")
    notes = "\n".join(
        f"Ölçüm {index:03d} - Ön sağ sıcaklık < 20 °C & araç rölantide."
        for index in range(1, 110)
    )
    order = create_order(owner, vehicle, "P0300", status="completed", mileage=120_000, actions=notes, result="Son kontrol başarılı.")
    invoice = checked(owner.post(f"/api/work-orders/{order['id']}/invoice", json={
        "line_items": [{"item_type": "labor", "description": "Ölçüm", "quantity": 1, "unit_price": 350, "tax_rate": 10}],
    }), 201)
    pages = pdf_pages(owner.get(f"/api/vehicles/{vehicle}/history/pdf"), "vehicle-history-HISTORY-LONG")
    assert len(pages) > 1
    assert "Ölçüm 001 - Ön sağ sıcaklık < 20 °C & araç rölantide." in pages[0]
    assert all(value in pages[-1] for value in ("Ölçüm 109", "Son kontrol başarılı.", invoice["invoice_number"], "385,00 TRY"))
    assert all(f"Sayfa {index}" in page for index, page in enumerate(pages, 1))


def test_vehicle_history_date_range_filters_each_record_by_its_own_date(clients):
    owner, outsider = clients
    vehicle = create_vehicle(owner, "HISTORY-DATES")
    before = create_order(owner, vehicle, "P0299", status="completed", diagnosis="Önceki iş emri")
    selected = create_order(owner, vehicle, "P0300", status="completed", diagnosis="Seçilen iş emri")
    after = create_order(owner, vehicle, "P0420", status="completed", diagnosis="Sonraki iş emri")
    line = {"item_type": "labor", "description": "Bakım", "quantity": 1, "unit_price": 350}
    selected_invoice = checked(owner.post(f"/api/work-orders/{before['id']}/invoice", json={"line_items": [line]}), 201)
    excluded_invoice = checked(owner.post(f"/api/work-orders/{selected['id']}/invoice", json={"line_items": [line]}), 201)
    inspection = checked(owner.post(f"/api/work-orders/{before['id']}/inspection"), 201)
    reminder = checked(owner.post("/api/maintenance-reminders", json={
        "vehicle_id": vehicle, "title": "Aralık içindeki hatırlatma", "due_mileage": 30_000,
    }), 201)
    # The requested Istanbul day spans 21:00 UTC on the previous day until 21:00 UTC.
    start = datetime(2026, 12, 14, 21, tzinfo=timezone.utc)
    end = start + timedelta(days=1)
    just_before = start - timedelta(microseconds=1)
    just_inside = end - timedelta(microseconds=1)
    appointment = checked(owner.post("/api/appointments", json={
        "vehicle_id": vehicle,
        "scheduled_start": start.isoformat(), "scheduled_end": (start + timedelta(hours=1)).isoformat(),
        "service_type": "Aralık içindeki randevu", "customer_complaint": "Periyodik bakım",
    }), 201)

    with main.SessionLocal.begin() as db:
        before_record = db.get(models.WorkOrder, UUID(before["id"]))
        before_record.created_at = just_before
        before_record.completed_at = start
        before_record.delivered_at = end
        selected_record = db.get(models.WorkOrder, UUID(selected["id"]))
        selected_record.created_at = start
        selected_record.completed_at = end
        after_record = db.get(models.WorkOrder, UUID(after["id"]))
        after_record.created_at = end
        after_record.completed_at = end
        db.get(models.Invoice, UUID(selected_invoice["id"])).issued_at = just_inside
        db.get(models.Invoice, UUID(excluded_invoice["id"])).issued_at = end
        report = db.get(models.InspectionReport, UUID(inspection["id"]))
        report.created_at = just_before
        report.completed_at = start
        reminder_record = db.get(models.MaintenanceReminder, UUID(reminder["id"]))
        reminder_record.created_at = just_before
        reminder_record.completed_at = just_inside

    api = f"/api/vehicles/{vehicle}/history"
    filters = {"start_date": "2026-12-15", "end_date": "2026-12-15"}
    for archived in (False, True):
        if archived:
            checked(owner.patch(f"/api/vehicles/{vehicle}/archive", json={"archived": True}))
        data = checked(owner.get(api, params=filters))
        assert bool(data["vehicle"]["archived_at"]) == archived
        assert [row["id"] for row in data["work_orders"]] == [selected["id"]]
        assert [row["id"] for row in data["invoices"]] == [selected_invoice["id"]]
        assert {(row["kind"], row["id"]) for row in data["events"]} == {
            ("repair_completed", before["id"]), ("inspection", inspection["id"]),
            ("reminder", reminder["id"]), ("appointment", appointment["id"]),
        }
        pdf = "\n".join(pdf_pages(owner.get(f"{api}/pdf", params=filters), "vehicle-history-HISTORY-DATES"))
        assert (" · Arşiv" in pdf) == archived
        for value in (
            "Başlangıç tarihi 15.12.2026", "Bitiş tarihi 15.12.2026", "Seçilen iş emri",
            "Onarım tamamlandı", "Kontrol raporu", "Aralık içindeki hatırlatma", "Aralık içindeki randevu",
            selected_invoice["invoice_number"], "P0300",
        ):
            assert value in pdf
        for value in ("Araç teslim edildi", "P0299", "P0420", excluded_invoice["invoice_number"]):
            assert value not in pdf

    from_only = checked(owner.get(api, params={"start_date": filters["start_date"]}))
    until_only = checked(owner.get(api, params={"end_date": filters["end_date"]}))
    assert [row["id"] for row in from_only["work_orders"]] == [after["id"], selected["id"]]
    assert [row["id"] for row in until_only["work_orders"]] == [selected["id"], before["id"]]
    empty = checked(owner.get(api, params={"start_date": "2026-12-17"}))
    assert empty["events"] == empty["work_orders"] == empty["invoices"] == []
    pdf = "\n".join(pdf_pages(owner.get(f"{api}/pdf", params={
        "language": "en", "start_date": "2026-12-17",
    }), "vehicle-history-HISTORY-DATES"))
    assert "Start date 17/12/2026" in pdf and pdf.count("No records in this date range.") == 3
    for path in (api, f"{api}/pdf"):
        assert outsider.get(path, params=filters).status_code == 404
        assert owner.get(path, params={"start_date": "2026-12-16", "end_date": "2026-12-15"}).status_code == 422
        assert owner.get(path, params={"start_date": "2026-02-30"}).status_code == 422
