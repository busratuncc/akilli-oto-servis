from io import BytesIO
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

from fastapi.testclient import TestClient
from pypdf import PdfReader

from app import main, models
from test_speech_and_estimate_changes import proposal
from test_team_and_photos import checked, sample_image
from test_work_order_review import clients, create_order, create_vehicle  # noqa: F401


def pdf_text(response):
    assert response.status_code == 200, response.text[:200]
    assert response.headers["content-type"] == "application/pdf"
    assert response.headers["cache-control"] == "private, no-store"
    assert "-teslim.pdf" in response.headers["content-disposition"]
    return "\n".join(page.extract_text() for page in PdfReader(BytesIO(response.content)).pages)


def test_delivery_snapshots_customer_summary_and_protects_photos_and_receipt(clients):
    owner, outsider = clients
    order, quote, estimate_public, customer, estimate_access = proposal(owner)
    order_id = order["id"]
    base = f"/api/work-orders/{order_id}"
    tracking = f"/api/public/service-tracking/{order_id}"
    receipt = f"{base}/handover/pdf"
    details = {
        "service_summary": " Yağ ve filtre değiştirildi. ",
        "maintenance": {"title": " Periyodik bakım ", "due_date": "2030-05-20", "due_mileage": 135000},
    }
    checked(owner.post(f"{quote}/deposit", json={"amount": "1000", "method": "cash", "note": "Teslim kaporası"}))
    checked(owner.patch(base, json={"status": "completed", "actions": "Özel atölye notu", "diagnosis": "İç teşhis"}))
    inspection = checked(owner.post(f"{base}/inspection"), 201)
    control = checked(owner.patch(f"/api/inspections/{inspection['id']}", json={
        "notes": "Kontrolün iç notu",
        "items": [{"item_key": inspection["items"][0]["item_key"], "condition": "critical", "measurement": "İç ölçüm"}],
    }))
    assert control["unresolved_critical_count"] == 1
    invoice = checked(owner.post(f"{quote}/invoice", json={}), 201)
    assert owner.post(f"{base}/deliver", json=details).status_code == 409
    assert owner.get(receipt).status_code == 409
    assert owner.get(f"{base}/handover/tracking-link").status_code == 409
    upload = lambda stage: checked(owner.post(f"{base}/photos", data={"stage": stage},
                                              files={"image": ("photo.jpg", sample_image(), "image/jpeg")}), 201)
    private, shared = upload("before"), upload("after")
    checked(owner.patch(f"{base}/photos/{shared['id']}", json={"shared_with_customer": True}), 204)
    checked(owner.post(f"/api/invoices/{invoice['id']}/payments", json={"method": "cash", "amount": invoice["balance_due"]}), 201)
    ready = checked(owner.get(f"{base}/handover"))
    assert ready["inspection"]["items"][0]["measurement"] == "İç ölçüm"
    assert ready["customer_handover"] is None
    assert owner.post(f"{base}/deliver", json={"maintenance": {"title": "  ", "due_mileage": -1}}).status_code == 422
    assert outsider.post(f"{base}/deliver", json=details).status_code == 404
    assert outsider.get(receipt).status_code == 404

    checked(owner.post(f"{base}/deliver", json=details))
    checked(owner.post(f"{base}/deliver", json={"service_summary": "Yeniden yazma denemesi"}))
    link = checked(owner.get(f"{base}/handover/tracking-link"))["tracking_url"]
    access = {"token": parse_qs(urlsplit(link).fragment)["token"][0]}
    shared_tracking = checked(customer.post(f"{tracking}/details", json=access))
    assert shared_tracking["service_progress"]["status"] == "delivered"
    assert shared_tracking["handover"]["service_summary"] == "Yağ ve filtre değiştirildi."
    assert shared_tracking["handover"]["maintenance"]["title"] == "Periyodik bakım"
    assert [picture["id"] for picture in shared_tracking["photos"]] == [shared["id"]]
    assert "inspection" not in shared_tracking
    assert "İç ölçüm" not in str(shared_tracking) and "Özel atölye notu" not in str(shared_tracking)
    assert checked(customer.post(f"{estimate_public}/details", json=estimate_access))["handover"] == shared_tracking["handover"]
    assert customer.post(f"{tracking}/photos/{private['id']}", json=access).status_code == 404
    photo = customer.post(f"{tracking}/photos/{shared['id']}", json=access)
    assert photo.status_code == 200 and photo.headers["content-type"] == "image/jpeg"
    assert photo.headers["cache-control"] == "private, no-store"
    assert customer.post(f"{tracking}/handover/pdf", json={"token": "x" * 50}).status_code == 404
    other = create_order(outsider, create_vehicle(outsider, "OTHER-RECEIPT"), "P0300")
    assert customer.post(f"/api/public/service-tracking/{other['id']}/handover/pdf", json=access).status_code == 404

    for response in (owner.get(receipt), customer.post(f"{tracking}/handover/pdf", json=access),
                     customer.post(f"{estimate_public}/handover/pdf", json=estimate_access)):
        text = pdf_text(response)
        assert "Araç teslim fişi" in text and "Yağ ve filtre değiştirildi." in text
        assert "Periyodik bakım" in text and "135.000 km" in text
        assert "İç ölçüm" not in text and "Özel atölye notu" not in text
    assert "Vehicle handover receipt" in pdf_text(owner.get(receipt, params={"language": "en"}))
    checked(owner.patch(f"{base}/photos/{shared['id']}", json={"shared_with_customer": False}), 204)
    assert customer.post(f"{tracking}/photos/{shared['id']}", json=access).status_code == 404
    assert not checked(customer.post(f"{tracking}/details", json=access))["photos"]


def test_old_delivery_without_explicit_customer_summary_still_has_a_receipt(clients):
    owner, _ = clients
    order_id = create_order(owner, create_vehicle(owner, "OLD-DELIVERY"), "P0299")["id"]
    with main.SessionLocal.begin() as db:
        order = db.get(models.WorkOrder, UUID(order_id))
        order.status = "completed"
        order.delivered_at = order.created_at
        order.actions = "Bu iç not paylaşıma açılmadı"
    handover = checked(owner.get(f"/api/work-orders/{order_id}/handover"))
    assert handover["inspection"] is None
    assert handover["customer_handover"]["service_summary"] is None
    assert "Bu iç not" not in pdf_text(owner.get(f"/api/work-orders/{order_id}/handover/pdf"))
