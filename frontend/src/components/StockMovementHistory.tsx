import { useEffect, useState } from "react";
import { ArrowUpRight, Download } from "lucide-react";
import { Link } from "react-router-dom";

import { api } from "../api";
import { PdfDownloadButton } from "./PdfDownloadButton";
import { useI18n } from "../i18n";
import type { InventoryPart, StockMovementFilterType, StockMovementFilters, StockMovementPage, WorkOrder } from "../types";
import { formatDate, formatNumber, orderCode } from "../utils";

const emptyFilters: StockMovementFilters = { partId: "", startDate: "", endDate: "", movementType: "", workOrderId: "" };
const movementTypes: StockMovementFilterType[] = [
  "initial", "stock_in", "stock_out", "reservation_created", "reservation_released", "invoice_sale", "invoice_refund",
];
const summaryFields = ["incoming", "outgoing", "reserved", "returned"] as const;

export function StockMovementHistory({ partId, parts, revision, orders, vehicleCodes }: {
  partId?: string;
  parts: InventoryPart[];
  revision: number;
  orders: WorkOrder[];
  vehicleCodes: Map<string, string>;
}) {
  const { language, t } = useI18n();
  const [draft, setDraft] = useState(emptyFilters);
  const [filters, setFilters] = useState(emptyFilters);
  const [offset, setOffset] = useState(0);
  const [result, setResult] = useState<{ key: string; page: StockMovementPage | null }>();
  const [attempt, setAttempt] = useState(0);
  const key = JSON.stringify([partId, filters, revision, offset, attempt]);
  const page = result?.key === key ? result.page : undefined;
  const reversed = draft.startDate && draft.endDate && new Date(draft.startDate) > new Date(draft.endDate);
  const hasFilters = Object.values(filters).some(Boolean);
  const allParts = !partId;
  const appliedFilters = { ...filters, partId: partId ?? filters.partId };

  useEffect(() => {
    const controller = new AbortController();
    void api.stockMovementPage({ ...filters, partId: partId ?? filters.partId }, offset, controller.signal)
      .then((data) => {
        if (controller.signal.aborted) return;
        if (offset > 0 && data.items.length === 0) setOffset(0);
        else setResult({ key, page: data });
      })
      .catch(() => { if (!controller.signal.aborted) setResult({ key, page: null }); });
    return () => controller.abort();
  }, [partId, filters, offset, key]);

  return <section className={`stock-history${allParts ? " stock-history-overview" : ""}`} aria-labelledby="stock-history-heading">
    <div className="stock-history-heading">
      <h4 id="stock-history-heading">{t(allParts ? "inventory.allMovements" : "inventory.history")}</h4>
      {page && <div className="stock-history-export">
        <a className="ghost-button" href={api.stockMovementCsvUrl(appliedFilters)}>
          <Download size={15} aria-hidden="true" />{t("inventory.exportMovements")}
        </a>
        {allParts && <PdfDownloadButton pdfPath={(locale) => api.stockMovementPdfPath(appliedFilters, locale)} />}
      </div>}
    </div>
    <form className="stock-history-filters" onSubmit={(event) => {
      event.preventDefault();
      if (!reversed) {
        setOffset(0);
        setFilters(draft);
      }
    }}>
      {allParts && <div className="stock-history-filter-field">
        <label htmlFor="stock-movement-part">{t("inventory.movementPart")}</label>
        <select id="stock-movement-part" value={draft.partId} onChange={(event) => setDraft({ ...draft, partId: event.target.value })}>
          <option value="">{t("inventory.allParts")}</option>
          {parts.map((part) => <option key={part.id} value={part.id}>{part.sku} · {part.name}</option>)}
        </select>
      </div>}
      <label>{t("vehicleHistory.startDate")}<input type="date" value={draft.startDate}
        onChange={(event) => setDraft({ ...draft, startDate: event.target.value })} /></label>
      <label>{t("vehicleHistory.endDate")}<input type="date" value={draft.endDate}
        onChange={(event) => setDraft({ ...draft, endDate: event.target.value })} /></label>
      <div className="stock-history-filter-field">
        <label htmlFor="stock-movement-type">{t("inventory.movementType")}</label>
        <select id="stock-movement-type" value={draft.movementType} onChange={(event) => setDraft({
        ...draft, movementType: event.target.value as StockMovementFilters["movementType"],
        })}>
          <option value="">{t("common.all")}</option>
          {movementTypes.map((type) => <option key={type} value={type}>{t(`inventory.movement.${type}`)}</option>)}
        </select>
      </div>
      <div className="stock-history-filter-field">
        <label htmlFor="stock-movement-order">{t("inventory.movementWorkOrder")}</label>
        <select id="stock-movement-order" value={draft.workOrderId} onChange={(event) => setDraft({ ...draft, workOrderId: event.target.value })}>
          <option value="">{t("common.all")}</option>
          {orders.map((order) => <option key={order.id} value={order.id}>{orderCode(order.id)} · {vehicleCodes.get(order.vehicle_id) ?? order.customer_complaint}</option>)}
        </select>
      </div>
      <div className="stock-history-filter-actions">
        <button type="submit" className="secondary-button" disabled={Boolean(reversed)}>{t("vehicleHistory.applyDates")}</button>
        <button type="button" className="ghost-button" disabled={!hasFilters && !Object.values(draft).some(Boolean)} onClick={() => {
          setDraft(emptyFilters);
          setFilters(emptyFilters);
          setOffset(0);
        }}>{t("vehicleHistory.clearDates")}</button>
      </div>
      {reversed && <p className="inline-warning" role="alert">{t("vehicleHistory.reversedDates")}</p>}
    </form>
    {allParts && !!page?.totals.length && <section className="stock-movement-summary" aria-labelledby="stock-movement-summary-heading">
      <h5 id="stock-movement-summary-heading">{t("inventory.movementSummary")}</h5>
      <div className="stock-movement-summary-groups">
        {page.totals.map((total) => <dl key={total.unit} className="stock-movement-summary-unit"
          aria-label={t(`inventory.unit.${total.unit}`)}>
          {summaryFields.map((field) => <div key={field}>
            <dt>{t(`inventory.movementTotals.${field}`)}</dt>
            <dd>{formatNumber(Number(total[field]), language)} <small>{t(`inventory.unit.${total.unit}`)}</small></dd>
          </div>)}
        </dl>)}
      </div>
      <p>{t("inventory.movementSummaryHelp")}</p>
    </section>}
    {page === undefined ? <p role="status">{t("common.loading")}</p>
      : page === null ? <div className="stock-reservations-error" role="alert">
        <p>{t("inventory.historyError")}</p>
        <button type="button" className="ghost-button" onClick={() => {
          setAttempt((value) => value + 1);
        }}>{t("common.refresh")}</button>
      </div>
      : page.items.length === 0 ? <p role="status">{t(hasFilters ? "inventory.noFilteredMovements" : "inventory.noMovements")}</p>
      : <>
        <ul>
          {page.items.map((item) => {
            const change = Number(item.quantity_delta);
            const movementType = item.reference_type === "invoice_refund" ? "invoice_refund" : item.movement_type;
            const note = item.notes === item.reference_number ? null : item.notes;
            const unitLabel = t(`inventory.unit.${item.part_unit}`);
            return <li key={item.id}>
              {allParts && <div className="stock-history-part">
                <Link to={`/inventory?part=${item.part_id}`}>{item.part_name} <ArrowUpRight size={13} aria-hidden="true" /></Link>
                <small>{item.part_sku}</small>
              </div>}
              <div className="stock-history-main">
                <strong>{t(`inventory.movement.${movementType}`)}</strong>
                <time dateTime={item.created_at}>{formatDate(item.created_at, language, "Europe/Istanbul")}</time>
                {item.work_order_id && <Link to={`/work-orders?order=${item.work_order_id}`}>
                  {orderCode(item.work_order_id)} <ArrowUpRight size={13} aria-hidden="true" />
                </Link>}
                {item.reference_number && <small>{item.reference_number}</small>}
                {note && <small>{note}</small>}
              </div>
              <div className="stock-history-amount">
                <strong className={change >= 0 ? "positive" : "negative"}>
                  {change > 0 ? "+" : ""}{formatNumber(change, language)} {unitLabel}
                </strong>
                <small>{t("inventory.historyBalance", { amount: formatNumber(Number(item.balance_after), language), unit: unitLabel })}</small>
              </div>
            </li>;
          })}
        </ul>
        {(offset > 0 || page.next_offset !== null) && <div className="stock-history-pagination">
          <button type="button" className="ghost-button" disabled={offset === 0}
            onClick={() => setOffset((current) => Math.max(0, current - 12))}>{t("evaluation.previousPage")}</button>
          <button type="button" className="ghost-button" disabled={page.next_offset === null}
            onClick={() => setOffset(page.next_offset ?? offset)}>{t("evaluation.nextPage")}</button>
        </div>}
      </>}
  </section>;
}
