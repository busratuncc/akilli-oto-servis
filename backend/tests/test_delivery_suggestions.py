from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from app import main, models, scheduling
from test_team_and_photos import checked, create_invite
from test_work_order_review import clients, create_order, create_vehicle  # noqa: F401


def test_suggestion_uses_only_measurable_similar_completed_jobs_in_the_workshop(clients):
    owner, other = clients
    vehicle = create_vehicle(owner, "SUGGEST-NEW")
    past_vehicle = create_vehicle(owner, "SUGGEST-PAST")
    other_vehicle = create_vehicle(other, "SUGGEST-OTHER")
    finished = datetime.now(timezone.utc) - timedelta(hours=1)

    def historical(client, car, complaint, code, minutes, status="completed", end=finished, symptoms=None):
        order = create_order(client, car, code, status=status, customer_complaint=complaint, symptoms=symptoms)
        with main.SessionLocal.begin() as db:
            record = db.get(models.WorkOrder, UUID(order["id"]))
            record.created_at = end - timedelta(minutes=minutes)
            record.completed_at = end
            record.delivered_at = end + timedelta(days=2) if status == "completed" else None

    historical(owner, past_vehicle, "Fren balatası değişimi", "P0300", 30)
    historical(owner, past_vehicle, "Fren balatasi kontrol", "P0420", 90)
    historical(owner, past_vehicle, "Fren balatası değişimi", "P0401", 600)
    historical(owner, past_vehicle, "Arka fren balatası aşınmış", "P0101", 120)
    historical(owner, past_vehicle, "Fren balatası", "P0300", 0)
    historical(owner, past_vehicle, "Fren balatası", "P0300", 5, "repairing")
    historical(owner, past_vehicle, "Fren balatası", "P0300", 10, "cancelled")
    historical(owner, past_vehicle, "Fren balatası", "P0300", 20, end=finished - timedelta(days=366))
    historical(owner, past_vehicle, "Cam açılmıyor", "P0299", 15)
    historical(other, other_vehicle, "Fren balatası", "P0299", 20)

    path = "/api/work-orders/delivery-suggestion"
    payload = {"vehicle_id": vehicle, "customer_complaint": "FREN BALATASI değişimi"}
    assert checked(owner.post(path, json=payload)) == {"sample_count": 4, "median_minutes": 105}
    assert checked(owner.post(path, json={**payload, "customer_complaint": "Far arızası"})) == {
        "sample_count": 0, "median_minutes": None,
    }
    assert checked(owner.post(path, json={"vehicle_id": vehicle, "dtc_codes": [
        {"code": "p0299"}, {"code": "P0299"},
    ]})) == {"sample_count": 1, "median_minutes": 15}
    assert other.post(path, json=payload).status_code == 404


def test_advisor_can_set_an_initial_plan_without_changing_retry_behavior(clients):
    owner, staff = clients
    vehicle = create_vehicle(owner, "SUGGEST-ADVISOR")
    _, invite = create_invite(owner, "shop2@example.com", "advisor")
    member = checked(staff.post("/api/team/accept", json=invite))["user"]
    path = "/api/work-orders"
    intake = {
        "vehicle_id": vehicle, "customer_complaint": "Fren balatası değişimi",
        "status": "inspection", "client_request_id": str(uuid4()),
    }
    assert checked(staff.post(f"{path}/delivery-suggestion", json=intake))["sample_count"] == 0
    for invalid in (0, -1, 1.5, 525_601):
        assert staff.post(path, json={**intake, "planned_delivery_minutes": invalid}).status_code == 422

    saved = checked(staff.post(path, json={**intake, "planned_delivery_minutes": 135}), 201)
    created = datetime.fromisoformat(saved["created_at"]).replace(tzinfo=timezone.utc)
    planned = datetime.fromisoformat(f"{saved['expected_delivery_on']}T{saved['expected_delivery_time']}")
    difference = planned.replace(tzinfo=scheduling.WORKSHOP_TIMEZONE) - created
    assert timedelta(minutes=135) <= difference < timedelta(minutes=136)
    assert (saved["initial_delivery_on"], saved["initial_delivery_time"]) == (
        saved["expected_delivery_on"], saved["expected_delivery_time"],
    )
    assert saved["customer_show_delivery_date"] is False
    assert checked(staff.post(path, json={**intake, "planned_delivery_minutes": 135}), 201) == saved
    assert staff.post(path, json={**intake, "planned_delivery_minutes": 150}).status_code == 409

    updated = checked(staff.put(f"{path}/{saved['id']}/customer-progress", json={
        "expected_delivery_on": (planned.date() + timedelta(days=1)).isoformat(), "expected_delivery_time": "10:00",
        "version": saved["customer_updated_at"], "customer_update_note": None, "customer_show_delivery_date": True,
    }))
    assert updated["initial_delivery_on"] == saved["initial_delivery_on"]
    assert updated["initial_delivery_time"] == saved["initial_delivery_time"]
    assert updated["expected_delivery_on"] != saved["expected_delivery_on"]
    assert checked(owner.get("/api/workshop-queue"))["orders"][0]["initial_delivery_time"] == saved["initial_delivery_time"]

    checked(owner.patch(f"/api/team/members/{member['id']}", json={"role": "mechanic"}), 204)
    assert staff.post(f"{path}/delivery-suggestion", json=intake).status_code == 403
    assert staff.post(path, json={**intake, "client_request_id": str(uuid4()), "planned_delivery_minutes": 135}).status_code == 403
    assert len(checked(owner.get(path))) == 1
