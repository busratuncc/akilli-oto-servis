from datetime import timedelta
from io import BytesIO
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

from fastapi.testclient import TestClient
from PIL import Image

from app import main, models, photo_processing, scheduling
from test_work_order_review import clients, create_vehicle, create_order  # noqa: F401


def checked(response, status=200):
    assert response.status_code == status, response.text
    return response.json() if status != 204 else None


def create_invite(owner, email, role):
    invitation = checked(owner.post("/api/team/invitations", json={"email": email, "role": role}), 201)
    token = parse_qs(urlsplit(invitation["url"]).fragment)["token"][0]
    return invitation, {"token": token}


def sample_image():
    buffer = BytesIO()
    exif = Image.Exif()
    exif[270] = "Private metadata"
    Image.new("RGB", (50, 35), "orange").save(buffer, format="JPEG", exif=exif)
    return buffer.getvalue()


def test_team_invitation_real_actor_and_revocation(clients):
    owner, employee = clients
    vehicle = create_vehicle(owner, "TEAM-01")
    own_vehicle = create_vehicle(employee, "OWN-01")
    order = create_order(owner, vehicle, "P0299")
    invite, token = create_invite(owner, "shop2@example.com", "mechanic")
    assert owner.post("/api/team/accept", json=token).status_code == 404
    assert checked(employee.post("/api/team/accept", json=token))["user"]["role"] == "mechanic"
    assert employee.post("/api/team/accept", json=token).status_code == 404
    assert invite["id"]
    member = checked(owner.get("/api/team/members"))[0]
    assert member["email"] == "shop2@example.com"
    assert [item["id"] for item in checked(employee.get("/api/vehicles"))] == [vehicle]
    assert employee.get(f"/api/vehicles/{own_vehicle}").status_code == 404
    path = f"/api/work-orders/{order['id']}"
    checked(employee.patch(path, json={"diagnosis": "Test teşhisi", "approved_by_mechanic": True}))
    assert employee.patch(path, json={"technician_id": None}).status_code == 403
    assert employee.get("/api/finance/summary").status_code == 403
    assert employee.get("/api/estimates").status_code == 403
    assert employee.get("/api/team/members").status_code == 403
    activity = checked(owner.get("/api/auth/activity"))
    assert any(item["event_type"] == "work_order.updated" and item["actor_name"] == member["full_name"] for item in activity)
    checked(owner.patch(f"/api/team/members/{member['id']}", json={"role": "advisor"}), 204)
    assert checked(employee.get("/api/auth/me"))["user"]["role"] == "advisor"
    assert employee.patch(path, json={"approved_by_mechanic": True}).status_code == 403
    assert employee.patch(path, json={"dtc_codes": []}).status_code == 403
    checked(employee.get("/api/finance/summary"))
    assert employee.post("/api/estimates/00000000-0000-0000-0000-000000000001/cancel-and-refund", json={"reason": "Test"}).status_code == 403
    checked(owner.delete(f"/api/team/members/{member['id']}"), 204)
    assert employee.get(path).status_code == 404
    assert [item["id"] for item in checked(employee.get("/api/vehicles"))] == [own_vehicle]


def test_cancelled_or_wrong_email_invite_does_not_share_workspace(clients):
    owner, employee = clients
    invite, token = create_invite(owner, "wrong@example.com", "advisor")
    assert employee.post("/api/team/accept", json=token).status_code == 403
    checked(owner.delete(f"/api/team/invitations/{invite['id']}"), 204)
    assert employee.post("/api/team/accept", json=token).status_code == 404


