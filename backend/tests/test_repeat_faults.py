import csv
from datetime import datetime, timedelta, timezone
from io import BytesIO, StringIO
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader

from app import main, models
from test_financial_pdf import pdf_pages
from test_team_and_photos import checked, create_invite
from test_work_order_review import clients, create_order, create_vehicle  # noqa: F401

NO_WARRANTY_DECISIONS = {"covered": 0, "partial": 0, "not_covered": 0, "under_review": 0, "unrecorded": 0}


def set_times(order, created, completed=None):
    with main.SessionLocal.begin() as db:
        record = db.get(models.WorkOrder, UUID(order["id"]))
        record.created_at = created
        record.completed_at = completed


def distribution_widths(response, *, track_y=17):
    widths = [
        float(operands[2])
        for operands, operator in PdfReader(BytesIO(response.content)).pages[0].get_contents().operations
        if operator == b"re" and operands[1] == track_y and operands[3] == 8
    ]
    track, *segments = widths
    return [segment / track for segment in segments]


def test_repeat_faults_match_vehicle_code_and_previous_completion_window(clients):
    owner, outsider = clients
    vehicle = create_vehicle(owner, "RF-001")
    other_vehicle = create_vehicle(owner, "RF-002")
    now = datetime.now(timezone.utc) - timedelta(minutes=1)
    cutoff = now - timedelta(days=30)
    old = create_order(owner, vehicle, "P0300", status="completed")
    set_times(old, cutoff - timedelta(days=1), cutoff - timedelta(microseconds=1))
    boundary = create_order(owner, vehicle, "P0300", status="completed")
    set_times(boundary, cutoff - timedelta(days=1), cutoff)
    previous = create_order(owner, vehicle, "P0300", status="completed", mileage=80000, diagnosis="Bobin arızası")
    set_times(previous, now - timedelta(days=14), now - timedelta(days=12))
    wrong_code = create_order(owner, vehicle, "P0420", status="completed")
    set_times(wrong_code, now - timedelta(days=4), now - timedelta(days=3))
    open_order = create_order(owner, vehicle, "P0300", status="repairing")
    set_times(open_order, now - timedelta(days=4))
    another_vehicle = create_order(owner, other_vehicle, "P0300", status="completed")
    set_times(another_vehicle, now - timedelta(days=4), now - timedelta(days=3))
    opened_after = create_order(owner, vehicle, "P0300", status="completed")
    set_times(opened_after, now + timedelta(seconds=1), now + timedelta(seconds=1))
    current = create_order(owner, vehicle, "P0300", mileage=80400)
    set_times(current, now)

    preview = f"/api/vehicles/{vehicle}/repeat-faults"
    path = f"/api/work-orders/{current['id']}/repeat-fault"
    assert outsider.get(preview, params={"codes": "P0300"}).status_code == 404
    assert outsider.get(path).status_code == 404
    assert TestClient(main.app).get(path).status_code == 401
    assert owner.get(preview, params={"codes": "invalid"}).status_code == 422
    assert [row["id"] for row in checked(owner.get(preview, params=[("codes", "p0300"), ("codes", "U0100")]))] == [
        opened_after["id"], previous["id"],
    ]
    data = checked(owner.get(path))
    assert data["review"] is None
    assert [row["id"] for row in data["candidates"]] == [previous["id"], boundary["id"]]
    assert data["candidates"][0]["matched_codes"] == ["P0300"]
    assert data["candidates"][0]["mileage"] == 80000
    assert data["candidates"][0]["diagnosis"] == "Bobin arızası"

    for invalid in (current, old, wrong_code, open_order, another_vehicle, opened_after):
        rejected = owner.put(path, json={"previous_order_id": invalid["id"], "decision": "confirmed", "version": None})
        assert rejected.status_code == 422
    payload = {"previous_order_id": previous["id"], "decision": "confirmed", "version": None}
    assert outsider.put(path, json=payload).status_code == 404
    review = checked(owner.put(path, json=payload))
    assert review["decision"] == "confirmed" and review["matched_codes"] == ["P0300"]
    assert checked(owner.put(path, json=payload)) == review
    changed = {**payload, "decision": "separate"}
    assert owner.put(path, json=changed).status_code == 409
    updated = checked(owner.put(path, json={**changed, "version": review["reviewed_at"]}))
    assert updated["decision"] == "separate"

    checked(owner.patch(f"/api/vehicles/{vehicle}/archive", json={"archived": True}))
    assert checked(owner.get(path))["review"] == updated
    assert owner.get(preview, params={"codes": "P0300"}).status_code == 409


def test_repeat_fault_review_can_be_recorded_by_mechanic_but_not_advisor(clients):
    owner, employee = clients
    vehicle = create_vehicle(owner, "RF-TEAM")
    prior = create_order(owner, vehicle, "P0300", status="completed")
    now = datetime.now(timezone.utc)
    set_times(prior, now - timedelta(days=3), now - timedelta(days=2))
    order = create_order(owner, vehicle, "P0300")
    path = f"/api/work-orders/{order['id']}/repeat-fault"
    payload = {"previous_order_id": prior["id"], "decision": "confirmed", "version": None}
    _, invitation = create_invite(owner, "shop2@example.com", "advisor")
    checked(employee.post("/api/team/accept", json=invitation))
    assert checked(employee.get(path))["candidates"][0]["id"] == prior["id"]
    assert employee.put(path, json=payload).status_code == 403

    member = checked(owner.get("/api/team/members"))[0]
    assert owner.patch(f"/api/team/members/{member['id']}", json={"role": "mechanic"}).status_code == 204
    review = checked(employee.put(path, json=payload))
    assert checked(owner.get(path))["review"] == review
    with main.SessionLocal() as db:
        record = db.get(models.RepeatFaultReview, UUID(order["id"]))
        assert db.get(models.User, record.reviewer_id).email == "shop2@example.com"
    changed = checked(employee.patch(f"/api/work-orders/{order['id']}", json={"dtc_codes": [{"code": "P0420"}]}))
    assert changed["dtc_codes"][0]["code"] == "P0420"
    assert checked(owner.get(path)) == {"candidates": [], "review": review}


