from datetime import timedelta
from io import BytesIO
from urllib.parse import parse_qs, urlsplit

from fastapi.testclient import TestClient
from pypdf import PdfReader

from app import main, scheduling
from test_speech_and_estimate_changes import checked, deposit, extra
from test_team_and_photos import create_invite
from test_work_order_review import clients, create_order, create_vehicle  # noqa: F401


def pdf_pages(response, document_number):
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/pdf"
    assert response.headers["content-disposition"] == f'attachment; filename="{document_number}.pdf"'
    assert response.headers["cache-control"] == "private, no-store"
    assert response.content.startswith(b"%PDF-")
    return [page.extract_text() for page in PdfReader(BytesIO(response.content)).pages]


def test_estimate_and_invoice_pdf_show_saved_rates_totals_and_authorization(clients):
    owner, employee = clients
    order = create_order(owner, create_vehicle(owner, "PDF-01"), "P0299")
    order_path = f"/api/work-orders/{order['id']}"
    quote = checked(owner.post(f"{order_path}/estimates", json={
        "valid_until": (scheduling.workshop_today() + timedelta(days=5)).isoformat(),
        "discount_amount": "150", "deposit_mode": "fixed", "deposit_value": "200",
        "line_items": [
            {"item_type": "labor", "description": "Şanzıman işçiliği", "quantity": 1, "unit_price": "1000", "tax_rate": "20"},
            {"item_type": "part", "description": "Ön sağ ölçüm & filtre", "quantity": 1, "unit_price": "500", "tax_rate": "10"},
        ],
    }), 201)
    estimate_path = f"/api/estimates/{quote['id']}"
    estimate_pdf = f"{estimate_path}/pdf"
    link = checked(owner.post(f"{estimate_path}/send"))["approval_url"]
    public = f"/api/public/estimates/{quote['id']}"
    token = parse_qs(urlsplit(link).fragment)["token"][0]
    customer = TestClient(main.app)
    checked(customer.post(f"{public}/decision", json={"token": token, "decision": "approved"}))
    deposit(customer, public, {"token": token})
    approved = extra(owner, estimate_path, description="Yağ ölçümü", unit_price="100", tax_rate="1")
    checked(customer.post(f"{public}/extras/{approved}/decision", json={"token": token, "decision": "approved"}))
    pending = extra(owner, estimate_path, description="Bekleyen masraf", unit_price="150", tax_rate="20")

    offer_text = "\n".join(pdf_pages(owner.get(estimate_pdf), quote["estimate_number"]))
    for value in ("Servis teklifi", "Şanzıman işçiliği", "Ön sağ ölçüm & filtre", "Yağ ölçümü",
                  "%20", "%10", "%1", "KDV dökümü", "1.676,00", "1.476,00", "226,00"):
        assert value in offer_text
    assert "Bekleyen masraf" not in offer_text
    assert token not in offer_text

    checked(owner.post(f"{estimate_path}/extras/{pending}/withdraw"))
    invoice = checked(owner.post(f"{estimate_path}/invoice", json={}), 201)
    invoice_pdf = f"/api/invoices/{invoice['id']}/pdf"
    invoice_text = "\n".join(pdf_pages(owner.get(f"{invoice_pdf}?language=en"), invoice["invoice_number"]))
    for value in ("Service invoice summary", "Şanzıman işçiliği", "Ön sağ ölçüm & filtre",
                  "20%", "10%", "1%", "VAT breakdown", "1,676.00", "1,476.00", "226.00"):
        assert value in invoice_text

    for path in (estimate_pdf, invoice_pdf):
        assert customer.get(path).status_code == 401
        assert employee.get(path).status_code == 404
    _, invite = create_invite(owner, "shop2@example.com", "mechanic")
    checked(employee.post("/api/team/accept", json=invite))
    assert employee.get(estimate_pdf).status_code == employee.get(invoice_pdf).status_code == 403
    member = checked(owner.get("/api/team/members"))[0]
    assert owner.patch(f"/api/team/members/{member['id']}", json={"role": "advisor"}).status_code == 204
    assert employee.get(estimate_pdf).status_code == employee.get(invoice_pdf).status_code == 200


def test_invoice_pdf_repeats_line_headers_and_preserves_legacy_rate(clients):
    owner, _ = clients
    order = create_order(owner, create_vehicle(owner, "PDF-02"), "P0299")
    invoice = checked(owner.post(f"/api/work-orders/{order['id']}/invoice", json={
        "tax_rate": "8",
        "line_items": [
            {
                "item_type": "labor", "description": f"Kalem {index:03d} - Türkçe açıklama " + "ölçüm " * 24,
                "quantity": 1, "unit_price": "100",
            }
            for index in range(1, 61)
        ],
    }), 201)
    pages = pdf_pages(owner.get(f"/api/invoices/{invoice['id']}/pdf"), invoice["invoice_number"])
    assert len(pages) > 1
    assert all("Hizmet / parça" in page for page in pages if "Kalem " in page)
    assert "Kalem 001" in pages[0]
    assert "Kalem 060" in "\n".join(pages[1:])
    assert "%8" in pages[0]
    assert "6.480,00" in pages[-1]
