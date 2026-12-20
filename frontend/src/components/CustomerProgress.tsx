import { useId, useState, type FormEvent } from "react";
import { CalendarDays, Check, RefreshCw } from "lucide-react";
import { Link } from "react-router-dom";

import { api, ApiError } from "../api";
import { useI18n } from "../i18n";
import type { CustomerProgress, WorkOrder } from "../types";
import { formatDate, formatDateOnly } from "../utils";

const actionTargets: Partial<Record<NonNullable<CustomerProgress["next_action"]>, string>> = {
  approve_estimate: "estimate-decision",
  pay_deposit: "estimate-payment",
  pay_balance: "estimate-payment",
  review_extra: "estimate-extras",
};

export function PublicServiceProgress({ progress, busy, refreshing, onRefresh }: {
  progress: CustomerProgress;
  busy: boolean;
  refreshing: boolean;
  onRefresh: () => void;
}) {
  const { language, t } = useI18n();
  const titleId = useId();
  const action = progress.next_action;
  const target = action && actionTargets[action];

  return <section className="service-progress" aria-labelledby={titleId} aria-busy={refreshing}>
    <div className="service-progress-header">
      <div>
        <h2 id={titleId}>{t("tracking.title")}</h2>
        <strong className="service-progress-status">{t(`tracking.status.${progress.status}`)}</strong>
      </div>
      <button type="button" className="service-progress-refresh" disabled={busy} onClick={onRefresh}>
        <RefreshCw size={15} className={refreshing ? "spin" : undefined} />
        {t(refreshing ? "tracking.refreshing" : "tracking.refresh")}
      </button>
    </div>
    {action && <div className="service-progress-next">
      <span>{t("tracking.next")}</span>
      {target ? <button type="button" className="service-progress-action" disabled={busy} onClick={() => {
        const section = document.getElementById(target);
        section?.focus({ preventScroll: true });
        section?.scrollIntoView({ block: "start" });
      }}>{t(`tracking.action.${action}`)}</button> : <strong>{t(`tracking.action.${action}`)}</strong>}
    </div>}
    {(progress.expected_delivery_on || progress.note) && <div className="service-progress-update">
      {progress.expected_delivery_on && <strong className="service-progress-date">
        <CalendarDays size={16} /> {t("tracking.expected")} · {formatDateOnly(progress.expected_delivery_on, language)}
      </strong>}
      {progress.note && <p>{progress.note}</p>}
      {progress.updated_at && <small>{t("tracking.updated", { date: formatDate(progress.updated_at, language) })}</small>}
    </div>}
    <h3>{t("tracking.history")}</h3>
    <ol className="service-progress-timeline">
      {progress.milestones.map(({ event, at }) => <li key={event}>
        <span className="service-progress-marker" aria-hidden="true"><Check size={13} /></span>
        <span><strong>{t(`tracking.event.${event}`)}</strong><time dateTime={at}>{formatDate(at, language)}</time></span>
      </li>)}
    </ol>
  </section>;
}

export function CustomerProgressEditor({ order, onSaved, onReload }: {
  order: WorkOrder;
  onSaved: () => Promise<void>;
  onReload: () => Promise<void>;
}) {
  const { t } = useI18n();
  const [date, setDate] = useState(order.expected_delivery_on ?? "");
  const [time, setTime] = useState(order.expected_delivery_time?.slice(0, 5) ?? "");
  const [note, setNote] = useState(order.customer_update_note ?? "");
  const [version, setVersion] = useState(order.customer_updated_at);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const closed = Boolean(order.delivered_at) || order.status === "cancelled";
  const stale = version !== order.customer_updated_at;
  const changed = (date || null) !== order.expected_delivery_on || time !== (order.expected_delivery_time?.slice(0, 5) ?? "")
    || (note.trim() || null) !== order.customer_update_note;

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setSaving(true);
    try {
      const saved = await api.updateCustomerProgress(order.id, {
        expected_delivery_on: date || null,
        expected_delivery_time: time || null,
        customer_update_note: note.trim() || null,
        version,
      });
      setVersion(saved.customer_updated_at);
      await onSaved();
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : t("tracking.saveError"));
      if (requestError instanceof ApiError && requestError.status === 409) await onReload();
    } finally {
      setSaving(false);
    }
  }

  return <section className="order-review-panel customer-progress-editor">
    <h4>{t("tracking.editorTitle")}</h4>
    {closed ? <p className="muted-text">{t("tracking.closed")}</p> : <>
      <p className="muted-text">{t("tracking.editorHelp")}</p>
      <form onSubmit={save} className="settings-form">
        <label>{t("tracking.expected")}<input type="date" value={date} disabled={saving} onChange={(event) => {
          setDate(event.target.value);
          if (!event.target.value) setTime("");
        }} /></label>
        <label>{t("queue.deliveryTime")}
          <input type="time" value={time} disabled={saving || !date} onChange={(event) => setTime(event.target.value)} />
        </label>
        <label>{t("tracking.note")}<textarea rows={3} maxLength={600} value={note} disabled={saving} onChange={(event) => setNote(event.target.value)} /></label>
        {error && <p className="inline-warning" role="alert">{error}</p>}
        {stale ? <button type="button" className="secondary-button" disabled={saving} onClick={() => {
          setDate(order.expected_delivery_on ?? "");
          setTime(order.expected_delivery_time?.slice(0, 5) ?? "");
          setNote(order.customer_update_note ?? "");
          setVersion(order.customer_updated_at);
          setError("");
        }}>{t("tracking.reloadUpdate")}</button> : (
          <button type="submit" className="secondary-button" disabled={!changed || saving}>{t(saving ? "common.saving" : "tracking.save")}</button>
        )}
      </form>
    </>}
    <Link className="ghost-button full-button" to={`/estimates?workOrder=${order.id}`}>{t("tracking.openLink")}</Link>
  </section>;
}