def test_links_earlier_same_vehicle_repair_without_obd_and_records_repeat_reason(clients):
    owner, employee = clients
    vehicle = create_vehicle(owner, "RF-MANUAL")
    other_vehicle = create_vehicle(owner, "RF-OTHER")
    now = datetime.now(timezone.utc)
    previous = create_order(owner, vehicle, "P0300", status="completed", dtc_codes=[], actions="Bobin yenilendi")
    set_times(previous, now - timedelta(days=70), now - timedelta(days=69))
    legacy = create_order(owner, vehicle, "P0300", status="completed")
    set_times(legacy, now - timedelta(days=90))
    open_order = create_order(owner, vehicle, "P0300")
    set_times(open_order, now - timedelta(days=5))
    late = create_order(owner, vehicle, "P0300", status="completed")
    set_times(late, now - timedelta(days=1), now + timedelta(hours=1))
    unrelated = create_order(owner, other_vehicle, "P0300", status="completed")
    set_times(unrelated, now - timedelta(days=5), now - timedelta(days=4))
    current = create_order(owner, vehicle, "P0300", dtc_codes=[], symptoms="Yük altında tekleme")
    set_times(current, now)
    path = f"/api/work-orders/{current['id']}/repeat-fault"
    assert checked(owner.get(path)) == {"candidates": [], "review": None}

    reason = "Bobin soketindeki gevşek pin yük altında teması kesiyor."
    payload = {"previous_order_id": previous["id"], "decision": "confirmed", "version": None, "repeat_reason": f" {reason} "}
    for invalid in (current, open_order, late, unrelated):
        assert owner.put(path, json={**payload, "previous_order_id": invalid["id"]}).status_code == 422
    assert owner.put(path, json={**payload, "repeat_reason": "  "}).status_code == 422
    assert owner.put(path, json={**payload, "decision": "separate"}).status_code == 422
    assert owner.put(path, json={**payload, "repeat_reason": "x" * 2001}).status_code == 422

    _, invitation = create_invite(owner, "shop2@example.com", "mechanic")
    checked(employee.post("/api/team/accept", json=invitation))
    saved = checked(employee.put(path, json=payload))
    assert (saved["previous_order_id"], saved["matched_codes"], saved["repeat_reason"]) == (previous["id"], [], reason)
    assert checked(employee.put(path, json=payload)) == saved

    edited_reason = "Hasarlı soket pimi temas kaybına neden olmuş."
    assert employee.put(path, json={**payload, "repeat_reason": edited_reason}).status_code == 409
    edit = {**payload, "version": saved["reviewed_at"], "repeat_reason": edited_reason}
    updated = checked(employee.put(path, json=edit))
    assert checked(owner.get(path))["review"] == updated
    assert updated["repeat_reason"] == edited_reason

    relinked = checked(employee.put(path, json={
        **edit, "version": updated["reviewed_at"], "previous_order_id": legacy["id"],
    }))
    assert relinked["previous_order_id"] == legacy["id"]
    assert checked(owner.get(path))["review"] == relinked


