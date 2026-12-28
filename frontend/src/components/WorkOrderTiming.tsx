import { type FormEvent, useState } from "react";

import { api } from "../api";
import { useI18n } from "../i18n";
import type { Notify, WorkshopQueueItem } from "../types";
import { formatDate, formatDateOnly, formatNumber, formatRepairDuration } from "../utils";

function PlannedTime({ date, time, label }: { date: string | null; time: string | null; label: string }) {
  const { language, t } = useI18n();
  return <div>
    <dt>{label}</dt>
    <dd>{date ? <>
      <time dateTime={time ? `${date}T${time}` : date}>{formatDateOnly(date, language)}{time && ` · ${time.slice(0, 5)}`}</time>
      {!time && <small>{t("queue.noDeliveryTime")}</small>}
    </> : "—"}</dd>
  </div>;
}

function Variance({ label, seconds }: { label: string; seconds: number }) {
  const { language, t } = useI18n();
  const magnitude = Math.abs(seconds);
  const duration = magnitude >= 60
    ? t("queue.timing.minutes", { count: formatNumber(Math.floor(magnitude / 60), language) })
    : t("queue.timing.seconds", { count: formatNumber(magnitude, language) });
  return <div>
    <dt>{label}</dt>
    <dd className={seconds > 0 ? "queue-overdue" : "queue-timing-on-time"}>
      {seconds === 0 ? t("queue.timing.onTime") : t(seconds > 0 ? "queue.timing.late" : "queue.timing.early", { duration })}
    </dd>
  </div>;
}

export function WorkOrderTiming({ order, onChanged, notify }: {
  order: WorkshopQueueItem;
  onChanged: () => Promise<void>;
  notify: Notify;
}) {
  const { language, t } = useI18n();
  const [draft, setDraft] = useState<{ reason: string; previousReason: string | null; completedAt: string } | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const completedAt = order.completed_at;
  const initialDifference = order.repair_vs_initial_seconds;
  const currentDifference = order.repair_vs_current_seconds;
  const timer = order.repair_timer;
  const showReason = (initialDifference ?? 0) > 0 || (currentDifference ?? 0) > 0 || Boolean(order.repair_delay_reason);

  async function saveReason(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!draft || saving) return;
    setSaving(true);
    setError("");
    try {
      await api.updateRepairDelay(order.work_order_id, {
        reason: draft.reason.trim() || null,
        previous_reason: draft.previousReason,
        completed_at: draft.completedAt,
      });
      setDraft(null);
      notify(t("queue.timing.reasonSaved"));
      await onChanged();
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : t("queue.timing.reasonSaveError"));
    } finally {
      setSaving(false);
    }
  }

  return <section className="queue-timing" aria-label={t("queue.timing.title")}>
    <h4>{t("queue.timing.title")}</h4>
    {timer && <dl className="queue-timing-grid" aria-label={t("repairTimer.title")}>
      <div>
        <dt>{t("repairTimer.active")}</dt>
        <dd>{formatRepairDuration(timer.active_seconds, language)}</dd>
      </div>
      <div>
        <dt>{t("repairTimer.waiting")}</dt>
        <dd>{formatRepairDuration(timer.waiting_seconds, language)}</dd>
      </div>
      {timer.state !== "idle" && <div>
        <dt>{t(`repairTimer.state.${timer.state}`)}</dt>
        {timer.wait_reason && <dd>{t(`repairTimer.reason.${timer.wait_reason}`)}</dd>}
      </div>}
    </dl>}
    <dl className="queue-timing-grid">
      <PlannedTime date={order.initial_delivery_on} time={order.initial_delivery_time} label={t("queue.timing.initialPlan")} />
      <PlannedTime date={order.expected_delivery_on} time={order.expected_delivery_time} label={t("queue.timing.currentPlan")} />
      <div>
        <dt>{t("queue.timing.repairFinished")}</dt>
        <dd>{completedAt ? <time dateTime={completedAt}>{formatDate(completedAt, language, "Europe/Istanbul")}</time> : "—"}</dd>
      </div>
      <div>
        <dt>{t("queue.timing.handedOver")}</dt>
        <dd>{order.delivered_at ? <time dateTime={order.delivered_at}>{formatDate(order.delivered_at, language, "Europe/Istanbul")}</time> : "—"}</dd>
      </div>
      {initialDifference != null && <Variance label={t("queue.timing.vsInitial")} seconds={initialDifference} />}
      {currentDifference != null && <Variance label={t("queue.timing.vsCurrent")} seconds={currentDifference} />}
      {order.handover_vs_current_seconds != null &&
        <Variance label={t("queue.timing.handoverVsCurrent")} seconds={order.handover_vs_current_seconds} />}
    </dl>
    {completedAt && initialDifference == null && currentDifference == null &&
      <small>{t("queue.timing.exactPlanNeeded")}</small>}
    {showReason && <div className="queue-timing-reason">
      {draft ? <form onSubmit={saveReason}>
        <label>{t("queue.timing.repairReason")}
          <textarea rows={2} maxLength={600} disabled={saving} value={draft.reason}
            onChange={(event) => setDraft({ ...draft, reason: event.target.value })} />
        </label>
        <div className="queue-timing-actions">
          <button type="submit" className="secondary-button" disabled={saving || (draft.reason.trim() || null) === draft.previousReason}>
            {t(saving ? "common.saving" : "queue.timing.saveReason")}
          </button>
          <button type="button" className="ghost-button" disabled={saving} onClick={() => {
            setDraft(null);
            setError("");
          }}>{t("common.cancel")}</button>
        </div>
        {error && <p className="inline-warning" role="alert">{error}</p>}
      </form> : <>
        <div><small>{t("queue.timing.repairReason")}</small>
          <p>{order.repair_delay_reason ?? t("queue.timing.noReason")}</p>
        </div>
        {completedAt && <button type="button" className="ghost-button" disabled={saving} onClick={() => {
          setDraft({ reason: order.repair_delay_reason ?? "", previousReason: order.repair_delay_reason, completedAt });
        }}>{t(order.repair_delay_reason ? "queue.timing.editReason" : "queue.timing.addReason")}</button>}
      </>}
    </div>}
  </section>;
}
