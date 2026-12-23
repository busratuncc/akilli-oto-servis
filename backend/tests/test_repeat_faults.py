from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi.testclient import TestClient

from app import main, models
from test_team_and_photos import checked, create_invite
from test_work_order_review import clients, create_order, create_vehicle  # noqa: F401


def set_times(order, created, completed=None):
    with main.SessionLocal.begin() as db:
        record = db.get(models.WorkOrder, UUID(order["id"]))
        record.created_at = created
        record.completed_at = completed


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
    cancelled = return_order(returned + timedelta(hours=2), previous["id"])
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
    no_returns = {"vehicle_count": 0, "average_days_to_return": None, "measured_returns": 0}
    assert checked(outsider.get(endpoint)) == {"rows": [], "has_more": False, "summary": no_returns}
    assert owner.get(endpoint, params={"limit": 0}).status_code == 422
    response = owner.get(endpoint)
    assert response.headers["cache-control"] == "private, no-store"
    data = checked(response)
    first, second, third = data["rows"]
    assert data["summary"] == {"vehicle_count": 1, "average_days_to_return": 0.5, "measured_returns": 2}
    assert [row["work_order_id"] for row in (first, second, third)] == [legacy_return["id"], same_day["id"], linked["id"]]
    assert all(row["work_order_id"] not in {cancelled["id"], separate["id"]} for row in (first, second, third))
    assert (first["days_to_return"], first["return_clock"], first["repeat_reason"]) == (None, None, "Eski kablo hasarı.")
    assert (second["days_to_return"], second["return_clock"], second["repeat_reason"]) == (0, "repair_completion", None)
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
    assert selected["summary"] == {"vehicle_count": 2, "average_days_to_return": 4, "measured_returns": 3}
    paged = checked(owner.get(path, params={**date_filters, "limit": 1}))
    assert paged["rows"] == [selected["rows"][0]] and paged["has_more"]
    assert paged["summary"] == selected["summary"]

    archived = checked(owner.get(path, params={**date_filters, "vehicle_id": first}))
    assert [row["work_order_id"] for row in archived["rows"]] == [closing, opening]
    assert archived["summary"] == {"vehicle_count": 1, "average_days_to_return": 3, "measured_returns": 2}
    from_only = checked(owner.get(path, params={"start_date": date_filters["start_date"]}))
    assert [row["work_order_id"] for row in from_only["rows"]] == [after, closing, across, opening]
    until_only = checked(owner.get(path, params={"end_date": date_filters["end_date"], "vehicle_id": first}))
    assert [row["work_order_id"] for row in until_only["rows"]] == [closing, opening, before]
    assert owner.get(path, params={"start_date": "2026-10-12", "end_date": "2026-10-11"}).status_code == 422
    assert checked(outsider.get(path, params=date_filters))["rows"][0]["work_order_id"] == outsider_visit
    assert checked(owner.get(path, params={**date_filters, "vehicle_id": foreign})) == {
        "rows": [], "has_more": False,
        "summary": {"vehicle_count": 0, "average_days_to_return": None, "measured_returns": 0},
    }