def test_quality_lists_confirmed_returns_with_a_delivery_or_completion_clock(clients):
    owner, outsider = clients
    vehicle = create_vehicle(owner, "RF-QUALITY")
    # The UTC dates of handover and return differ by two days. In Istanbul they differ by one.
    completed = datetime(2026, 10, 9, 17, tzinfo=timezone.utc)
    handed_over = datetime(2026, 10, 9, 22, tzinfo=timezone.utc)
    returned = datetime(2026, 10, 11, 8, tzinfo=timezone.utc)
    previous = create_order(owner, vehicle, "P0300", status="completed", actions="Bobin yenilendi.", diagnosis="Bobin arızası")
    set_times(previous, completed - timedelta(hours=4), completed)
    with main.SessionLocal.begin() as db:
        db.get(models.WorkOrder, UUID(previous["id"])).delivered_at = handed_over

    def return_order(at, previous_id, *, reason=None, decision="confirmed"):
        order = create_order(owner, vehicle, "P0300", customer_complaint="Yük altında tekrar tekliyor.")
        set_times(order, at)
        checked(owner.put(f"/api/work-orders/{order['id']}/repeat-fault", json={
            "previous_order_id": previous_id, "decision": decision, "version": None, "repeat_reason": reason,
        }))
        return order

    linked = return_order(returned, previous["id"], reason="Bobin soketi gevşek.")
    separate = return_order(returned + timedelta(hours=1), previous["id"], decision="separate")
    cancelled = return_order(returned + timedelta(hours=2), previous["id"], reason="İptal edilen dönüş.")
    checked(owner.patch(f"/api/work-orders/{cancelled['id']}", json={"status": "cancelled"}))
    earlier_repair = create_order(owner, vehicle, "P0300", status="completed")
    set_times(earlier_repair, returned - timedelta(days=3), returned)
    same_day = return_order(returned + timedelta(hours=4), earlier_repair["id"])
    legacy_repair = create_order(owner, vehicle, "P0300", status="completed")
    set_times(legacy_repair, returned - timedelta(days=60))
    legacy_return = return_order(returned + timedelta(days=1), legacy_repair["id"], reason="Eski kablo hasarı.")
    checked(owner.patch(f"/api/vehicles/{vehicle}/archive", json={"archived": True}))

    endpoint = "/api/quality/repeat-repairs"
    assert TestClient(main.app).get(endpoint).status_code == 401
    no_returns = {
        "vehicle_count": 0, "average_days_to_return": None, "measured_returns": 0,
        "reason_recorded_count": 0, "reason_missing_count": 0,
        "warranty_counts": NO_WARRANTY_DECISIONS,
    }
    assert checked(outsider.get(endpoint)) == {"rows": [], "has_more": False, "summary": no_returns}
    assert owner.get(endpoint, params={"limit": 0}).status_code == 422
    response = owner.get(endpoint)
    assert response.headers["cache-control"] == "private, no-store"
    data = checked(response)
    first, second, third = data["rows"]
    assert data["summary"] == {
        "vehicle_count": 1, "average_days_to_return": 0.5, "measured_returns": 2,
        "reason_recorded_count": 2, "reason_missing_count": 1,
        "warranty_counts": {**NO_WARRANTY_DECISIONS, "unrecorded": 3},
    }
    assert [row["work_order_id"] for row in (first, second, third)] == [legacy_return["id"], same_day["id"], linked["id"]]
    assert all(row["work_order_id"] not in {cancelled["id"], separate["id"]} for row in (first, second, third))
    assert (first["days_to_return"], first["return_clock"], first["repeat_reason"]) == (None, None, "Eski kablo hasarı.")
    assert (second["days_to_return"], second["return_clock"], second["repeat_reason"]) == (0, "repair_completion", None)
    assert second["reason_recorded_at"] is None
    assert (third["days_to_return"], third["return_clock"], third["repeat_reason"]) == (1, "delivery", "Bobin soketi gevşek.")
    assert third["vehicle_code"] == "RF-QUALITY"
    assert (third["previous_order_id"], third["previous_diagnosis"], third["previous_actions"]) == (
        previous["id"], "Bobin arızası", "Bobin yenilendi.",
    )
    assert checked(owner.get(endpoint, params={"limit": 2})) == {
        "rows": [first, second], "has_more": True, "summary": data["summary"],
    }
    assert checked(owner.get(endpoint, params={"offset": 2, "limit": 2})) == {
        "rows": [third], "has_more": False, "summary": data["summary"],
    }

    unfiltered_csv = owner.get(f"{endpoint}/export.csv", params={"vehicle_id": vehicle})
    assert unfiltered_csv.status_code == 200
    assert unfiltered_csv.headers["content-disposition"] == 'attachment; filename="kalite-takibi-arac-RF-QUALITY.csv"'
    unfiltered_rows = list(csv.reader(StringIO(unfiltered_csv.content.decode("utf-8-sig"))))
    unfiltered_summary = {row[0]: row[1] for row in unfiltered_rows[unfiltered_rows.index([]) + 1:]}
    assert unfiltered_summary["Nedeni kaydedilen iş oranı (%)"] == "66.7"
    assert unfiltered_summary["Nedeni kaydedilmeyen iş oranı (%)"] == "33.3"
    unfiltered_pdf_response = owner.get(f"{endpoint}/export.pdf", params={"vehicle_id": vehicle})
    unfiltered_pdf = " ".join(" ".join(pdf_pages(unfiltered_pdf_response, "kalite-takibi-arac-RF-QUALITY")).split())
    assert "2 · %66,7 1 · %33,3" in unfiltered_pdf
    assert distribution_widths(unfiltered_pdf_response) == pytest.approx([2 / 3, 1 / 3])

    for status, expected_rows, recorded, missing, status_label, average in (
        ("recorded", [first, third], 2, 0, "Kaydedildi", 1),
        ("missing", [second], 0, 1, "Kaydedilmedi", 0),
    ):
        filters = {"reason_status": status, "vehicle_id": vehicle, "limit": 1}
        filtered = checked(owner.get(endpoint, params=filters))
        assert filtered["rows"] == expected_rows[:1]
        assert filtered["has_more"] == (len(expected_rows) > 1)
        assert filtered["summary"] == {
            "vehicle_count": 1, "average_days_to_return": average, "measured_returns": 1,
            "reason_recorded_count": 2, "reason_missing_count": 1,
            "warranty_counts": {**NO_WARRANTY_DECISIONS, "unrecorded": len(expected_rows)},
        }
        assert checked(outsider.get(endpoint, params=filters))["summary"] == no_returns

        expected_codes = [f"SE-{row['work_order_id'][:6].upper()}" for row in expected_rows]
        filename = f"kalite-takibi-arac-RF-QUALITY-neden-{status_label.lower()}"
        exported = owner.get(f"{endpoint}/export.csv", params=filters)
        assert exported.status_code == 200
        assert exported.headers["content-disposition"] == f'attachment; filename="{filename}.csv"'
        csv_rows = list(csv.reader(StringIO(exported.content.decode("utf-8-sig"))))
        assert [row[2] for row in csv_rows[1:] if row and row[2]] == expected_codes
        csv_summary = {row[0]: row[1] for row in csv_rows[csv_rows.index([]) + 1:]}
        assert csv_summary["Toplam iş sayısı"] == str(len(expected_rows))
        assert csv_summary["Tekrar nedeni durumu"] == status_label
        assert csv_summary["Nedeni kaydedilen işler"] == str(recorded)
        assert csv_summary["Nedeni kaydedilmeyen işler"] == str(missing)
        recorded_rate, missing_rate = (100, 0) if status == "recorded" else (0, 100)
        assert csv_summary["Nedeni kaydedilen iş oranı (%)"] == f"{recorded_rate}.0"
        assert csv_summary["Nedeni kaydedilmeyen iş oranı (%)"] == f"{missing_rate}.0"

        pdf_response = owner.get(f"{endpoint}/export.pdf", params=filters)
        pdf = " ".join(" ".join(pdf_pages(pdf_response, filename)).split())
        assert f"Tekrar nedeni durumu · {status_label}" in pdf
        assert "Toplam iş sayısı" in pdf
        assert (f"Nedeni kaydedilmeyen işler {len(expected_rows)} 1 {average} 1 "
                f"{recorded} · %{recorded_rate} {missing} · %{missing_rate}") in pdf
        assert distribution_widths(pdf_response) == [1]
        assert all(code in pdf for code in expected_codes)
        assert all(
            f"SE-{row['work_order_id'][:6].upper()}" not in pdf
            for row in data["rows"] if row not in expected_rows
        )

    assert checked(owner.get(endpoint, params={"reason_status": "missing", "reason": "bobin"})) == {
        "rows": [], "has_more": False,
        "summary": {**no_returns, "reason_recorded_count": 1},
    }
    assert checked(owner.get(endpoint, params={"reason_status": "missing", "recorded_start_date": "2026-10-01"}))["rows"] == []
    for path in (endpoint, f"{endpoint}/export.csv", f"{endpoint}/export.pdf"):
        assert owner.get(path, params={"reason_status": "invalid"}).status_code == 422

    _, invitation = create_invite(owner, "shop2@example.com", "advisor")
    accepted = checked(outsider.post("/api/team/accept", json=invitation))
    assert checked(outsider.get(endpoint)) == checked(response)
    checked(owner.patch(f"/api/team/members/{accepted['user']['id']}", json={"role": "mechanic"}), 204)
    assert checked(outsider.get(endpoint)) == checked(response)


