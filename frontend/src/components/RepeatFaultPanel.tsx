import { useEffect, useId, useState } from "react";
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

function RepairComparison({ previous, current }: { previous: WorkOrder; current: WorkOrder }) {
  const { t } = useI18n();
  const fields = [
    ["orders.complaint", "customer_complaint"],
    ["orders.symptomsShort", "symptoms"],
    ["orders.diagnosis", "diagnosis"],
    ["orders.actions", "actions"],
    ["orders.resultShort", "result"],
  ] as const;

  return <div className="work-order-comparison">
    <table aria-label={t("repeatFault.comparison")}>
      <thead><tr>
        <th scope="col">{t("orders.reviewField")}</th>
        <th scope="col">{t("repeatFault.previousRepair")}</th>
        <th scope="col">{t("repeatFault.currentFinding")}</th>
      </tr></thead>
      <tbody>{fields.map(([label, field]) => <tr key={field}>
        <th scope="row">{t(label)}</th>
        <td>{previous[field] || "—"}</td>
        <td>{current[field] || "—"}</td>
      </tr>)}</tbody>
    </table>
  </div>;
}

export function RepeatFaultPanel({ order, orders, readOnly }: { order: WorkOrder; orders: WorkOrder[]; readOnly: boolean }) {
  const { t, language } = useI18n();
  const reasonLabel = useId();
  const repairLabel = useId();
  const [result, setResult] = useState<RepeatFault>();
  const [error, setError] = useState<"loadError" | "saveError" | "stale" | null>(null);
  const [saving, setSaving] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [draft, setDraft] = useState<{ previousId: string; reason: string }>();
  const orderId = order.id;
  const review = result?.review;
  const canReview = !readOnly && order.status !== "cancelled";
  const confirmedReview = review?.decision === "confirmed" ? review : null;
  const previousId = draft?.previousId ?? confirmedReview?.previous_order_id ?? "";
  const reason = draft?.reason ?? confirmedReview?.repeat_reason ?? "";
  const previous = orders.find((item) => item.id === previousId);
  const openedAt = Date.parse(order.created_at);
  const previousOptions = orders.filter((item) => item.vehicle_id === order.vehicle_id && (
    item.id === confirmedReview?.previous_order_id || (
      item.id !== orderId && item.status === "completed" && Date.parse(item.created_at) <= openedAt
      && (!item.completed_at || Date.parse(item.completed_at) <= openedAt)
    )
  ));

  useEffect(() => {
    const controller = new AbortController();
    void api.getRepeatFault(orderId, controller.signal)
      .then((data) => { if (!controller.signal.aborted) setResult(data); })
      .catch(() => { if (!controller.signal.aborted) setError("loadError"); });
    return () => controller.abort();
  }, [orderId, attempt]);

  function selectPrevious(id: string) {
    setDraft({
      previousId: id,
      reason: confirmedReview?.previous_order_id === id ? confirmedReview.repeat_reason ?? "" : "",
    });
  }

  async function save(id: string, decision: RepeatFaultReview["decision"], repeatReason?: string) {
    if (!result || saving) return;
    setSaving(true);
    setError(null);
    try {
      const review = await api.saveRepeatFaultReview(orderId, {
        decision, previous_order_id: id, version: result.review?.reviewed_at ?? null,
        ...(repeatReason !== undefined && { repeat_reason: repeatReason }),
      });
      setResult({ ...result, review });
      setDraft(undefined);
    } catch (err) {
      setError(err instanceof ApiError && [409, 422].includes(err.status) ? "stale" : "saveError");
    } finally {
      setSaving(false);
    }
  }

  if (!error && !review && !result?.candidates.length && !(result && canReview && previousOptions.length)) return null;
  return <section className="repeat-fault-panel" aria-label={t("repeatFault.title")}>
    <h4><AlertTriangle size={17} /> {t("repeatFault.title")}</h4>
    {review && <div className="repeat-fault-decision" role="status">
      <strong>{t(`repeatFault.decision.${review.decision}`)}</strong>
      <Link className="vehicle-history-link" to={`/work-orders?order=${review.previous_order_id}`}>{orderCode(review.previous_order_id)}</Link>
      <small>{[review.matched_codes.join(", "), formatDate(review.reviewed_at, language, "Europe/Istanbul")].filter(Boolean).join(" · ")}</small>
    </div>}
    {confirmedReview?.repeat_reason && <dl className="repeat-fault-reason">
      <dt>{t("repeatFault.savedReason")}</dt><dd>{confirmedReview.repeat_reason}</dd>
    </dl>}
    {canReview && result && previousOptions.length > 0 && <label>
      <span id={repairLabel}>{t("repeatFault.selectRepair")}</span>
      <select aria-labelledby={repairLabel} value={previousId} disabled={saving || error === "stale"}
        onChange={(event) => selectPrevious(event.target.value)}>
        <option value="">{t("common.select")}</option>
        {previousOptions.map((item) => <option key={item.id} value={item.id}>
          {orderCode(item.id)} · {formatDate(item.completed_at ?? item.created_at, language, "Europe/Istanbul")} · {item.customer_complaint}
        </option>)}
      </select>
    </label>}
    {previous && <>
      <RepairComparison previous={previous} current={order} />
      {canReview && <form className="repeat-fault-form" onSubmit={(event) => {
        event.preventDefault();
        if (reason.trim() && error !== "stale") void save(previous.id, "confirmed", reason.trim());
      }}>
        <label><span id={reasonLabel}>{t("repeatFault.reason")}</span><textarea aria-labelledby={reasonLabel} required maxLength={2000} rows={3}
          value={reason} disabled={saving || error === "stale"}
          onChange={(event) => setDraft({ previousId, reason: event.target.value })} /></label>
        <button type="submit" className="primary-button" disabled={saving || error === "stale" || !reason.trim()
          || (confirmedReview?.previous_order_id === previousId && confirmedReview.repeat_reason === reason.trim())}>
          {t(saving ? "common.saving" : "repeatFault.saveLink")}
        </button>
      </form>}
    </>}
    {!!result?.candidates.length && <>
      <p>{t("repeatFault.rule")}</p>
      <CandidateList candidates={result.candidates} mileage={order.mileage} renderActions={canReview ? (id) => {
        const selected = review?.previous_order_id === id;
        return <div className="repeat-fault-actions">
          <button type="button" className="secondary-button" disabled={saving || error === "stale" || previousId === id}
            onClick={() => selectPrevious(id)}>{t("repeatFault.compareRepair")}</button>
          <button type="button" className="ghost-button" disabled={saving || error === "stale" || (selected && review?.decision === "separate")}
            onClick={() => void save(id, "separate")}>{t("repeatFault.separate")}</button>
        </div>;
      } : undefined} />
    </>}
    {error && <div className="inline-warning" role="alert"><p>{t(`repeatFault.${error}`)}</p>
      {error !== "saveError" && <button type="button" className="ghost-button" onClick={() => {
        setResult(undefined);
        setDraft(undefined);
        setError(null);
        setAttempt((current) => current + 1);
      }}>{t("common.refresh")}</button>}
    </div>}
  </section>;
}