def test_photos_are_validated_linked_and_shared_through_correct_estimate(clients):
    owner, outsider = clients
    vehicle = create_vehicle(owner, "PHOTO-01")
    order = create_order(owner, vehicle, "P0299")
    other_order = create_order(owner, vehicle, "P0401")
    inspection = checked(owner.post(f"/api/work-orders/{order['id']}/inspection"), 201)
    item_id = inspection["items"][0]["id"]
    photos = f"/api/work-orders/{order['id']}/photos"
    assert outsider.get(photos).status_code == 404
    assert owner.post(photos, data={"stage": "before"}, files={"image": ("fake.png", b"<svg/>", "image/png")}).status_code == 422
    assert owner.post(f"/api/work-orders/{other_order['id']}/photos", data={
        "stage": "after", "inspection_item_id": item_id,
    }, files={"image": ("x.jpg", sample_image(), "image/jpeg")}).status_code == 422
    before = checked(owner.post(photos, data={
        "stage": "before", "caption": "İlk durum", "inspection_item_id": item_id,
    }, files={"image": ("before.jpg", sample_image(), "image/jpeg")}), 201)
    after = checked(owner.post(photos, data={"stage": "after"}, files={"image": ("after.jpg", sample_image(), "image/jpeg")}), 201)
    path = f"{photos}/{before['id']}"
    assert before["inspection_item_label"] and not before["shared_with_customer"]
    jpeg = owner.get(path)
    assert jpeg.headers["content-type"] == "image/jpeg"
    assert jpeg.headers["cache-control"] == "private, no-store"
    with Image.open(BytesIO(jpeg.content)) as saved:
        assert not saved.getexif()

    def estimate_link(order_id):
        estimate = checked(owner.post(f"/api/work-orders/{order_id}/estimates", json={
            "valid_until": str(scheduling.workshop_today() + timedelta(days=2)),
            "line_items": [{"description": "Test parça", "item_type": "part", "quantity": 1, "unit_price": 100}],
        }), 201)
        share = checked(owner.post(f"/api/estimates/{estimate['id']}/send"))
        return f"/api/public/estimates/{estimate['id']}/photos", {
            "token": parse_qs(urlsplit(share["approval_url"]).fragment)["token"][0],
        }

    url, token = estimate_link(order["id"])
    other_url, other_token = estimate_link(other_order["id"])
    customer = TestClient(main.app)
    assert checked(customer.post(url, json=token)) == []
    assert customer.post(f"{url}/{before['id']}", json=token).status_code == 404
    checked(owner.patch(path, json={"shared_with_customer": True}), 204)
    assert [photo["id"] for photo in checked(customer.post(url, json=token))] == [before["id"]]
    assert customer.post(f"{url}/{before['id']}", json=token).content == jpeg.content
    assert customer.post(f"{url}/{after['id']}", json=token).status_code == 404
    assert customer.post(f"{other_url}/{before['id']}", json=other_token).status_code == 404
    checked(owner.patch(path, json={"shared_with_customer": False}), 204)
    assert customer.post(f"{url}/{before['id']}", json=token).status_code == 404
    checked(owner.delete(path), 204)
    assert [item["id"] for item in checked(owner.get(photos))] == [after["id"]]


def test_staff_photo_action_boundaries(clients):
    owner, employee = clients
    order = create_order(owner, create_vehicle(owner, "IMG-TEAM"), "P0299")
    _, token = create_invite(owner, "shop2@example.com", "mechanic")
    checked(employee.post("/api/team/accept", json=token))
    member = checked(owner.get("/api/team/members"))[0]
    photos = f"/api/work-orders/{order['id']}/photos"
    file = {"image": ("a.jpg", sample_image(), "image/jpeg")}
    photo = checked(employee.post(photos, data={"stage": "before"}, files=file), 201)
    path = f"{photos}/{photo['id']}"
    assert employee.patch(path, json={"shared_with_customer": True}).status_code == 403
    assert employee.delete(path).status_code == 403
    checked(owner.patch(f"/api/team/members/{member['id']}", json={"role": "advisor"}), 204)
    assert employee.post(photos, data={"stage": "after"}, files=file).status_code == 403
    checked(employee.patch(path, json={"shared_with_customer": True}), 204)
    assert employee.delete(path).status_code == 403


def test_intake_replays_order_and_two_photo_uploads_without_duplicates(clients, monkeypatch):
    owner, outsider = clients
    vehicle = create_vehicle(owner, "INTAKE-01")
    order_request = {"client_request_id": str(uuid4())}
    order = create_order(owner, vehicle, "P0299", **order_request)
    photos = f"/api/work-orders/{order['id']}/photos"
    first, second = str(uuid4()), str(uuid4())

    def upload(target, key, stage="before"):
        return owner.post(target, data={"stage": stage, "client_photo_id": key}, files={
            "image": ("intake.jpg", sample_image(), "image/jpeg"),
        })

    assert checked(upload(photos, first), 201)["id"] == first
    # The order and first upload have committed even if the device lost both responses.
    assert create_order(owner, vehicle, "P0299", **order_request)["id"] == order["id"]
    assert checked(upload(photos, first), 201)["id"] == first
    assert checked(upload(photos, second), 201)["id"] == second
    monkeypatch.setattr(photo_processing, "MAX_PHOTOS", 2)
    assert checked(upload(photos, second), 201)["id"] == second
    assert upload(photos, str(uuid4())).status_code == 409
    assert upload(photos, first, "after").status_code == 409
    other_order = create_order(owner, vehicle, "P0401")
    assert upload(f"/api/work-orders/{other_order['id']}/photos", first).status_code == 409
    assert outsider.post(photos, data={"stage": "before", "client_photo_id": first}, files={
        "image": ("intake.jpg", sample_image(), "image/jpeg"),
    }).status_code == 404
    assert {row["id"] for row in checked(owner.get(photos))} == {first, second}
    with main.SessionLocal() as db:
        assert db.query(models.AuditEvent).filter_by(event_type="photo.uploaded").count() == 2
