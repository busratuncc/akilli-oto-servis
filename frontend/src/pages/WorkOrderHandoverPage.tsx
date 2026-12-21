import { ArrowLeft, CheckCircle2, ClipboardList, Wallet } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";

import { api } from "../api";
import { PdfDownloadButton } from "../components/PdfDownloadButton";
import { WorkOrderPhotoGallery } from "../components/WorkOrderPhotos";
import { emptyMaintenance, handoverDetails } from "../handoverDetails";
import { useI18n } from "../i18n";
import type { WorkOrderHandover } from "../types";
import { formatCurrency, formatDate, formatDateOnly, formatNumber, orderCode } from "../utils";

export default function WorkOrderHandoverPage({ onDelivered }: { onDelivered: () => Promise<void> }) {
  const { workOrderId = "" } = useParams();
  const { language, t } = useI18n();
  const [handover, setHandover] = useState<WorkOrderHandover>();
  const [error, setError] = useState(false);
  const [saveError, setSaveError] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [confirmed, setConfirmed] = useState(false);
  const [summary, setSummary] = useState("");
  const [maintenance, setMaintenance] = useState(emptyMaintenance);
  const [trackingUrl, setTrackingUrl] = useState("");
  const [shareNote, setShareNote] = useState("");
  const [linkCopied, setLinkCopied] = useState(false);
  const [shareBusy, setShareBusy] = useState(false);
  const [photoBusy, setPhotoBusy] = useState(false);
  const [photoError, setPhotoError] = useState("");
  const saving = useRef(false);
  const details = handoverDetails(summary, maintenance);

  const load = useCallback(async (signal?: AbortSignal) => {
    setLoading(true);
    setError(false);
    try {
      const record = await api.workOrderHandover(workOrderId, signal);
      if (!signal?.aborted) setHandover(record);
    } catch {
      if (!signal?.aborted) setError(true);
    } finally {
      if (!signal?.aborted) setLoading(false);
    }
  }, [workOrderId]);

  useEffect(() => {
    const controller = new AbortController();
    void load(controller.signal);
    return () => controller.abort();
  }, [load]);

  async function deliver() {
    if (saving.current || !confirmed || !details || handover?.state !== "ready_for_pickup") return;
    saving.current = true;
    setBusy(true);
    setSaveError("");
    try {
      await api.deliverWorkOrder(workOrderId, details);
      await load();
      await onDelivered();
    } catch (requestError) {
      setSaveError(requestError instanceof Error ? requestError.message : t("orders.deliveryError"));
      await load();
    } finally {
      setConfirmed(false);
      saving.current = false;
      setBusy(false);
    }
  }

  async function shareTrackingLink() {
    setShareBusy(true);
    setShareNote("");
    setLinkCopied(false);
    try {
      const link = await api.handoverTrackingLink(workOrderId);
      setTrackingUrl(link.tracking_url);
      try {
        await navigator.clipboard.writeText(link.tracking_url);
        setLinkCopied(true);
      } catch {
        setShareNote(t("handover.linkHelp"));
      }
    } catch {
      setShareNote(t("handover.linkError"));
    } finally {
      setShareBusy(false);
    }
  }

  async function sharePhoto(id: string, shared: boolean) {
    setPhotoBusy(true);
    setPhotoError("");
    try {
      await api.setPhotoVisibility(workOrderId, id, shared);
      const photos = await api.workOrderPhotos(workOrderId);
      setHandover((record) => record && ({ ...record, photos }));
    } catch {
      setPhotoError(t("photos.error"));
    } finally {
      setPhotoBusy(false);
    }
  }

  return <div className="page-stack">
    <section className="page-title-row">
      <div>
        <h2>{t("handover.title")}</h2>
        {handover && <p>{handover.vehicle_description} · {handover.vehicle_code} · {orderCode(workOrderId)}</p>}
      </div>
      <div className="handover-links">
        <Link className="ghost-button" to="/workshop-queue"><ArrowLeft size={16} /> {t("queue.title")}</Link>
        <Link className="ghost-button" to={`/work-orders?order=${workOrderId}`}><ClipboardList size={16} /> {t("queue.openOrder")}</Link>
      </div>
    </section>
    {loading && <p className="loading-card" role="status">{t("common.loading")}</p>}
    {error && <section className="panel handover-section">
      <p className="inline-warning" role="alert">{t("handover.loadError")}</p>
      <button type="button" className="ghost-button" onClick={() => void load()}>{t("common.refresh")}</button>
    </section>}
    {handover && <div className="handover-layout">
      <section className="panel handover-section">
        <p className={`queue-handover-state ${handover.state}`} role="status">
          {t(`handover.state.${handover.state}`)}
        </p>
        <dl className="handover-details">
          <div><dt>{t("finance.balance")}</dt><dd>{handover.balance_due === null ? t("handover.noInvoice")
            : formatCurrency(handover.balance_due, language, handover.currency ?? "TRY")}</dd></div>
          {handover.delivered_at && <>
            <div><dt>{t("handover.timestamp")}</dt>
              <dd><time dateTime={handover.delivered_at}>{formatDate(handover.delivered_at, language, "Europe/Istanbul")}</time></dd></div>
            <div><dt>{t("handover.actor")}</dt><dd>{handover.delivered_by_name ?? t("handover.unknownActor")}</dd></div>
          </>}
        </dl>
        {handover.invoice_id ? <Link className="ghost-button" to={`/finance?invoice=${handover.invoice_id}`}>
          <Wallet size={16} /> {t("queue.openInvoice")}</Link> : handover.state === "await_invoice" &&
          <Link className="ghost-button" to={handover.has_estimate ? `/estimates?workOrder=${workOrderId}` : `/finance?newInvoiceFor=${workOrderId}`}>
            <Wallet size={16} /> {t(handover.has_estimate ? "queue.openEstimate" : "finance.newInvoice")}</Link>}
        {handover.state === "ready_for_pickup" && <form className="handover-confirm handover-customer-form"
          onSubmit={(event) => { event.preventDefault(); void deliver(); }}>
          <h3>{t("handover.customerDetails")}</h3>
          <label>{t("handover.customerSummary")}
            <textarea rows={3} maxLength={2000} value={summary} disabled={busy}
              onChange={(event) => setSummary(event.target.value)} />
          </label>
          {handover.actions && <button type="button" className="ghost-button" disabled={busy}
            onClick={() => setSummary(handover.actions?.slice(0, 2000) ?? "")}>{t("handover.useActions")}</button>}
          <label>{t("handover.maintenance")}
            <input maxLength={160} value={maintenance.title} disabled={busy}
              onChange={(event) => setMaintenance({ ...maintenance, title: event.target.value })} />
          </label>
          <div className="handover-maintenance-fields">
            <label>{t("handover.maintenanceDate")}<input type="date" value={maintenance.date} disabled={busy}
              onChange={(event) => setMaintenance({ ...maintenance, date: event.target.value })} /></label>
            <label>{t("handover.maintenanceMileage")}<input type="number" min="0" max="5000000" step="1"
              value={maintenance.mileage} disabled={busy}
              onChange={(event) => setMaintenance({ ...maintenance, mileage: event.target.value })} /></label>
          </div>
          {!details && <p className="inline-warning">{t("handover.invalidMaintenance")}</p>}
          <label className="handover-confirm-check"><input type="checkbox" checked={confirmed} disabled={busy || loading || error}
            onChange={(event) => setConfirmed(event.target.checked)} /> {t("handover.confirm")}</label>
          <button className="primary-button" disabled={!confirmed || !details || busy || loading || error}>
            <CheckCircle2 size={17} /> {t("orders.deliver")}
          </button>
        </form>}
        {handover.state === "delivered" && <>
          {handover.customer_handover?.service_summary && <div className="handover-actions">
            <h4>{t("handover.customerSummary")}</h4><p>{handover.customer_handover.service_summary}</p>
          </div>}
          {handover.customer_handover?.maintenance && <div className="handover-actions">
            <h4>{t("handover.maintenance")}</h4><p>{handover.customer_handover.maintenance.title}</p>
            {handover.customer_handover.maintenance.due_date && <p>{formatDateOnly(handover.customer_handover.maintenance.due_date, language)}</p>}
            {handover.customer_handover.maintenance.due_mileage !== null &&
              <p>{formatNumber(handover.customer_handover.maintenance.due_mileage, language)} km</p>}
          </div>}
          <div className="handover-links">
            <PdfDownloadButton label={t("handover.receiptDownload")}
              pdfPath={(locale) => `/work-orders/${workOrderId}/handover/pdf?language=${locale}`} />
            <button type="button" className="ghost-button" disabled={shareBusy}
              onClick={() => void shareTrackingLink()}>{t("handover.shareLink")}</button>
          </div>
          {trackingUrl && <label>{t("handover.trackingLink")}<input readOnly value={trackingUrl}
            onFocus={(event) => event.target.select()} /></label>}
          {shareNote && <small role="status">{shareNote}</small>}
          {linkCopied && <small role="status">{t("handover.linkCopied")}</small>}
        </>}
        {saveError && <p className="inline-warning" role="alert">{saveError}</p>}
        {handover.actions && <div className="handover-actions"><h4>{t("orders.actions")}</h4><p>{handover.actions}</p></div>}
      </section>
      <section className="panel handover-section">
        <h3>{t("nav.inspections")}</h3>
        {handover.inspection ? <>
          <strong>{t(`inspection.status.${handover.inspection.status}`)}</strong>
          <p>{t("inspection.checked")} · {handover.inspection.checked_count}/{handover.inspection.total_count}</p>
          {handover.inspection.unresolved_critical_count > 0 && <p className="inline-warning">
            {t("handover.openCritical", { count: handover.inspection.unresolved_critical_count })}
          </p>}
          <details className="handover-inspection">
            <summary>{t("handover.checkItems")}</summary>
            <ul>{handover.inspection.items.map((item) => <li key={item.id}>
              <strong>{item.label}</strong>
              <span>{t(`inspection.condition.${item.condition}`)}{item.resolved && ` · ${t("inspection.criticalResolved")}`}</span>
              {item.measurement && <small>{item.measurement}</small>}
            </li>)}</ul>
          </details>
        </> : <p>{t("handover.noInspection")}</p>}
        <Link className="ghost-button" to={`/inspections?workOrder=${workOrderId}`}>{t("handover.openInspection")}</Link>
        <h3>{t("photos.title")}</h3>
        <WorkOrderPhotoGallery photos={handover.photos} url={(id) => api.workOrderPhotoUrl(workOrderId, id)}
          actions={(photo) => <div className="photo-actions">
            <small>{t(photo.shared_with_customer ? "photos.shared" : "photos.private")}</small>
            <button type="button" className="ghost-button" disabled={photoBusy}
              onClick={() => void sharePhoto(photo.id, !photo.shared_with_customer)}>
              {t(photo.shared_with_customer ? "photos.unshare" : "photos.share")}
            </button>
          </div>} />
        {photoError && <p className="inline-warning" role="alert">{photoError}</p>}
      </section>
    </div>}
  </div>;
}
