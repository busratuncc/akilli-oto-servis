from datetime import datetime
from decimal import Decimal

from app import finance, models, repair_timer, schemas


def read(order: models.WorkOrder, invoice: models.Invoice | None, now: datetime) -> schemas.WorkOrderProfitRead:
    active_ms = repair_timer.active_milliseconds(order, now) if order.repair_timer_revision else None
    labor_cost = (
        finance.money(order.hourly_labor_cost * active_ms / 3_600_000)
        if order.hourly_labor_cost is not None and active_ms is not None else None
    )
    invoice_state = "missing" if invoice is None else "cancelled" if invoice.status == "cancelled" else "issued"
    invoice_net = None
    part_cost = None
    gross_profit = None
    parts = []
    if invoice is not None and invoice_state == "issued":
        invoice_net = finance.money(invoice.subtotal - invoice.discount_amount)
        parts = [
            schemas.WorkOrderPartCostRead(
                line_id=line.id, description=line.description, quantity=line.quantity, unit_cost=line.part_unit_cost,
            )
            for line in invoice.line_items if line.item_type == "part"
        ]
        if all(part.unit_cost is not None for part in parts):
            part_cost = sum((finance.money(part.quantity * part.unit_cost) for part in parts), Decimal("0.00"))
        if part_cost is not None and labor_cost is not None:
            gross_profit = invoice_net - part_cost - labor_cost
    return schemas.WorkOrderProfitRead(
        invoice_state=invoice_state,
        currency=invoice.currency if invoice else "TRY",
        provisional=order.status not in {"completed", "cancelled"},
        invoice_net=invoice_net,
        active_seconds=active_ms // 1000 if active_ms is not None else None,
        part_cost=part_cost,
        hourly_labor_cost=order.hourly_labor_cost,
        labor_cost=labor_cost,
        gross_profit=gross_profit,
        parts=parts,
    )
