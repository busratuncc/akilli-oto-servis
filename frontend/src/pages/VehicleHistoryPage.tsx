import { useEffect, useState } from "react";
import { ArrowLeft, ArrowUpRight, CalendarDays, CarFront, ClipboardList, ReceiptText } from "lucide-react";
import { Link, useParams, useSearchParams } from "react-router-dom";

import { api, ApiError } from "../api";
import { PdfDownloadButton } from "../components/PdfDownloadButton";
import { StatusBadge } from "../components/StatusBadge";
import { formatVehicleFuel } from "../components/VehicleSpecFields";
import { useI18n } from "../i18n";
import type { VehicleHistory } from "../types";
import { formatCurrency, formatDate, formatNumber, orderCode } from "../utils";

const eventStatuses = {
  appointment: "schedule.status",
  inspection: "inspection.status",
  reminder: "schedule.dueState",
  repair_completed: "",
  delivered: "",
};

const workshopTimeZone = "Europe/Istanbul";

function DateFilter({ startDate, endDate, onApply }: {
  startDate: string;
  endDate: string;
  onApply: (start: string, end: string) => void;
}) {
  const { t } = useI18n();
  const [start, setStart] = useState(startDate);
  const [end, setEnd] = useState(endDate);
  const reversed = !!start && !!end && new Date(start) > new Date(end);

  return <form className="panel vehicle-history-filter" aria-labelledby="vehicle-date-filter" onSubmit={(event) => {
    event.preventDefault();
    if (!reversed) onApply(start, end);
  }}>
    <h3 id="vehicle-date-filter">{t("vehicleHistory.dateRange")}</h3>
    <div className="vehicle-history-filter-controls">
      <label>{t("vehicleHistory.startDate")}<input type="date" value={start} onChange={(event) => setStart(event.target.value)} /></label>
      <label>{t("vehicleHistory.endDate")}<input type="date" value={end} onChange={(event) => setEnd(event.target.value)} /></label>
      <div className="vehicle-history-filter-actions">
        <button type="submit" className="secondary-button" disabled={reversed}>{t("vehicleHistory.applyDates")}</button>
        <button type="button" className="ghost-button" disabled={!start && !end && !startDate && !endDate} onClick={() => {
          setStart("");
          setEnd("");
          onApply("", "");
        }}>{t("vehicleHistory.clearDates")}</button>
      </div>
    </div>
    {reversed && <p className="inline-warning" role="alert">{t("vehicleHistory.reversedDates")}</p>}
  </form>;
}

