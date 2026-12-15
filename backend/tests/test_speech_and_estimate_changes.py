from datetime import timedelta
from decimal import Decimal
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient

from app import main, scheduling, speech_evaluation
from app.config import settings
from test_work_order_review import clients, create_order, create_vehicle  # noqa: F401


def test_turkish_normalization_errors_and_obd_sets():
    exact = speech_evaluation.measure("IŞIK, İKİ: p0299!", "ışık iki P0299")
    assert exact["word_errors"] == exact["character_errors"] == 0
    changed = speech_evaluation.measure("Araç P0299 P0401", "Araç p0299 P0587")
    assert (changed["word_errors"], changed["reference_words"]) == (1, 3)
    assert changed["matched_codes"] == ["P0299"]
    assert changed["missing_codes"] == ["P0401"]
    assert changed["extra_codes"] == ["P0587"]
    symptoms = speech_evaluation.measure("Duman, titreşim", "Duman, hararet")
    assert symptoms["matched_symptoms"] == ["egzoz dumanı"]
    assert symptoms["missing_symptoms"] == ["titreşim"]
    assert symptoms["extra_symptoms"] == ["hararet"]
    mileage = speech_evaluation.measure("Araç 85.200 kilometrede", "10 bin liralık iş, araç 85 bin 200 km'de")
    assert mileage["reference_mileage"] == mileage["extracted_mileage"] == 85200
    assert speech_evaluation.measure("10 bin lira", "15 bin lira")["extracted_mileage"] is None
    assert speech_evaluation.measure("Araç 85.200 kilometrede", "Araç 85200 kilometrede")["word_errors"] == 0
    with pytest.raises(ValueError):
        speech_evaluation.measure("...", "P0299")


def test_speech_evaluation_persists_and_links_only_owned_approved_review(clients):
    shop, other = clients
    transcript = "Araç 120 bin kilometrede P0299 kodu verdi"
    order = create_order(
        shop, create_vehicle(shop, "SPK-01"), "P0587",
        voice_transcript=transcript, mileage=121_000, approved_by_mechanic=True,
    )
    sample = {
        "sample_label": "S-01", "environment": "quiet", "provider": "test-transcript",
        "reference": "Araç 121 bin kilometrede P0587 kodu verdi", "transcript": transcript,
        "work_order_id": order["id"],
    }
    path = "/api/speech-evaluations"
    response = shop.post(path, json=sample)
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["metrics"]["word_errors"] == 2
    assert (body["metrics"]["reference_mileage"], body["metrics"]["extracted_mileage"]) == (121000, 120000)
    assert {"mileage", "dtc_codes"} <= set(body["corrected_fields"])
    assert shop.post(path, json={**sample, "transcript": "Başka kayıt"}).status_code == 422
    assert other.post(path, json=sample).status_code == 404
    assert other.get(path).json() == []
    assert shop.get(path).json()[0]["id"] == body["id"]
    assert TestClient(main.app).get(path).status_code == 401


def checked(response, status=200):
    assert response.status_code == status, response.text
    return response.json()


def proposal(shop):
    order = create_order(shop, create_vehicle(shop, "EXT-01"), "P0299")
    base = checked(shop.post(f"/api/work-orders/{order['id']}/estimates", json={
        "valid_until": str(scheduling.workshop_today() + timedelta(days=5)),
        "tax_rate": "20", "deposit_mode": "fixed", "deposit_value": "1000",
        "line_items": [{"item_type": "labor", "description": "İlk işçilik", "quantity": "1", "unit_price": "5000"}],
    }), 201)
    url = f"/api/estimates/{base['id']}"
    share = checked(shop.post(f"{url}/send"))
    token = parse_qs(urlsplit(share["approval_url"]).fragment)["token"][0]
    public = f"/api/public/estimates/{base['id']}"
    customer = TestClient(main.app)
    access = {"token": token}
    checked(customer.post(f"{public}/decision", json={**access, "decision": "approved"}))
    return order, url, public, customer, access


