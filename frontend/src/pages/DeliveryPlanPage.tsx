import { ArrowLeft } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";

import { api } from "../api";
import { CustomerProgressEditor } from "../components/CustomerProgress";
import { useI18n } from "../i18n";
import type { WorkOrder } from "../types";
import { orderCode } from "../utils";

export default function DeliveryPlanPage({ onChanged, notify }: { onChanged: () => Promise<void>; notify: (message: string) => void }) {
  const { workOrderId = "" } = useParams();
  const { t } = useI18n();
  const navigate = useNavigate();
  const [order, setOrder] = useState<WorkOrder>();
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);
  const load = useCallback(async (signal?: AbortSignal) => {
    setLoading(true);
    setFailed(false);
    try {
      const result = await api.getWorkOrder(workOrderId, signal);
      if (!signal?.aborted) setOrder(result);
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

  return <div className="page-stack">
    <section className="page-title-row">
      <div><h2>{t("delay.title")}</h2><p>{orderCode(workOrderId)}</p></div>
      <Link className="ghost-button" to="/workshop-queue"><ArrowLeft size={17} /> {t("queue.title")}</Link>
    </section>
    {failed && <section className="panel">
      <p className="inline-warning" role="alert">{t("delay.loadError")}</p>
      <button type="button" className="ghost-button" onClick={() => void load()}>{t("common.refresh")}</button>
    </section>}
    {!order && loading && <p className="loading-card" role="status">{t("common.loading")}</p>}
    {order && <div className="panel" aria-busy={loading}>
      <CustomerProgressEditor order={order} delay onReload={() => load()} onSaved={async (saved) => {
        setOrder(saved);
        void onChanged();
        notify(t("delay.saved"));
        void navigate("/workshop-queue", { state: { updatedDeliveryOrderId: saved.id } });
      }} />
    </div>}
  </div>;
}