export function VehicleHistoryPage() {
  const { vehicleId = "" } = useParams();
  const [search, setSearch] = useSearchParams();
  const { t, language } = useI18n();
  const [result, setResult] = useState<{
    key: string;
    history?: VehicleHistory;
    error?: "notFound" | "loadError" | "invalidDates";
  } | null>(null);
  const [vehicle, setVehicle] = useState<VehicleHistory["vehicle"] | null>(null);
  const [attempt, setAttempt] = useState(0);
  const startDate = search.get("start_date") ?? "";
  const endDate = search.get("end_date") ?? "";
  const filterKey = JSON.stringify([startDate, endDate]);
  const requestKey = JSON.stringify([filterKey, attempt]);
  const hasFilter = !!(startDate || endDate);
  const history = result?.key === requestKey ? result.history : undefined;
  const error = result?.key === requestKey ? result.error : undefined;
  const backTo = vehicle?.archived_at || search.get("from") === "archive" ? "/vehicles?view=archive" : "/vehicles";

  function applyDates(start: string, end: string) {
    if (start === startDate && end === endDate) return;
    const next = new URLSearchParams(search);
    if (start) next.set("start_date", start);
    else next.delete("start_date");
    if (end) next.set("end_date", end);
    else next.delete("end_date");
    setSearch(next);
  }

  useEffect(() => {
    const controller = new AbortController();
    void api.vehicleHistory(vehicleId, startDate, endDate, controller.signal)
      .then((data) => {
        if (controller.signal.aborted) return;
        setVehicle(data.vehicle);
        setResult({ key: requestKey, history: data });
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        const status = err instanceof ApiError ? err.status : undefined;
        setResult({ key: requestKey, error: status === 404 ? "notFound" : status === 422 ? "invalidDates" : "loadError" });
      });
    return () => controller.abort();
  }, [vehicleId, startDate, endDate, requestKey]);

  return <div className="page-stack vehicle-history">
    <nav aria-label={t("vehicleHistory.title")}>
      <Link className="ghost-button vehicle-history-back" to={backTo}><ArrowLeft size={16} /> {t("vehicleHistory.back")}</Link>
    </nav>
    {vehicle && <header className="panel vehicle-history-heading">
        <span className="vehicle-icon"><CarFront size={25} /></span>
        <div>
          <span className="code-chip">{vehicle.anonymous_code}</span>
          <h2>{vehicle.brand} {vehicle.model}</h2>
          <p>{[
            vehicle.model_year, vehicle.engine, vehicle.fuel_type && formatVehicleFuel(vehicle.fuel_type, t),
            vehicle.mileage != null && `${formatNumber(vehicle.mileage, language)} km`,
          ].filter(Boolean).join(" · ")}</p>
        </div>
        {vehicle.archived_at && <span className="status-badge status-draft">{t("vehicles.archivedList")}</span>}
        <PdfDownloadButton key={filterKey} disabled={!history}
          loadPdf={(locale) => api.vehicleHistoryPdf(vehicle.id, locale, startDate, endDate)} />
      </header>}
    {(vehicle || error === "invalidDates") && error !== "notFound" &&
      <DateFilter key={filterKey} startDate={startDate} endDate={endDate} onApply={applyDates} />}

    {error ? <section className="panel empty-state" role="alert">
      <p>{t(`vehicleHistory.${error}`)}</p>
      {error === "loadError" && <button type="button" className="ghost-button" onClick={() => setAttempt((current) => current + 1)}>{t("common.refresh")}</button>}
    </section> : !history ? <section className="loading-card" role="status">{t("common.loading")}</section> : <>
      <section className="panel" aria-labelledby="vehicle-timeline">
        <div className="vehicle-history-section-title"><CalendarDays size={18} /><h3 id="vehicle-timeline">{t("vehicleHistory.timeline")}</h3></div>
        {history.events.length ? <ul className="vehicle-timeline">
          {history.events.map((event) => {
            const status = event.status && eventStatuses[event.kind]
              ? t(event.kind === "reminder" && event.status === "pending" ? "vehicleHistory.reminderPending" : `${eventStatuses[event.kind]}.${event.status}`)
              : null;
            const label = t(`vehicleHistory.event.${event.kind}`);
            return <li key={`${event.kind}:${event.id}`}>
              <div><strong>{label}</strong>{event.title && <p>{event.title}</p>}</div>
              <div className="vehicle-timeline-meta">
                {status && <span>{status}</span>}
                <time dateTime={event.occurred_at}>{formatDate(event.occurred_at, language, workshopTimeZone)}</time>
                {event.mileage != null && <span>{formatNumber(event.mileage, language)} km</span>}
                {event.work_order_id && <Link className="vehicle-history-link" to={event.kind === "inspection"
                  ? `/inspections?workOrder=${event.work_order_id}` : `/work-orders?order=${event.work_order_id}`}>
                  {event.kind === "inspection" ? t("orders.openInspection") : orderCode(event.work_order_id)} <ArrowUpRight size={14} />
                </Link>}
              </div>
            </li>;
          })}
        </ul> : <p className="vehicle-history-empty">{t(hasFilter ? "vehicleHistory.emptyRange" : "vehicleHistory.emptyTimeline")}</p>}
      </section>

      <section className="panel" aria-labelledby="vehicle-orders">
        <div className="vehicle-history-section-title"><ClipboardList size={18} /><h3 id="vehicle-orders">{t("nav.orders")}</h3></div>
        {history.work_orders.length ? <ul className="vehicle-history-list">
          {history.work_orders.map((order) => <li key={order.id}>
            <div className="vehicle-history-row">
              <div>
                <Link className="vehicle-history-link" to={`/work-orders?order=${order.id}`}>{orderCode(order.id)} <ArrowUpRight size={14} /></Link>
                <div className="vehicle-history-muted"><time dateTime={order.created_at}>{formatDate(order.created_at, language, workshopTimeZone)}</time>
                  {order.mileage != null && <span> · {formatNumber(order.mileage, language)} km</span>}</div>
              </div>
              <StatusBadge status={order.status} />
            </div>
            <p>{order.customer_complaint}</p>
            {order.dtc_codes.length > 0 && <div className="vehicle-history-codes">
              {order.dtc_codes.map((item) => <span className="dtc-chip" key={item.id ?? item.code}>{item.code}</span>)}
            </div>}
            {(order.diagnosis || order.actions || order.result) && <details className="vehicle-history-notes">
              <summary>{t("vehicleHistory.technicalNotes")}</summary>
              <dl>
                {order.diagnosis && <><dt>{t("orders.diagnosis")}</dt><dd>{order.diagnosis}</dd></>}
                {order.actions && <><dt>{t("orders.actions")}</dt><dd>{order.actions}</dd></>}
                {order.result && <><dt>{t("orders.resultShort")}</dt><dd>{order.result}</dd></>}
              </dl>
            </details>}
          </li>)}
        </ul> : <p className="vehicle-history-empty">{t(hasFilter ? "vehicleHistory.emptyRange" : "vehicleHistory.emptyOrders")}</p>}
      </section>

      {history.invoices !== null && <section className="panel" aria-labelledby="vehicle-invoices">
        <div className="vehicle-history-section-title"><ReceiptText size={18} /><h3 id="vehicle-invoices">{t("vehicleHistory.invoices")}</h3></div>
        {history.invoices.length ? <ul className="vehicle-history-list">
          {history.invoices.map((invoice) => <li key={invoice.id}>
            <div className="vehicle-history-row">
              <div>
                <Link className="vehicle-history-link" to={`/finance?invoice=${invoice.id}`}>{invoice.invoice_number} <ArrowUpRight size={14} /></Link>
                <div className="vehicle-history-muted"><time dateTime={invoice.issued_at}>{formatDate(invoice.issued_at, language, workshopTimeZone)}</time> · {orderCode(invoice.work_order_id)}</div>
              </div>
              <span className={`invoice-status status-${invoice.status}`}>{t(`finance.status.${invoice.status}`)}</span>
            </div>
            <dl className="vehicle-history-amounts">
              <div><dt>{t("finance.total")}</dt><dd>{formatCurrency(invoice.total_amount, language, invoice.currency)}</dd></div>
              <div><dt>{t("finance.paid")}</dt><dd>{formatCurrency(invoice.paid_amount, language, invoice.currency)}</dd></div>
              <div><dt>{t("finance.balance")}</dt><dd>{formatCurrency(invoice.balance_due, language, invoice.currency)}</dd></div>
            </dl>
          </li>)}
        </ul> : <p className="vehicle-history-empty">{t(hasFilter ? "vehicleHistory.emptyRange" : "vehicleHistory.emptyInvoices")}</p>}
      </section>}
    </>}
  </div>;
}
