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
