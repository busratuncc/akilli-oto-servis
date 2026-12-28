from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID, uuid4

from app import main, models
from test_speech_and_estimate_changes import deposit, extra, proposal
from test_team_and_photos import checked, create_invite
from test_work_order_review import clients, create_order, create_vehicle  # noqa: F401


def test_profit_uses_discounted_revenue_historical_parts_and_active_time(clients, monkeypatch):
    owner, other = clients
    order = create_order(owner, create_vehicle(owner, "PROFIT-01"), "P0299")
    base = f"/api/work-orders/{order['id']}"
    assert checked(owner.get(f"{base}/profit"))["invoice_state"] == "missing"
    assert other.get(f"{base}/profit").status_code == 404
    assert other.patch(f"{base}/costs", json={"hourly_labor_cost": 100}).status_code == 404
    _, token = create_invite(owner, "shop2@example.com", "advisor")
    checked(other.post("/api/team/accept", json=token))
    assert other.get(f"{base}/profit").status_code == 403
    assert other.patch(f"{base}/costs", json={"hourly_labor_cost": 100}).status_code == 403

    part = checked(owner.post("/api/inventory/parts", json={
        "sku": "COST-01", "name": "Filtre", "purchase_price": "120.01", "initial_quantity": 5,
    }), 201)
    invoice = checked(owner.post(f"{base}/invoice", json={
        "discount_amount": "60",
        "line_items": [
            {"item_type": "part", "inventory_part_id": part["id"], "description": "Stoktaki filtre",
             "quantity": "1.5", "unit_price": "200", "tax_rate": "10"},
            {"item_type": "part", "description": "Elle girilen parça", "quantity": 2, "unit_price": 100, "tax_rate": 1},
            {"item_type": "labor", "description": "Onarım", "quantity": 1, "unit_price": 500, "tax_rate": 20},
        ],
    }), 201)
    checked(owner.patch(f"/api/inventory/parts/{part['id']}", json={"purchase_price": "190.00"}))
    assert all("part_unit_cost" not in line for line in invoice["line_items"])
    result = checked(owner.get(f"{base}/profit"))
    assert Decimal(result["invoice_net"]) == 940
    assert Decimal(invoice["total_amount"]) > 940
    assert result["part_cost"] is None and result["labor_cost"] is None and result["gross_profit"] is None
    snapshots = {line["description"]: line for line in result["parts"]}
    assert Decimal(snapshots["Stoktaki filtre"]["unit_cost"]) == Decimal("120.01")
    manual_id = snapshots["Elle girilen parça"]["line_id"]
    assert snapshots["Elle girilen parça"]["unit_cost"] is None

    def costs(**payload):
        return owner.patch(f"{base}/costs", json=payload)

    assert costs(hourly_labor_cost="-1").status_code == 422
    assert costs(hourly_labor_cost="360", part_costs=[{"line_id": str(uuid4()), "unit_cost": "10"}]).status_code == 422
    assert checked(owner.get(f"{base}/profit"))["hourly_labor_cost"] is None
    with_inputs = checked(costs(hourly_labor_cost="360", part_costs=[{"line_id": manual_id, "unit_cost": "60.11"}]))
    assert Decimal(with_inputs["part_cost"]) == Decimal("300.24")
    assert with_inputs["gross_profit"] is None
    assert costs(hourly_labor_cost="300").status_code == 409
    assert costs(part_costs=[{"line_id": manual_id, "unit_cost": "61"}]).status_code == 409

    now = datetime.now(timezone.utc)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now.astimezone(tz) if tz else now.replace(tzinfo=None)

    monkeypatch.setattr(main, "datetime", Clock)
    for revision, (seconds, action, fields) in enumerate([
        (0, "start", {}),
        (900.05, "pause", {"reason": "parts"}),
        (7200, "resume", {}),
        (900, "finish", {}),
    ]):
        now += timedelta(seconds=seconds)
        checked(owner.post(f"{base}/repair-timer", json={"action": action, "revision": revision, **fields}))
        if action == "pause":
            preview = checked(owner.get(f"{base}/profit"))
            assert preview["provisional"] is True and Decimal(preview["labor_cost"]) == Decimal("90.01")
    final = checked(owner.get(f"{base}/profit"))
    assert final["provisional"] is False and final["active_seconds"] == 1800
    assert Decimal(final["labor_cost"]) == Decimal("180.01")
    assert Decimal(final["gross_profit"]) == Decimal("459.75")

    corrected = checked(costs(
        hourly_labor_cost="2000", previous_hourly_labor_cost="360",
        part_costs=[{"line_id": manual_id, "unit_cost": "0", "previous_unit_cost": "60.11"}],
    ))
    assert Decimal(corrected["gross_profit"]) == Decimal("-240.05")


def test_profit_handles_legacy_costs_approved_extras_and_cancelled_invoice(clients):
    owner, _ = clients
    order, url, public, customer, access = proposal(owner)
    path = f"/api/work-orders/{order['id']}"
    deposit(customer, public, access)
    part = checked(owner.post("/api/inventory/parts", json={
        "sku": "EX-COST", "name": "Ek parça", "purchase_price": "40", "initial_quantity": 5,
    }), 201)
    before = extra(owner, url, item_type="part", inventory_part_id=part["id"], unit_price="300")
    checked(customer.post(f"{public}/extras/{before}/decision", json={**access, "decision": "approved"}))
    invoice = checked(owner.post(f"{url}/invoice", json={}), 201)
    legacy = next(line for line in invoice["line_items"] if line["item_type"] == "part")
    with main.SessionLocal.begin() as db:
        db.get(models.InvoiceLineItem, UUID(legacy["id"])).part_unit_cost = None
    checked(owner.patch(f"/api/inventory/parts/{part['id']}", json={"purchase_price": "80"}))
    after = extra(owner, url, item_type="part", inventory_part_id=part["id"], unit_price="400")
    for _ in range(2):
        checked(customer.post(f"{public}/extras/{after}/decision", json={**access, "decision": "approved"}))
    read = checked(owner.get(f"{path}/profit"))
    assert Decimal(read["invoice_net"]) == 5700
    assert read["part_cost"] is None and read["gross_profit"] is None
    assert {line["unit_cost"] for line in read["parts"]} == {None, "80.00"}
    repaired = checked(owner.patch(f"{path}/costs", json={"part_costs": [{"line_id": legacy["id"], "unit_cost": 40}]}))
    assert Decimal(repaired["part_cost"]) == 120
    assert repaired["active_seconds"] is None and repaired["gross_profit"] is None
    checked(owner.post(f"{url}/cancel-and-refund", json={"reason": "İş iptal edildi", "return_unused_parts": True}))
    cancelled = checked(owner.get(f"{path}/profit"))
    assert cancelled["invoice_state"] == "cancelled" and cancelled["parts"] == []
    assert cancelled["invoice_net"] is None and cancelled["gross_profit"] is None
    assert owner.patch(f"{path}/costs", json={"part_costs": [{"line_id": legacy["id"], "unit_cost": 40}]}).status_code == 409