def deposit(customer, public, access):
    start = checked(customer.post(f"{public}/payment/start", json={**access, "stage": "deposit"}), 201)
    challenge_token = parse_qs(urlsplit(start["redirect_url"]).fragment)["token"][0]
    result = checked(customer.post(f"{public}/payment/{start['challenge_id']}/verify", json={
        **access, "challenge_token": challenge_token, "code": settings.test_3d_secure_code,
    }))
    assert result["status"] == "succeeded"


def extra(shop, url, **override):
    body = checked(shop.post(f"{url}/extras", json={
        "item_type": "labor", "description": "Ek işçilik", "reason": "Kontrolde tespit edildi",
        "quantity": "1", "unit_price": "1250", **override,
    }), 201)
    return body["extras"][-1]["id"]


def test_fractional_amounts_keep_approved_total_after_invoice_conversion(clients):
    shop, _ = clients
    order = create_order(shop, create_vehicle(shop, "VAT-01"), "P0299")
    quote = checked(shop.post(f"/api/work-orders/{order['id']}/estimates", json={
        "valid_until": str(scheduling.workshop_today() + timedelta(days=5)),
        "tax_rate": "20", "discount_amount": "0.01", "deposit_mode": "percent", "deposit_value": "20",
        "line_items": [
            {"item_type": "labor", "description": "Kesirli işçilik", "quantity": "1.01", "unit_price": "35.50"},
            {"item_type": "part", "description": "Kesirli sarf malzemesi", "quantity": "1.01", "unit_price": "35.50"},
        ],
    }), 201)
    assert [Decimal(line["line_total"]) for line in quote["line_items"]] == [Decimal("35.86")] * 2
    assert Decimal(quote["subtotal"]) == Decimal("71.72")
    assert Decimal(quote["tax_amount"]) == Decimal("14.34")
    assert Decimal(quote["total_amount"]) == Decimal("86.05")
    assert Decimal(quote["deposit_required"]) == Decimal("17.21")

    url = f"/api/estimates/{quote['id']}"
    public = f"/api/public/estimates/{quote['id']}"
    share = checked(shop.post(f"{url}/send"))
    access = {"token": parse_qs(urlsplit(share["approval_url"]).fragment)["token"][0]}
    customer = TestClient(main.app)
    checked(customer.post(f"{public}/decision", json={**access, "decision": "approved"}))
    deposit(customer, public, access)
    item = extra(shop, url, unit_price="0.02")
    revised = checked(customer.post(f"{public}/extras/{item}/decision", json={**access, "decision": "approved"}))
    assert Decimal(revised["revised_total"]) == Decimal("86.08")
    assert Decimal(revised["balance_due"]) == Decimal("68.87")

    invoice = checked(shop.post(f"{url}/invoice", json={}), 201)
    assert Decimal(invoice["total_amount"]) == Decimal(revised["revised_total"])
    assert Decimal(invoice["tax_amount"]) == Decimal("14.35")
    assert Decimal(invoice["paid_amount"]) == Decimal("17.21")
    assert Decimal(invoice["balance_due"]) == Decimal("68.87")