def test_quality_filters_by_istanbul_return_date_and_vehicle_before_aggregating(clients):
    owner, outsider = clients
    first = create_vehicle(owner, "QUALITY-ONE")
    second = create_vehicle(owner, "QUALITY-TWO")
    foreign = create_vehicle(outsider, "QUALITY-OTHER")
    day_start = datetime(2026, 10, 10, 21, tzinfo=timezone.utc)
    day_end = day_start + timedelta(days=1)

    def record_return(client, vehicle, returned, duration):
        repair = create_order(client, vehicle, "P0300", status="completed")
        completed = returned - timedelta(days=duration)
        set_times(repair, completed - timedelta(days=1), completed)
        current = create_order(client, vehicle, "P0300")
        set_times(current, returned)
        checked(client.put(f"/api/work-orders/{current['id']}/repeat-fault", json={
            "previous_order_id": repair["id"], "decision": "confirmed", "version": None,
        }))
        return current["id"]

    before = record_return(owner, first, day_start - timedelta(seconds=1), 5)
    opening = record_return(owner, first, day_start, 2)
    closing = record_return(owner, first, day_end - timedelta(seconds=1), 4)
    across = record_return(owner, second, day_start + timedelta(hours=1), 6)
    after = record_return(owner, second, day_end, 8)
    outsider_visit = record_return(outsider, foreign, day_start, 9)
    checked(owner.patch(f"/api/vehicles/{first}/archive", json={"archived": True}))

    path = "/api/quality/repeat-repairs"
    date_filters = {"start_date": "2026-10-11", "end_date": "2026-10-11"}
    selected = checked(owner.get(path, params=date_filters))
    assert [row["work_order_id"] for row in selected["rows"]] == [closing, across, opening]
    assert selected["summary"] == {
        "vehicle_count": 2, "average_days_to_return": 4, "measured_returns": 3,
        "reason_recorded_count": 0, "reason_missing_count": 3,
        "warranty_counts": {**NO_WARRANTY_DECISIONS, "unrecorded": 3},
    }
    paged = checked(owner.get(path, params={**date_filters, "limit": 1}))
    assert paged["rows"] == [selected["rows"][0]] and paged["has_more"]
    assert paged["summary"] == selected["summary"]

    archived = checked(owner.get(path, params={**date_filters, "vehicle_id": first}))
    assert [row["work_order_id"] for row in archived["rows"]] == [closing, opening]
    assert archived["summary"] == {
        "vehicle_count": 1, "average_days_to_return": 3, "measured_returns": 2,
        "reason_recorded_count": 0, "reason_missing_count": 2,
        "warranty_counts": {**NO_WARRANTY_DECISIONS, "unrecorded": 2},
    }
    from_only = checked(owner.get(path, params={"start_date": date_filters["start_date"]}))
    assert [row["work_order_id"] for row in from_only["rows"]] == [after, closing, across, opening]
    until_only = checked(owner.get(path, params={"end_date": date_filters["end_date"], "vehicle_id": first}))
    assert [row["work_order_id"] for row in until_only["rows"]] == [closing, opening, before]
    assert owner.get(path, params={"start_date": "2026-10-12", "end_date": "2026-10-11"}).status_code == 422
    assert checked(outsider.get(path, params=date_filters))["rows"][0]["work_order_id"] == outsider_visit
    assert checked(owner.get(path, params={**date_filters, "vehicle_id": foreign})) == {
        "rows": [], "has_more": False,
        "summary": {
            "vehicle_count": 0, "average_days_to_return": None, "measured_returns": 0,
            "reason_recorded_count": 0, "reason_missing_count": 0,
            "warranty_counts": NO_WARRANTY_DECISIONS,
        },
    }


