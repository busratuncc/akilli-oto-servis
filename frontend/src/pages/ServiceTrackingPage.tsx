import { CircleCheck, LoaderCircle, ShieldCheck, Wrench, XCircle } from "lucide-react";
import { useEffect, useState } from "react";
import { useLocation, useParams } from "react-router-dom";

import { api, ApiError } from "../api";
import { CustomerHandover } from "../components/CustomerHandover";
import { PublicServiceProgress, ServiceProgressUpdate } from "../components/CustomerProgress";
import { CustomerWorkOrderPhotos } from "../components/WorkOrderPhotos";
import { useI18n } from "../i18n";
import type { PublicWorkOrderTracking } from "../types";

export default function ServiceTrackingPage() {
  const { orderId = "" } = useParams();
  const { hash, search } = useLocation();
  const token = new URLSearchParams(hash.slice(1)).get("token");
  const focusReceipt = new URLSearchParams(search).get("view") === "handover";
  const { t } = useI18n();
  const [data, setData] = useState<PublicWorkOrderTracking>();
  const [error, setError] = useState<"invalid" | "request">();
  const [busy, setBusy] = useState(Boolean(orderId));
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    if (!orderId) return;
    const controller = new AbortController();
    void api.publicWorkOrderTracking(orderId, token, controller.signal)
      .then(result => { if (!controller.signal.aborted) setData(result); })
      .catch((problem: unknown) => {
        if (controller.signal.aborted) return;
        if (problem instanceof ApiError && [401, 404, 422].includes(problem.status)) {
          setData(undefined);
          setError("invalid");
        } else setError("request");
      })
      .finally(() => { if (!controller.signal.aborted) setBusy(false); });
    return () => controller.abort();
  }, [orderId, token, attempt]);

  function refresh() {
    setBusy(true);
    setError(undefined);
    setAttempt((value) => value + 1);
  }

  return <main className="public-estimate-page">
    {data ? <div className="public-estimate-shell">
      <header className="public-estimate-header">
        <span className="brand-mark"><Wrench size={21} /></span>
        <div><strong>{data.workshop_name}</strong><small>{t("tracking.header")}</small></div>
        <span className="public-security"><ShieldCheck size={16} /> {t("publicEstimate.privateLink")}</span>
      </header>
      <div className="public-estimate-content">
        {data.pickup && <section className="order-review-panel handover-customer-summary" aria-labelledby="pickup-details-title">
          <span className="estimate-status estimate-status-approved"><CircleCheck size={15} aria-hidden="true" />{t("handover.state.ready_for_pickup")}</span>
          <h3 id="pickup-details-title">{t("customer.pickupDetails")}</h3>
          <p>{data.pickup.vehicle_description} · {data.pickup.work_order_code}</p>
          <ServiceProgressUpdate {...data.service_progress} />
        </section>}
        <PublicServiceProgress progress={data.service_progress} showUpdate={!data.pickup} busy={busy} refreshing={busy} onRefresh={refresh} />
        {data.handover && <>
          <CustomerHandover receipt={data.handover} resource="service-tracking" id={orderId} token={token} focusReceipt={focusReceipt} />
          {!!data.photos?.length && <CustomerWorkOrderPhotos key={`${orderId}:${token}:${attempt}`}
            resource="service-tracking" id={orderId} token={token} photos={data.photos} />}
        </>}
        {error && <p className="card-form-error" role="alert">{t("tracking.refreshError")}</p>}
      </div>
    </div> : busy ? <div className="public-estimate-loading" role="status">
      <LoaderCircle className="spin" size={30} /><strong>{t("common.loading")}</strong>
    </div> : <div className="public-estimate-error" role="alert">
      <XCircle size={42} /><h2>{t("tracking.title")}</h2>
      <p>{t(error === "request" ? "tracking.refreshError" : "delay.invalidTrackingLink")}</p>
      {error === "request" && <button type="button" className="service-progress-refresh" onClick={refresh}>{t("common.refresh")}</button>}
    </div>}
  </main>;
}
