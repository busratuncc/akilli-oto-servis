import { ArrowLeft } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";

import { api } from "../api";
import { AffectedPartOrders } from "../components/AffectedPartOrders";
import { CustomerProgressEditor } from "../components/CustomerProgress";
import { useI18n } from "../i18n";
import type { PartDeliveryImpact, WorkOrder } from "../types";
import { formatDateOnly, orderCode } from "../utils";

export default function DeliveryPlanPage({ onChanged, notify }: { onChanged: () => Promise<void>; notify: (message: string) => void }) {
  const { workOrderId = "" } = useParams();
  const { language, t } = useI18n();
  const navigate = useNavigate();
  const [order, setOrder] = useState<WorkOrder>();
  const [impact, setImpact] = useState<PartDeliveryImpact>();
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);
  const load = useCallback(async (signal?: AbortSignal) => {
    setLoading(true);
    setFailed(false);
    try {
      const [result, parts] = await Promise.all([
        api.getWorkOrder(workOrderId, signal),
        api.partDeliveryImpact(workOrderId, signal),
      ]);
      if (!signal?.aborted) {
        setOrder(result);
        setImpact(parts);
      }
    } catch {
      if (!signal?.aborted) setFailed(true);
    } finally {
      if (!signal?.aborted) setLoading(false);
    }
  }, [workOrderId]);

  useEffect(() => {
    const controller = new AbortController();
    void load(controller.signal);
    return () => controller.abort();
  }, [load]);

  const rescheduling = Boolean(order?.expected_delivery_on || order?.initial_delivery_on || impact?.affected_parts.length);
  return <div className="page-stack">
    <section className="page-title-row">
      <div><h2>{t(rescheduling ? "queue.updateDeliveryPlan" : "queue.timing.setPlan")}</h2><p>{orderCode(workOrderId)}</p></div>
      <Link className="ghost-button" to="/workshop-queue"><ArrowLeft size={17} /> {t("queue.title")}</Link>
    </section>
    {failed && <section className="panel">
      <p className="inline-warning" role="alert">{t("delay.loadError")}</p>
      <button type="button" className="ghost-button" onClick={() => void load()}>{t("common.refresh")}</button>
    </section>}
    {!order && loading && <p className="loading-card" role="status">{t("common.loading")}</p>}
    {!!impact?.affected_parts.length && <section className="panel queue-parts-impact delivery-parts-impact">
      <h3>{t("queue.affectedParts")}</h3>
      <AffectedPartOrders parts={impact.affected_parts} />
      {impact.latest_arrival && <p>{t("queue.latestPartArrival")} · {formatDateOnly(impact.latest_arrival, language)}</p>}
    </section>}
    {order && !failed && <div className="panel" aria-busy={loading}>
      <CustomerProgressEditor order={order} delay={rescheduling} earliestDeliveryDate={impact?.latest_arrival ?? undefined}
        suggestedReason={impact?.affected_parts.length ? t("queue.partDelayReason") : undefined}
        onReload={() => load()} onSaved={async (saved) => {
        setOrder(saved);
        void onChanged();
        notify(t("delay.saved"));
        void navigate("/workshop-queue", { state: { updatedDeliveryOrderId: saved.id } });
      }} />
    </div>}
  </div>;
}