def test_quality_exports_all_filtered_rows_and_the_same_summary(clients):
    owner, outsider = clients
    vehicle = create_vehicle(owner, "QA-EXPORT")
    other_vehicle = create_vehicle(owner, "QA-EXCLUDED")
    foreign = create_vehicle(outsider, "QA-FOREIGN")
    returned = datetime(2026, 10, 11, 9, tzinfo=timezone.utc)

    def visit(client, vehicle_id, return_at, days, reason):
        previous = create_order(client, vehicle_id, "P0300", status="completed", actions="Bobin değiştirildi.")
        completed = return_at - timedelta(days=days) if days is not None else None
        set_times(previous, (completed or return_at) - timedelta(days=1), completed)
        current = create_order(client, vehicle_id, "P0300")
        set_times(current, return_at)
        checked(client.put(f"/api/work-orders/{current['id']}/repeat-fault", json={
            "previous_order_id": previous["id"], "decision": "confirmed", "repeat_reason": reason, "version": None,
        }))
        return f"SE-{current['id'][:6].upper()}"

    first = visit(owner, vehicle, returned, 0, "Bobin soketi gevşek, ölçüm tekrarlandı.\nİkinci satır.")
    second = visit(owner, vehicle, returned + timedelta(hours=1), 7, "=2+3")
    missing = visit(owner, vehicle, returned + timedelta(hours=2), None, "Eski kayıtta onarım saati yok.")
    outside_date = visit(owner, vehicle, returned + timedelta(days=1), 18, "Soketi gevşek. Filtre dışı tarih.")
    outside_vehicle = visit(owner, other_vehicle, returned, 11, "Soketi gevşek. Filtre dışı araç.")
    outside_owner = visit(outsider, foreign, returned, 21, "Soketi gevşek. Başka atölye.")
    checked(owner.patch(f"/api/vehicles/{vehicle}/archive", json={"archived": True}))
    base = "/api/quality/repeat-repairs"
    filters = {"start_date": "2026-10-11", "end_date": "2026-10-11", "vehicle_id": vehicle, "limit": 1}
    date_filename = "kalite-takibi-arac-QA-EXPORT-donus-2026-10-11_2026-10-11"
    listing = checked(owner.get(base, params=filters))
    assert len(listing["rows"]) == 1 and listing["has_more"]
    assert listing["summary"] == {
        "vehicle_count": 1, "average_days_to_return": 3.5, "measured_returns": 2,
        "reason_recorded_count": 3, "reason_missing_count": 0,
        "warranty_counts": {**NO_WARRANTY_DECISIONS, "unrecorded": 3},
    }

    saved_csv = owner.get(f"{base}/export.csv", params=filters)
    assert saved_csv.status_code == 200
    assert saved_csv.headers["content-type"] == "text/csv; charset=utf-8"
    assert saved_csv.headers["content-disposition"] == f'attachment; filename="{date_filename}.csv"'
    assert saved_csv.headers["cache-control"] == "private, no-store"
    assert saved_csv.content.startswith(b"\xef\xbb\xbf")
    rows = list(csv.reader(StringIO(saved_csv.content.decode("utf-8-sig"))))
    assert rows[0][4:] == [
        "Dönüş süresi (gün)", "Hesaplama başlangıcı", "Kaydeden usta", "Neden kayıt tarihi ve saati", "Tekrar nedeni",
        "Garanti durumu", "Garanti kararı gerekçesi",
    ]
    assert [row[2] for row in rows[1:4]] == [missing, second, first]
    assert [row[4] for row in rows[1:4]] == ["", "7", "0"]
    assert rows[2][8] == "'=2+3"
    assert rows[3][8] == "Bobin soketi gevşek, ölçüm tekrarlandı.\nİkinci satır."
    assert {row[0]: row[1] for row in rows[5:]} == {
        "Toplam iş sayısı": "3",
        "Geri dönen araç sayısı": "1", "Ortalama dönüş süresi (gün)": "3.5", "Süresi hesaplanan dönüşler": "2",
        "Nedeni kaydedilen işler": "3", "Nedeni kaydedilmeyen işler": "0",
        "Nedeni kaydedilen iş oranı (%)": "100.0", "Nedeni kaydedilmeyen iş oranı (%)": "0.0",
        "Garanti durumuna göre iş sayısı": "",
        "Garanti kapsamında": "0", "Kısmen garanti kapsamında": "0", "Garanti dışında": "0",
        "İnceleme gerekiyor": "0", "Karar kaydedilmemiş": "3",
        "Garanti kapsamında (%)": "0.0", "Kısmen garanti kapsamında (%)": "0.0", "Garanti dışında (%)": "0.0",
        "İnceleme gerekiyor (%)": "0.0", "Karar kaydedilmemiş (%)": "100.0",
        "Dönüş başlangıç tarihi": "11.10.2026", "Dönüş bitiş tarihi": "11.10.2026", "Seçilen araç": "QA-EXPORT · Test Car",
    }

    pdf = "\n".join(pdf_pages(owner.get(f"{base}/export.pdf", params=filters), date_filename))
    pdf_content = " ".join(pdf.split())
    assert "Nedeni kaydedilmeyen işler 3 1 3,5 2 3 · %100 0 · %0" in pdf_content
    for text in (
        "Kalite takibi", "Geri dönen araç sayısı", "Ortalama dönüş süresi (gün)", "3,5", "Dönüş süresi (gün)",
        "Hesaplanamadı", "Bobin soketi gevşek", "İkinci satır.", "Tekrar nedeni", "Kaydeden usta", "11.10.2026", "QA-EXPORT",
        missing, second, first,
    ):
        assert text in pdf_content
    for excluded in (outside_date, outside_vehicle, outside_owner, "QA-EXCLUDED", "QA-FOREIGN"):
        assert excluded not in pdf and excluded not in saved_csv.text
    for format in ("csv", "pdf"):
        path = f"{base}/export.{format}"
        assert TestClient(main.app).get(path).status_code == 401
        assert outsider.get(path, params=filters).status_code == 200
        assert "QA-EXPORT" not in outsider.get(path, params=filters).text
        assert owner.get(path, params={"start_date": "2026-10-12", "end_date": "2026-10-11"}).status_code == 422
        for dates, suffix in (
            ({"start_date": "2026-10-11"}, "baslangic-2026-10-11"),
            ({"end_date": "2026-10-12"}, "bitis-2026-10-12"),
            ({"start_date": "2026-10-11", "end_date": "2026-10-12"}, "2026-10-11_2026-10-12"),
        ):
            for status, label in (("recorded", "kaydedildi"), ("missing", "kaydedilmedi")):
                exported = owner.get(path, params={**dates, "reason_status": status})
                assert exported.status_code == 200
                assert exported.headers["content-disposition"] == (
                    f'attachment; filename="kalite-takibi-neden-{label}-donus-{suffix}.{format}"'
                )
    empty_filters = {**filters, "language": "en"}
    empty_csv = outsider.get(f"{base}/export.csv", params=empty_filters)
    empty_rows = list(csv.reader(StringIO(empty_csv.content.decode("utf-8-sig"))))
    assert empty_rows[1] == []
    assert empty_rows[2][:2] == ["Total work orders", "0"]
    empty_summary = {row[0]: row[1] for row in empty_rows[2:]}
    assert empty_summary["Jobs with a recorded cause (%)"] == "0.0"
    assert empty_summary["Jobs without a recorded cause (%)"] == "0.0"
    assert empty_summary["Covered (%)"] == empty_summary["No decision recorded (%)"] == "0.0"
    empty_pdf_response = outsider.get(f"{base}/export.pdf", params=empty_filters)
    empty_pdf = "\n".join(pdf_pages(empty_pdf_response, "kalite-takibi-donus-2026-10-11_2026-10-11"))
    empty_pdf_content = " ".join(empty_pdf.split())
    assert "Total work orders" in empty_pdf_content
    assert "Jobs without a recorded cause 0 0 Unavailable 0 0 · 0% 0 · 0%" in empty_pdf_content
    assert ("Work orders by warranty status Covered Partially covered Not covered Needs review No decision recorded "
            "0 · 0% 0 · 0% 0 · 0% 0 · 0% 0 · 0%") in empty_pdf_content
    assert distribution_widths(empty_pdf_response) == []
    assert distribution_widths(empty_pdf_response, track_y=0) == []
    assert "No return visits match the selected filters." in empty_pdf
    assert "QA-EXPORT" not in empty_pdf

    reason_filters = {**filters, "reason": "  SOKETİ GEVSEK  "}
    reason_page = checked(owner.get(base, params=reason_filters))
    assert [row["work_order_id"][:6].upper() for row in reason_page["rows"]] == [first.removeprefix("SE-")]
    assert reason_page["has_more"] is False
    assert reason_page["summary"] == {
        "vehicle_count": 1, "average_days_to_return": 0, "measured_returns": 1,
        "reason_recorded_count": 1, "reason_missing_count": 0,
        "warranty_counts": {**NO_WARRANTY_DECISIONS, "unrecorded": 1},
    }
    reason_csv = owner.get(f"{base}/export.csv", params=reason_filters)
    reason_filename = f"{date_filename}-arama-SOKETI-GEVSEK"
    assert reason_csv.headers["content-disposition"] == f'attachment; filename="{reason_filename}.csv"'
    reason_rows = list(csv.reader(StringIO(reason_csv.content.decode("utf-8-sig"))))
    assert [row[2] for row in reason_rows[1:] if row and row[2]] == [first]
    assert [row[:2] for row in reason_rows if row and row[0] == "Tekrar nedeni filtresi"] == [
        ["Tekrar nedeni filtresi", "SOKETİ GEVSEK"],
    ]
    assert next(row[1] for row in reason_rows if row and row[0] == "Ortalama dönüş süresi (gün)") == "0.0"
    reason_pdf = " ".join(" ".join(pdf_pages(owner.get(f"{base}/export.pdf", params=reason_filters), reason_filename)).split())
    assert "Tekrar nedeni filtresi · SOKETİ GEVSEK" in reason_pdf
    assert first in reason_pdf
    assert all(code not in reason_pdf for code in (second, missing, outside_date, outside_vehicle, outside_owner))

    for literal in ("%", "_"):
        assert checked(owner.get(base, params={**filters, "reason": literal}))["rows"] == []
    for extension in ("pdf", "csv"):
        for reason, suffix in (("   ", ""), ('%/"', "-arama-u0025-u002f-u0022")):
            response = owner.get(f"{base}/export.{extension}", params={**filters, "reason": reason})
            assert response.status_code == 200
            assert response.headers["content-disposition"] == f'attachment; filename="{date_filename}{suffix}.{extension}"'
    assert checked(owner.get(base, params={**filters, "reason": "   "})) == listing
    for path in (base, f"{base}/export.csv", f"{base}/export.pdf"):
        assert owner.get(path, params={"reason": "x" * 201}).status_code == 422


