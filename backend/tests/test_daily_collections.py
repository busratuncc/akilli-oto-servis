from datetime import timedelta
from decimal import Decimal
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

from fastapi.testclient import TestClient

from app import main, models, scheduling
from test_speech_and_estimate_changes import checked, deposit as record_test_deposit, proposal
from test_team_and_photos import create_invite
from test_work_order_review import clients, create_order, create_vehicle  # noqa: F401

REPORT = "/api/finance/daily-collections"
COUNT = f"{REPORT}/cash-count"


def approve_quote(owner, code):
    order = create_order(owner, create_vehicle(owner, code), "P0299")
    quote = checked(owner.post(f"/api/work-orders/{order['id']}/estimates", json={
        "valid_until": str(scheduling.workshop_today() + timedelta(days=2)),
        "deposit_mode": "fixed", "deposit_value": "300",
        "line_items": [{"item_type": "labor", "description": "İşçilik", "quantity": "1", "unit_price": "1000"}],
    }), 201)
    url = f"/api/estimates/{quote['id']}"
    share = checked(owner.post(f"{url}/send"))
    token = parse_qs(urlsplit(share["approval_url"]).fragment)["token"][0]
    with TestClient(main.app) as customer:
        checked(customer.post(f"/api/public/estimates/{quote['id']}/decision", json={
            "token": token, "decision": "approved",
        }))
    return order, url


def deposit(owner, url, method="bank_transfer"):
    return checked(owner.post(f"{url}/deposit", json={
        "amount": "300", "method": method, "reference": "FAST-01", "note": "Tahsilat kaydedildi",
    }))["deposit_payment"]


def day_report(owner, day):
    return checked(owner.get(REPORT, params={"day": day.isoformat()}))


def test_daily_totals_use_payment_rows_once_and_open_balance_switches_to_invoice(clients):
    owner, outsider = clients
    today = scheduling.workshop_today()
    order, url = approve_quote(owner, "GUN-01")
    advance = deposit(owner, url)
    before = day_report(owner, today)
    assert before["open_balances"][0]["invoice_id"] is None
    assert Decimal(before["outstanding_total"]) == 900
    checked(owner.patch(f"/api/work-orders/{order['id']}", json={"status": "completed"}))
    invoice = checked(owner.post(f"{url}/invoice", json={}), 201)
    after = day_report(owner, today)
    assert [move["id"] for move in after["movements"]] == [advance["id"]]
    assert after["movements"][0]["invoice_id"] == invoice["id"]
    assert after["open_balances"][0]["invoice_id"] == invoice["id"]
    assert Decimal(after["outstanding_total"]) == 900
    for amount, method in (("600", "cash"), ("300", "card_pos")):
        checked(owner.post(f"/api/invoices/{invoice['id']}/payments", json={"amount": amount, "method": method}), 201)
    paid = day_report(owner, today)
    assert Decimal(paid["totals"]["collected"]) == 1200
    assert {key: Decimal(paid["by_method"][key]["collected"]) for key in ("cash", "card_pos", "bank_transfer")} == {
        "cash": 600, "card_pos": 300, "bank_transfer": 300,
    }
    assert len(paid["movements"]) == 3 and not paid["open_balances"]
    assert Decimal(day_report(outsider, today)["totals"]["net"]) == 0


def test_daily_refunds_use_refund_date_and_include_cancelled_invoice(clients):
    owner, _ = clients
    today = scheduling.workshop_today()
    yesterday = today - timedelta(days=1)
    order, url = approve_quote(owner, "GUN-02")
    advance = deposit(owner, url, "cash")
    checked(owner.patch(f"/api/work-orders/{order['id']}", json={"status": "completed"}))
    invoice = checked(owner.post(f"{url}/invoice", json={}), 201)
    today_start, _ = scheduling.local_day_bounds(today)
    with main.SessionLocal() as db:
        db.get(models.Payment, UUID(advance["id"])).received_at = today_start - timedelta(seconds=1)
        db.commit()
    cancelled = checked(owner.post(f"{url}/cancel-and-refund", json={
        "reason": "Randevu iptal edildi", "manual_refund_confirmed": True,
    }))
    assert cancelled["status"] == "cancelled"
    previous = day_report(owner, yesterday)
    current = day_report(owner, today)
    assert Decimal(previous["by_method"]["cash"]["net"]) == 300
    assert Decimal(current["by_method"]["cash"]["net"]) == -300
    assert Decimal(current["totals"]["refunded"]) == 300
    assert current["movements"][0]["kind"] == "refund"
    assert current["movements"][0]["invoice_id"] == invoice["id"]
    assert not current["open_balances"]


def test_daily_collections_exclude_simulated_card_transactions(clients, monkeypatch):
    owner, _ = clients
    monkeypatch.setattr(main.settings, "test_card_payments_enabled", True)
    _, _, public, customer, access = proposal(owner)
    record_test_deposit(customer, public, access)
    report = day_report(owner, scheduling.workshop_today())
    assert report["movements"] == []
    assert Decimal(report["totals"]["collected"]) == 0


def test_cash_count_save_validates_versions_totals_and_permissions(clients):
    owner, other = clients
    today = scheduling.workshop_today()
    data = {"opening_cash": "100", "counted_cash": "90", "note": "  Kasa farkı  ", "version": None, "observed_net_cash": "0"}
    assert TestClient(main.app).get(REPORT).status_code == 401
    assert owner.get(REPORT, params={"day": str(today + timedelta(days=1))}).status_code == 422
    assert owner.put(COUNT, json={**data, "counted_cash": "90.001"}).status_code == 422
    first = checked(owner.put(COUNT, json=data))
    assert Decimal(first["expected_cash"]) == 100
    assert Decimal(first["difference"]) == -10
    assert first["note"] == "Kasa farkı"
    assert checked(owner.put(COUNT, json=data)) == first
    assert owner.put(COUNT, json={**data, "note": "Eski sayım"}).status_code == 409
    assert day_report(other, today)["cash_count"] is None

    _, url = approve_quote(owner, "GUN-03")
    deposit(owner, url, "cash")
    stale = {**data, "version": first["updated_at"]}
    assert owner.put(COUNT, json=stale).status_code == 409
    assert day_report(owner, today)["cash_count"] == first
    current = checked(owner.put(COUNT, json={**stale, "counted_cash": "399.50", "observed_net_cash": "300"}))
    assert Decimal(current["expected_cash"]) == 400
    assert Decimal(current["difference"]) == Decimal("-0.50")
    assert day_report(owner, today)["cash_count"] == current
    assert day_report(owner, today - timedelta(days=1))["cash_count"] is None

    _, invite = create_invite(owner, "shop2@example.com", "advisor")
    checked(other.post("/api/team/accept", json=invite))
    assert day_report(other, today)["cash_count"] == current
    assert other.put(COUNT, json=data).status_code == 403
