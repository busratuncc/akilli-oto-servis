from datetime import timedelta
from decimal import Decimal
from urllib.parse import parse_qs, urlsplit

from fastapi.testclient import TestClient

from app import finance, main, scheduling
from test_speech_and_estimate_changes import checked, deposit, extra
from test_work_order_review import clients, create_order, create_vehicle  # noqa: F401


def items():
    return [
        {"item_type": "labor", "description": "İşçilik", "quantity": "1", "unit_price": "1000", "tax_rate": "20"},
        {"item_type": "part", "description": "Parça", "quantity": "1", "unit_price": "500", "tax_rate": "10"},
    ]


def breakdown(response, key="tax_breakdown"):
    return {
        Decimal(group["tax_rate"]): (Decimal(group["taxable_amount"]), Decimal(group["tax_amount"]))
        for group in response[key]
    }


def test_rounding_allocates_discount_cents_in_a_stable_order():
    groups = finance.tax_breakdown(
        [(Decimal("0.05"), Decimal("20")), (Decimal("0.05"), Decimal("10")), (Decimal("0.05"), Decimal("0"))],
        Decimal("0.02"), Decimal("20"),
    )
    assert [(group.tax_rate, group.taxable_amount, group.tax_amount) for group in groups] == [
        (0, Decimal("0.04"), Decimal("0.00")),
        (10, Decimal("0.04"), Decimal("0.00")),
        (20, Decimal("0.05"), Decimal("0.01")),
    ]


def test_direct_invoice_supports_explicit_zero_and_document_fallback(clients):
    shop, _ = clients
    order = create_order(shop, create_vehicle(shop, "VAT-DIRECT"), "P0299")
    path = f"/api/work-orders/{order['id']}/invoice"
    lines = items()
    lines[0]["tax_rate"] = "0"
    del lines[1]["tax_rate"]
    assert shop.post(path, json={"line_items": [{**lines[0], "tax_rate": "101"}]}).status_code == 422
    invoice = checked(shop.post(path, json={
        "line_items": lines, "discount_amount": "150", "tax_rate": "8",
    }), 201)
    assert breakdown(invoice) == {0: (Decimal("900"), Decimal("0")), 8: (Decimal("450"), Decimal("36"))}
    assert Decimal(invoice["tax_amount"]) == Decimal("36")
    assert Decimal(invoice["total_amount"]) == Decimal("1386")
    rates = [item["tax_rate"] for item in invoice["line_items"]]
    assert Decimal(rates[0]) == 0
    assert rates[1] is None


def test_approved_mixed_vat_and_extras_match_invoice_and_balance(clients):
    shop, _ = clients
    vehicle = create_vehicle(shop, "VAT-MIXED")
    order = create_order(shop, vehicle, "P0299")
    offer = checked(shop.post(f"/api/work-orders/{order['id']}/estimates", json={
        "valid_until": (scheduling.workshop_today() + timedelta(days=5)).isoformat(),
        "line_items": items(), "discount_amount": "150", "deposit_mode": "fixed", "deposit_value": "200",
    }), 201)
    base = {10: (Decimal("450"), Decimal("45")), 20: (Decimal("900"), Decimal("180"))}
    assert breakdown(offer) == base
    assert Decimal(offer["total_amount"]) == Decimal("1575")

    url = f"/api/estimates/{offer['id']}"
    public = f"/api/public/estimates/{offer['id']}"
    draft = checked(shop.patch(url, json={"notes": "Kalem oranları korunur"}))
    assert breakdown(draft) == base
    link = checked(shop.post(f"{url}/send"))["approval_url"]
    customer = TestClient(main.app)
    access = {"token": parse_qs(urlsplit(link).fragment)["token"][0]}
    details = checked(customer.post(f"{public}/details", json=access))
    assert breakdown(details) == base
    assert {Decimal(line["tax_rate"]) for line in details["line_items"]} == {10, 20}
    checked(customer.post(f"{public}/decision", json={**access, "decision": "approved"}))
    deposit(customer, public, access)

    first = extra(shop, url, unit_price="100", tax_rate="1")
    approved = checked(customer.post(f"{public}/extras/{first}/decision", json={**access, "decision": "approved"}))
    assert Decimal(approved["revised_total"]) == Decimal("1676")
    assert breakdown(approved, "revised_tax_breakdown") == {**base, 1: (Decimal("100"), Decimal("1"))}
    invoice = checked(shop.post(f"{url}/invoice", json={}), 201)
    assert Decimal(invoice["total_amount"]) == Decimal("1676")
    assert Decimal(invoice["balance_due"]) == Decimal("1476")
    assert breakdown(invoice) == breakdown(approved, "revised_tax_breakdown")

    second = extra(shop, url, unit_price="250", tax_rate="10")
    decision_path = f"{public}/extras/{second}/decision"
    for _ in range(2):
        approved = checked(customer.post(decision_path, json={**access, "decision": "approved"}))
    invoice = checked(shop.get(f"/api/invoices/{invoice['id']}"))
    assert Decimal(invoice["total_amount"]) == Decimal(approved["revised_total"]) == Decimal("1951")
    assert Decimal(invoice["balance_due"]) == Decimal("1751")
    assert Decimal(invoice["tax_amount"]) == Decimal("251")
    assert breakdown(invoice) == breakdown(approved, "revised_tax_breakdown")
    assert breakdown(invoice)[10] == (Decimal("700"), Decimal("70"))