def test_quality_filters_by_istanbul_reason_recording_date_in_list_and_downloads(clients):
    owner, _ = clients
    vehicle = create_vehicle(owner, "QA-RECORDED-DATE")
    other = create_vehicle(owner, "QA-OTHER-RETURN-DATE")
    returned_at = datetime(2026, 10, 11, 10, tzinfo=timezone.utc)
    start = datetime(2026, 10, 13, 21, tzinfo=timezone.utc)
    end = start + timedelta(days=1)

    def visit(car, returned, recorded, duration, reason):
        previous = create_order(owner, car, "P0300", status="completed")
        completed = returned - timedelta(days=duration)
        set_times(previous, completed - timedelta(days=1), completed)
        current = create_order(owner, car, "P0300")
        set_times(current, returned)
        checked(owner.put(f"/api/work-orders/{current['id']}/repeat-fault", json={
            "previous_order_id": previous["id"], "decision": "confirmed", "version": None, "repeat_reason": reason,
        }))
        visit_id = current["id"]
        with main.SessionLocal.begin() as db:
            db.get(models.RepeatFaultReview, UUID(visit_id)).reviewed_at = recorded
        return visit_id

    before = visit(vehicle, returned_at, start - timedelta(seconds=1), 1, "Kayıt önceki gün.")
    opening = visit(vehicle, returned_at + timedelta(hours=1), start, 2, "İlk dahil kayıt.")
    closing = visit(vehicle, returned_at + timedelta(hours=2), end - timedelta(seconds=1), 4, "Son dahil kayıt.")
    after = visit(vehicle, returned_at + timedelta(hours=3), end, 8, "Kayıt ertesi gün.")
    missing = visit(vehicle, returned_at + timedelta(hours=4), start, 5, None)
    other_return = visit(other, returned_at + timedelta(days=1), start, 9, "Dönüş tarihi farklı.")

    path = "/api/quality/repeat-repairs"
    recorded_dates = {"recorded_start_date": "2026-10-14", "recorded_end_date": "2026-10-14"}
    return_dates = {"start_date": "2026-10-11", "end_date": "2026-10-11"}

    def ids(**filters):
        return [row["work_order_id"] for row in checked(owner.get(path, params=filters))["rows"]]

    assert ids(**recorded_dates) == [other_return, closing, opening]
    assert ids(recorded_start_date=recorded_dates["recorded_start_date"]) == [other_return, after, closing, opening]
    assert ids(recorded_end_date=recorded_dates["recorded_end_date"]) == [other_return, closing, opening, before]
    assert ids(**return_dates) == [missing, after, closing, opening, before]
    on_other_vehicle = checked(owner.get(path, params={
        **recorded_dates, "vehicle_id": other, "reason_status": "missing",
    }))
    assert on_other_vehicle["rows"] == []
    assert on_other_vehicle["summary"]["reason_recorded_count"] == 1
    assert on_other_vehicle["summary"]["reason_missing_count"] == 0
    on_return_date = checked(owner.get(path, params={
        **return_dates, "vehicle_id": vehicle, "reason_status": "missing",
    }))
    assert [row["work_order_id"] for row in on_return_date["rows"]] == [missing]
    assert on_return_date["summary"] == {
        "vehicle_count": 1, "average_days_to_return": 5, "measured_returns": 1,
        "reason_recorded_count": 4, "reason_missing_count": 1,
        "warranty_counts": {**NO_WARRANTY_DECISIONS, "unrecorded": 1},
    }

    filters = {**recorded_dates, **return_dates, "limit": 1}
    filename = "kalite-takibi-donus-2026-10-11_2026-10-11-kayit-2026-10-14_2026-10-14"
    listing = checked(owner.get(path, params=filters))
    assert [row["work_order_id"] for row in listing["rows"]] == [closing]
    assert listing["has_more"]
    assert listing["summary"] == {
        "vehicle_count": 1, "average_days_to_return": 3, "measured_returns": 2,
        "reason_recorded_count": 2, "reason_missing_count": 0,
        "warranty_counts": {**NO_WARRANTY_DECISIONS, "unrecorded": 2},
    }

    csv_response = owner.get(f"{path}/export.csv", params=filters)
    assert csv_response.status_code == 200
    assert csv_response.headers["content-disposition"] == f'attachment; filename="{filename}.csv"'
    rows = list(csv.reader(StringIO(csv_response.content.decode("utf-8-sig"))))
    assert [row[2] for row in rows[1:3]] == [f"SE-{id_[:6].upper()}" for id_ in (closing, opening)]
    assert [row[8] for row in rows[1:3]] == ["Son dahil kayıt.", "İlk dahil kayıt."]
    assert rows[3] == []
    metadata = {row[0]: row[1] for row in rows[4:]}
    assert metadata["Neden kayıt başlangıç tarihi"] == metadata["Neden kayıt bitiş tarihi"] == "14.10.2026"
    assert metadata["Dönüş başlangıç tarihi"] == metadata["Dönüş bitiş tarihi"] == "11.10.2026"
    assert metadata["Ortalama dönüş süresi (gün)"] == "3.0"

    pdf = " ".join(" ".join(pdf_pages(
        owner.get(f"{path}/export.pdf", params=filters), filename,
    )).split())
    assert "Neden kayıt başlangıç tarihi · 14.10.2026" in pdf
    assert "Neden kayıt bitiş tarihi · 14.10.2026" in pdf
    assert "Dönüş başlangıç tarihi · 11.10.2026" in pdf
    assert "Ortalama dönüş süresi (gün)" in pdf
    assert all(f"SE-{id_[:6].upper()}" in pdf for id_ in (closing, opening))
    assert all(f"SE-{id_[:6].upper()}" not in pdf for id_ in (before, after, missing, other_return))
    for endpoint in (path, f"{path}/export.pdf", f"{path}/export.csv"):
        assert owner.get(endpoint, params={**recorded_dates, "recorded_end_date": "2026-10-13"}).status_code == 422
    for extension in ("pdf", "csv"):
        for params, suffix in (
            (recorded_dates, "kayit-2026-10-14_2026-10-14"),
            ({"recorded_start_date": "2026-10-14"}, "kayit-baslangic-2026-10-14"),
            ({"recorded_end_date": "2026-10-14"}, "kayit-bitis-2026-10-14"),
            ({**filters, "reason_status": "recorded"},
             "neden-kaydedildi-donus-2026-10-11_2026-10-11-kayit-2026-10-14_2026-10-14"),
        ):
            report = owner.get(f"{path}/export.{extension}", params=params)
            assert report.status_code == 200
            assert report.headers["content-disposition"] == f'attachment; filename="kalite-takibi-{suffix}.{extension}"'


