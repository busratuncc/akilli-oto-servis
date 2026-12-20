import { ArrowLeft, CheckCircle2, ClipboardList, Wallet } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";

import { api } from "../api";
import { WorkOrderPhotoGallery } from "../components/WorkOrderPhotos";
import { useI18n } from "../i18n";
import type { WorkOrderHandover } from "../types";
import { formatCurrency, formatDate, orderCode } from "../utils";

export default function WorkOrderHandoverPage({ onDelivered }: { onDelivered: () => Promise<void> }) {
  const { workOrderId = "" } = useParams();
  const { language, t } = useI18n();
  const [handover, setHandover] = useState<WorkOrderHandover>();
  const [error, setError] = useState(false);
  const [saveError, setSaveError] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [confirmed, setConfirmed] = useState(false);
  const saving = useRef(false);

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
    if (saving.current || !confirmed || handover?.state !== "ready_for_pickup") return;
    saving.current = true;
    setBusy(true);
    setSaveError("");
    try {
      const order = await api.deliverWorkOrder(workOrderId);
      setHandover({ ...handover, state: "delivered", delivered_at: order.delivered_at, delivered_by_name: order.delivered_by_name });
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
        {handover.state === "ready_for_pickup" && <div className="handover-confirm">
          <label><input type="checkbox" checked={confirmed} disabled={busy || loading || error}
            onChange={(event) => setConfirmed(event.target.checked)} /> {t("handover.confirm")}</label>
          <button type="button" className="primary-button" disabled={!confirmed || busy || loading || error} onClick={() => void deliver()}>
            <CheckCircle2 size={17} /> {t("orders.deliver")}
          </button>
        </div>}
        {saveError && <p className="inline-warning" role="alert">{saveError}</p>}
        {handover.actions && <div className="handover-actions"><h4>{t("orders.actions")}</h4><p>{handover.actions}</p></div>}
      </section>
      <section className="panel handover-section">
        <h3>{t("photos.title")}</h3>
        <WorkOrderPhotoGallery photos={handover.photos} url={(id) => api.workOrderPhotoUrl(workOrderId, id)} />
      </section>
    </div>}
  </div>;
}