def test_extras_before_after_invoice_preserve_deposit_and_pending_gate(clients):
    shop, other = clients
    order, url, public, customer, access = proposal(shop)
    assert shop.post(f"{url}/extras", json={
        "item_type": "labor", "description": "Ek işlem", "reason": "Kontrol",
        "quantity": "1", "unit_price": "1",
    }).status_code == 409
    deposit(customer, public, access)
    first = extra(shop, url)
    assert shop.post(f"{url}/invoice", json={}).status_code == 409
    assert Decimal(checked(customer.post(f"{public}/details", json=access))["revised_total"]) == 6000
    assert other.post(f"{url}/extras/{first}/withdraw").status_code == 404
    approved = checked(customer.post(f"{public}/extras/{first}/decision", json={**access, "decision": "approved"}))
    assert (Decimal(approved["revised_total"]), Decimal(approved["balance_due"])) == (7500, 6500)
    invoice = checked(shop.post(f"{url}/invoice", json={}), 201)
    invoice_url = f"/api/invoices/{invoice['id']}"
    assert (Decimal(invoice["total_amount"]), Decimal(invoice["paid_amount"])) == (7500, 1000)
    part = checked(shop.post("/api/inventory/parts", json={
        "sku": "EX-01", "name": "Ek parça", "initial_quantity": "4",
    }), 201)
    second = extra(shop, url, item_type="part", inventory_part_id=part["id"], unit_price="300")
    assert shop.post(f"{invoice_url}/payments", json={"amount": "10", "method": "cash"}).status_code == 409
    decision = f"{public}/extras/{second}/decision"
    for _ in range(2):
        checked(customer.post(decision, json={**access, "decision": "approved"}))
    assert customer.post(decision, json={**access, "decision": "rejected"}).status_code == 409
    invoice = checked(shop.get(invoice_url))
    assert (Decimal(invoice["total_amount"]), Decimal(invoice["balance_due"])) == (7860, 6860)
    assert len(invoice["line_items"]) == 3
    listed = checked(shop.get("/api/estimates"))[0]
    assert listed["status"] == "converted"
    assert listed["invoice_summary"] == {
        field: invoice[field] for field in ("status", "total_amount", "paid_amount", "balance_due")
    }
    third = extra(shop, url)
    checked(customer.post(f"{public}/extras/{third}/decision", json={**access, "decision": "rejected"}))
    assert Decimal(checked(shop.get(invoice_url))["total_amount"]) == 7860

    fourth = extra(shop, url)
    assert shop.post(f"/api/work-orders/{order['id']}/deliver").status_code == 409
    checked(shop.post(f"{url}/extras/{fourth}/withdraw"))
    refund = checked(shop.post(f"{url}/cancel-and-refund", json={
        "reason": "Müşteri işlemi iptal etti", "return_unused_parts": True,
    }))
    assert refund["status"] == "cancelled"
    assert refund["deposit_state"] == "refunded"
    assert Decimal(refund["refund"]["amount"]) == 1000
    retry = checked(shop.post(f"{url}/cancel-and-refund", json={"reason": "Tekrar deneme"}))
    assert retry["refund"]["reference"] == refund["refund"]["reference"]
    cancelled = checked(shop.get(invoice_url))
    assert cancelled["status"] == "cancelled"
    assert refund["invoice_summary"]["status"] == "cancelled"
    assert Decimal(cancelled["balance_due"]) == Decimal(cancelled["paid_amount"]) == 0
    assert cancelled["payments"][0]["refund"]["reference"] == refund["refund"]["reference"]
    assert checked(shop.get(f"/api/work-orders/{order['id']}"))["status"] == "cancelled"
    assert shop.patch(f"/api/work-orders/{order['id']}", json={"status": "inspection"}).status_code == 409
    assert Decimal(checked(shop.get("/api/inventory/parts"))[0]["stock_quantity"]) == 4
    movements = checked(shop.get("/api/inventory/movements", params={"part_id": part["id"]}))
    returned = next(item for item in movements if item["reference_type"] == "invoice_refund")
    assert (returned["work_order_id"], returned["reference_number"]) == (order["id"], invoice["invoice_number"])
    assert Decimal(returned["quantity_delta"]) == 1
    assert Decimal(returned["balance_after"]) == 4
    assert Decimal(checked(shop.get("/api/finance/summary"))["collected_total"]) == 0
    assert checked(customer.post(f"{public}/details", json=access))["refund"]["reference"] == refund["refund"]["reference"]


def test_refund_without_invoice_withdraws_pending_extra_and_keeps_history(clients):
    shop, other = clients
    order, url, public, customer, access = proposal(shop)
    deposit(customer, public, access)
    item = extra(shop, url)
    assert other.post(f"{url}/cancel-and-refund", json={"reason": "Başka atölye"}).status_code == 404
    refunded = checked(shop.post(f"{url}/cancel-and-refund", json={"reason": "İş başlatılmadan iptal edildi"}))
    assert refunded["extras"][0]["status"] == "withdrawn"
    assert refunded["converted_invoice_id"] is None
    assert Decimal(checked(shop.get("/api/finance/summary"))["collected_total"]) == 0
    assert customer.post(f"{public}/extras/{item}/decision", json={**access, "decision": "approved"}).status_code == 409
    assert checked(shop.get(f"/api/work-orders/{order['id']}"))["status"] == "cancelled"