def test_quality_reviewer_filters_list_summary_and_downloads_by_reason_author(clients, monkeypatch):
    owner, mechanic = clients
    foreign = create_vehicle(mechanic, "REVIEWER-FOREIGN")
    vehicle = create_vehicle(owner, "REVIEWER-QUALITY")
    previous = create_order(owner, vehicle, "P0300", status="completed")
    foreign_previous = create_order(mechanic, foreign, "P0300", status="completed")
    returned = datetime(2026, 10, 11, 10, tzinfo=timezone.utc)
    finished = returned - timedelta(days=2)
    for order in (previous, foreign_previous):
        set_times(order, finished - timedelta(days=1), finished)

    def return_visit(client, car, original_order, day_offset, reason):
        current = create_order(client, car, "P0300")
        set_times(current, returned + timedelta(days=day_offset))
        path = f"/api/work-orders/{current['id']}/repeat-fault"
        checked(client.put(path, json={
            "previous_order_id": original_order["id"], "decision": "confirmed", "version": None, "repeat_reason": reason,
        }))
        return current["id"]

    foreign_visit = return_visit(mechanic, foreign, foreign_previous, 0, "Başka atölyenin nedeni.")
    owner_visit = return_visit(owner, vehicle, previous, 0, "Bobin bağlantısı gevşek.")
    unfilled = return_visit(owner, vehicle, previous, 1, None)
    legacy_visit = return_visit(owner, vehicle, previous, 2, "Usta hesabı bulunmayan eski kayıt.")
    with main.SessionLocal.begin() as db:
        db.get(models.RepeatFaultReview, UUID(legacy_visit)).reviewer_id = None

    owner_id = checked(owner.get("/api/auth/me"))["user"]["id"]
    _, invite = create_invite(owner, "shop2@example.com", "mechanic")
    mechanic_id = checked(mechanic.post("/api/team/accept", json=invite))["user"]["id"]
    with main.SessionLocal.begin() as db:
        db.get(models.User, UUID(owner_id)).full_name = "Atölye Sahibi"
        db.get(models.User, UUID(mechanic_id)).full_name = "Çağrı Usta"
    mechanic_visit = return_visit(mechanic, vehicle, previous, 4, "Bobin soketi hasarlı.")
    review_path = f"/api/work-orders/{mechanic_visit}/repeat-fault"
    original = checked(mechanic.get(review_path))["review"]
    recorded_at = datetime(2026, 10, 16, 20, 35, 42, tzinfo=timezone.utc)

    class RecordedClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return recorded_at.astimezone(tz) if tz else recorded_at.replace(tzinfo=None)

    monkeypatch.setattr(main, "datetime", RecordedClock)
    updated = checked(mechanic.put(review_path, json={
        "previous_order_id": previous["id"], "decision": "confirmed", "version": original["reviewed_at"],
        "repeat_reason": "Bobin soketi hasarlı. Pin gevşek.",
    }))
    assert datetime.fromisoformat(updated["reviewed_at"]) == recorded_at

    base = "/api/quality/repeat-repairs"
    reviewers = checked(owner.get(f"{base}/reviewers"))
    assert {option["id"]: option["name"] for option in reviewers} == {
        owner_id: "Atölye Sahibi", mechanic_id: "Çağrı Usta",
    }
    assert TestClient(main.app).get(f"{base}/reviewers").status_code == 401
    listed = checked(owner.get(base))
    assert {row["work_order_id"]: row["reviewer_name"] for row in listed["rows"]} == {
        mechanic_visit: "Çağrı Usta", owner_visit: "Atölye Sahibi", legacy_visit: None, unfilled: None,
    }
    rows_by_order = {row["work_order_id"]: row for row in listed["rows"]}
    assert rows_by_order[legacy_visit]["reason_recorded_at"] is not None
    assert rows_by_order[unfilled]["reason_recorded_at"] is None
    filters = {"reviewer_id": mechanic_id, "vehicle_id": vehicle, "reason": "bobin", "start_date": "2026-10-11"}
    filtered = checked(owner.get(base, params=filters))
    assert [row["work_order_id"] for row in filtered["rows"]] == [mechanic_visit]
    assert datetime.fromisoformat(filtered["rows"][0]["reason_recorded_at"]) == recorded_at
    assert filtered["rows"][0]["returned_at"] != filtered["rows"][0]["reason_recorded_at"]
    assert filtered["summary"] == {
        "vehicle_count": 1, "average_days_to_return": 6, "measured_returns": 1,
        "reason_recorded_count": 1, "reason_missing_count": 0,
        "warranty_counts": {**NO_WARRANTY_DECISIONS, "unrecorded": 1},
    }
    assert [row["work_order_id"] for row in checked(owner.get(base, params={"reviewer_id": owner_id}))["rows"]] == [owner_visit]
    assert checked(owner.get(base, params={"reviewer_id": mechanic_id, "end_date": "2026-10-14"}))["rows"] == []

    csv_response = owner.get(f"{base}/export.csv", params=filters)
    assert csv_response.status_code == 200
    filename = "kalite-takibi-arac-REVIEWER-QUALITY-donus-baslangic-2026-10-11-usta-Cagri-Usta-arama-bobin"
    assert csv_response.headers["content-disposition"] == f'attachment; filename="{filename}.csv"'
    exported = list(csv.reader(StringIO(csv_response.content.decode("utf-8-sig"))))
    assert exported[0][6:9] == ["Kaydeden usta", "Neden kayıt tarihi ve saati", "Tekrar nedeni"]
    assert exported[1][6:9] == ["Çağrı Usta", "2026-10-16T23:35:42+03:00", "Bobin soketi hasarlı. Pin gevşek."]
    assert any(row[:2] == ["Kaydeden usta filtresi", "Çağrı Usta"] for row in exported)
    pdf = " ".join(" ".join(pdf_pages(
        owner.get(f"{base}/export.pdf", params=filters), filename,
    )).split())
    assert "Kaydeden usta filtresi · Çağrı Usta" in pdf
    assert "Kaydeden usta ve kayıt zamanı" in pdf
    assert "Çağrı Usta 16.10.2026 23:35 Bobin soketi hasarlı." in pdf
    assert "Atölye Sahibi" not in pdf and "Atölye Sahibi" not in csv_response.text
    assert all(f"SE-{id_[:6].upper()}" not in pdf for id_ in (foreign_visit, legacy_visit, owner_visit, unfilled))
    assert "Kaydeden bilinmiyor" in owner.get(f"{base}/export.csv").text
