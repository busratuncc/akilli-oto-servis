import { useId, useRef, useState, type FormEvent } from "react";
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

export function ServiceProgressUpdate({ expected_delivery_on: date, expected_delivery_time: time, note, updated_at: updatedAt }: Pick<
  CustomerProgress, "expected_delivery_on" | "expected_delivery_time" | "note" | "updated_at"
>) {
  const { language, t } = useI18n();
  if (!date && !note) return null;
  return <div className="service-progress-update">
    {date && <strong className="service-progress-date">
      <CalendarDays size={16} aria-hidden="true" /> {t(time ? "tracking.expectedWithTime" : "tracking.expected")} ·
      <time dateTime={time ? `${date}T${time}` : date}>
        {formatDateOnly(date, language)}{time && ` · ${time.slice(0, 5)}`}
      </time>
    </strong>}
    {note && <p>{note}</p>}
    {updatedAt && <small>{t("tracking.updated", { date: formatDate(updatedAt, language) })}</small>}
  </div>;
}

export function PublicServiceProgress({ progress, showUpdate = true, busy, refreshing, onRefresh }: {
  progress: CustomerProgress;
  showUpdate?: boolean;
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
    {showUpdate && <ServiceProgressUpdate {...progress} />}
    <h3>{t("tracking.history")}</h3>
    <ol className="service-progress-timeline">
      {progress.milestones.map(({ event, at }) => <li key={event}>
        <span className="service-progress-marker" aria-hidden="true"><Check size={13} /></span>
        <span><strong>{t(`tracking.event.${event}`)}</strong><time dateTime={at}>{formatDate(at, language)}</time></span>
      </li>)}
    </ol>
  </section>;
}

function progressForm(order: WorkOrder) {
  return {
    date: order.expected_delivery_on ?? "",
    time: order.expected_delivery_time?.slice(0, 5) ?? "",
    reason: order.delivery_delay_reason ?? "",
    note: order.customer_update_note ?? "",
    showDate: order.customer_show_delivery_date ?? true,
    showTime: order.customer_show_delivery_time ?? false,
    showNote: order.customer_show_note ?? true,
    version: order.customer_updated_at,
  };
}

export function CustomerProgressEditor({ order, onSaved, onReload, delay = false, earliestDeliveryDate, suggestedReason }: {
  order: WorkOrder;
  onSaved: (saved: WorkOrder) => Promise<void>;
  onReload: () => Promise<void>;
  delay?: boolean;
  earliestDeliveryDate?: string;
  suggestedReason?: string;
}) {
  const { t } = useI18n();
  function initialForm() {
    const current = progressForm(order);
    return { ...current, reason: current.reason || suggestedReason || "" };
  }
  const [form, setForm] = useState(initialForm);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const inFlight = useRef(false);
  const previewId = useId();
  const { date, time, reason, note, showDate, showTime, showNote, version } = form;
  const closed = Boolean(order.delivered_at) || order.status === "cancelled";
  const stale = version !== order.customer_updated_at;
  const original = progressForm(order);
  const changed = date !== original.date || time !== original.time || note.trim() !== original.note
    || showDate !== original.showDate || showTime !== original.showTime || showNote !== original.showNote
    || (delay && reason.trim() !== original.reason);
  const tooEarly = Boolean(earliestDeliveryDate && date && date < earliestDeliveryDate);
  const valid = changed && !saving && !stale && !closed && !tooEarly && (!delay || Boolean(date && time && reason.trim()));
  const edit = (values: Partial<typeof form>) => setForm((current) => ({ ...current, ...values }));

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!valid || inFlight.current) return;
    inFlight.current = true;
    setError("");
    setSaving(true);
    try {
      const saved = await api.updateCustomerProgress(order.id, {
        expected_delivery_on: date || null,
        expected_delivery_time: time || null,
        customer_update_note: note.trim() || null,
        customer_show_delivery_date: showDate,
        customer_show_delivery_time: showDate && showTime,
        customer_show_note: showNote,
        ...(delay && { delivery_delay_reason: reason.trim() }),
        version,
      });
      setForm(progressForm(saved));
      await onSaved(saved);
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : t("tracking.saveError"));
      if (requestError instanceof ApiError && requestError.status === 409) await onReload();
    } finally {
      inFlight.current = false;
      setSaving(false);
    }
  }

  return <section className="order-review-panel customer-progress-editor">
    <h4>{t(delay ? "delay.plan" : "tracking.editorTitle")}</h4>
    {closed ? <p className="muted-text">{t("tracking.closed")}</p> : <>
      <p className="muted-text">{t("tracking.editorHelp")}</p>
      <form onSubmit={save} className="delivery-plan-form">
        <div className="delivery-plan-datetime">
          <label>{t(delay ? "delay.date" : "tracking.expected")}
            <input type="date" value={date} min={earliestDeliveryDate} required={delay} disabled={saving} onChange={(event) => {
              const value = event.target.value;
              edit(value ? { date: value } : { date: "", time: "" });
            }} />
          </label>
          <label>{t(delay ? "delay.time" : "queue.deliveryTime")}
            <input type="time" value={time} required={delay} disabled={saving || !date} onChange={(event) => edit({ time: event.target.value })} />
          </label>
        </div>
        {tooEarly && <p className="inline-warning">{t("queue.deliveryBeforeParts")}</p>}
        {delay && <label>{t("delay.internalReason")}
          <textarea rows={3} maxLength={600} required value={reason} disabled={saving} onChange={(event) => edit({ reason: event.target.value })} />
          <small className="muted-text">{t("delay.reasonHelp")}</small>
        </label>}
        <label>{t("tracking.note")}
          <textarea rows={3} maxLength={600} value={note} disabled={saving} onChange={(event) => edit({ note: event.target.value })} />
        </label>
        <fieldset className="delivery-sharing" disabled={saving}>
          <legend>{t("tracking.sharing")}</legend>
          <label><input type="checkbox" checked={showDate} onChange={(event) => {
            const checked = event.target.checked;
            edit(checked ? { showDate: true } : { showDate: false, showTime: false });
          }} /> {t("tracking.shareDate")}</label>
          <label><input type="checkbox" checked={showTime} disabled={!showDate}
            onChange={(event) => edit({ showTime: event.target.checked })} /> {t("tracking.shareTime")}</label>
          <label><input type="checkbox" checked={showNote}
            onChange={(event) => edit({ showNote: event.target.checked })} /> {t("tracking.shareNote")}</label>
        </fieldset>
        <section className="delivery-preview" aria-labelledby={previewId}>
          <h4 id={previewId}>{t("tracking.preview")}</h4>
          {(showDate && date) || (showNote && note.trim()) ? <ServiceProgressUpdate
            expected_delivery_on={showDate && date ? date : null}
            expected_delivery_time={showDate && showTime ? time : null}
            note={showNote ? note.trim() : null}
            updated_at={null}
          /> : <p className="muted-text">{t("tracking.previewEmpty")}</p>}
        </section>
        {error && <p className="inline-warning" role="alert">{error}</p>}
        {stale ? <button type="button" className="secondary-button" disabled={saving} onClick={() => {
          setForm(initialForm());
          setError("");
        }}>{t("tracking.reloadUpdate")}</button> : (
          <button type="submit" className="primary-button" disabled={!valid}>{t(saving ? "common.saving" : delay ? "delay.save" : "tracking.save")}</button>
        )}
      </form>
    </>}
    <Link className="ghost-button full-button" to={`/estimates?workOrder=${order.id}`}>{t("tracking.openLink")}</Link>
  </section>;
}
