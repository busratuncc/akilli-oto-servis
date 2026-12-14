import { useEffect, useState } from "react";
import { AlertTriangle } from "lucide-react";
import { Link } from "react-router-dom";

import { api, ApiError } from "../api";
import { useI18n } from "../i18n";
import type { RepeatFault, RepeatFaultCandidate, RepeatFaultReview, WorkOrder } from "../types";
import { formatDate, formatNumber, orderCode } from "../utils";
import { parseDtcInput } from "./WorkOrderComparison";

function CandidateList({ candidates, mileage, renderActions }: {
  candidates: RepeatFaultCandidate[];
  mileage: number | null;
  renderActions?: (id: string) => React.ReactNode;
}) {
  const { language, t } = useI18n();
  return <ul className="repeat-fault-candidates">
    {candidates.map((item) => {
      const difference = mileage != null && item.mileage != null && mileage >= item.mileage ? mileage - item.mileage : null;
      return <li key={item.id}>
        <div className="repeat-fault-meta">
          <Link className="vehicle-history-link" to={`/work-orders?order=${item.id}`}>{orderCode(item.id)}</Link>
          <small>{formatDate(item.completed_at, language, "Europe/Istanbul")}</small>
          {item.matched_codes.map((code) => <span key={code} className="dtc-chip">{code}</span>)}
          {difference !== null && <small>{t("repeatFault.mileageDifference", { km: formatNumber(difference, language) })}</small>}
        </div>
        <p>{item.customer_complaint}</p>
        {item.diagnosis && <p><strong>{t("orders.diagnosis")}</strong> · {item.diagnosis}</p>}
        {item.actions && <p><strong>{t("orders.actions")}</strong> · {item.actions}</p>}
        {item.result && <p><strong>{t("orders.resultShort")}</strong> · {item.result}</p>}
        {renderActions?.(item.id)}
      </li>;
    })}
  </ul>;
}

export function RepeatFaultPreview({ vehicleId, dtcInput, mileage }: {
  vehicleId: string;
  dtcInput: string;
  mileage: number | null;
}) {
  const { t } = useI18n();
  const codes = parseDtcInput(dtcInput).filter((code) => /^[PBCU][0-3][0-9A-F]{3}$/.test(code)).join(",");
  const key = `${vehicleId}:${codes}`;
  const [result, setResult] = useState<{ key: string; candidates: RepeatFaultCandidate[] | null }>();

  useEffect(() => {
    if (!vehicleId || !codes) return;
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      void api.previewRepeatFaults(vehicleId, codes.split(",").slice(0, 50), controller.signal)
        .then((candidates) => { if (!controller.signal.aborted) setResult({ key, candidates }); })
        .catch(() => { if (!controller.signal.aborted) setResult({ key, candidates: null }); });
    }, 250);
    return () => { window.clearTimeout(timer); controller.abort(); };
  }, [vehicleId, codes, key]);

  if (!codes || !vehicleId || result?.key !== key || result.candidates?.length === 0) return null;
  if (!result.candidates) return <p className="inline-warning span-2" role="alert">{t("repeatFault.loadError")}</p>;
  return <section className="repeat-fault-panel span-2" aria-label={t("repeatFault.possible")}>
    <h4><AlertTriangle size={17} /> {t("repeatFault.possible")}</h4>
    <p>{t("repeatFault.previewHelp")}</p>
    <CandidateList candidates={result.candidates} mileage={mileage} />
  </section>;
}

export function RepeatFaultPanel({ order, readOnly }: { order: WorkOrder; readOnly: boolean }) {
  const { t, language } = useI18n();
  const [result, setResult] = useState<RepeatFault>();
  const [error, setError] = useState<"loadError" | "saveError" | "stale" | null>(null);
  const [saving, setSaving] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const orderId = order.id;

  useEffect(() => {
    const controller = new AbortController();
    void api.getRepeatFault(orderId, controller.signal)
      .then((data) => { if (!controller.signal.aborted) setResult(data); })
      .catch(() => { if (!controller.signal.aborted) setError("loadError"); });
    return () => controller.abort();
  }, [orderId, attempt]);

  async function save(id: string, decision: RepeatFaultReview["decision"]) {
    if (!result) return;
    setSaving(true);
    setError(null);
    try {
      const review = await api.saveRepeatFaultReview(orderId, {
        decision, previous_order_id: id, version: result.review?.reviewed_at ?? null,
      });
      setResult({ ...result, review });
    } catch (err) {
      setError(err instanceof ApiError && [409, 422].includes(err.status) ? "stale" : "saveError");
    } finally {
      setSaving(false);
    }
  }

  if (!error && !result?.review && !result?.candidates.length) return null;
  const review = result?.review;
  const canReview = !readOnly && order.status !== "cancelled";
  return <section className="repeat-fault-panel" aria-label={t("repeatFault.title")}>
    <h4><AlertTriangle size={17} /> {t(review ? "repeatFault.title" : "repeatFault.possible")}</h4>
    {review && <div className="repeat-fault-decision" role="status">
      <strong>{t(`repeatFault.decision.${review.decision}`)}</strong>
      <Link className="vehicle-history-link" to={`/work-orders?order=${review.previous_order_id}`}>{orderCode(review.previous_order_id)}</Link>
      <small>{review.matched_codes.join(", ")} · {formatDate(review.reviewed_at, language, "Europe/Istanbul")}</small>
    </div>}
    {!!result?.candidates.length && <>
      <p>{t("repeatFault.rule")}</p>
      <CandidateList candidates={result.candidates} mileage={order.mileage} renderActions={canReview ? (id) => {
        const selected = review?.previous_order_id === id;
        return <div className="repeat-fault-actions">
          <button type="button" className="secondary-button" disabled={saving || error === "stale" || (selected && review?.decision === "confirmed")}
            onClick={() => void save(id, "confirmed")}>{t("repeatFault.confirm")}</button>
          <button type="button" className="ghost-button" disabled={saving || error === "stale" || (selected && review?.decision === "separate")}
            onClick={() => void save(id, "separate")}>{t("repeatFault.separate")}</button>
        </div>;
      } : undefined} />
    </>}
    {error && <div className="inline-warning" role="alert"><p>{t(`repeatFault.${error}`)}</p>
      {error !== "saveError" && <button type="button" className="ghost-button" onClick={() => {
        setResult(undefined);
        setError(null);
        setAttempt((current) => current + 1);
      }}>{t("common.refresh")}</button>}
    </div>}
  </section>;
}
