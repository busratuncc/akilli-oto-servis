import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";

import { api } from "../api";
import { useI18n } from "../i18n";
import type { PartReminderBatch } from "../types";
import { formatDate, orderCode } from "../utils";

function ReminderBatch({ batch, open, busy, retry }: {
  batch: PartReminderBatch;
  open: boolean;
  busy: boolean;
  retry: (id: string) => void;
}) {
  const { language, t } = useI18n();
  const counts = { sent: 0, skipped: 0, failed: 0 };
  for (const result of batch.results) counts[result.status]++;

  return <details className="queue-reminder-results" open={open}>
    <summary className="queue-reminder-result-heading">
      <span><strong>{batch.actor_name}</strong> · <time dateTime={batch.created_at}>{formatDate(batch.created_at, language, "Europe/Istanbul")}</time>
        {batch.retry_of && ` · ${t("queue.reminderRetry")}`}</span>
      <span className="queue-reminder-result">
        {t("queue.remindersSentCount", { count: counts.sent })}
        {` · ${t("queue.remindersSkippedCount", { count: counts.skipped })}`}
        {counts.failed > 0 && ` · ${t("queue.remindersFailedCount", { count: counts.failed })}`}
      </span>
    </summary>
    <div className="queue-reminder-result-content">
      <ul className="customer-notification-history">
        {batch.results.map((result) => <li key={result.work_order_id}>
          <div className="queue-reminder-result-heading">
            {result.vehicle_code ? <Link to={`/work-orders?order=${result.work_order_id}#part-orders`} className="queue-order-link">
              {orderCode(result.work_order_id)} · {result.vehicle_code} · {result.vehicle_description}
            </Link> : <span>{orderCode(result.work_order_id)}</span>}
            <strong>{t(`queue.reminderResult.${result.status}`)}</strong>
          </div>
          {result.reason && <small>{t(`queue.reminderReason.${result.reason}`)}</small>}
        </li>)}
      </ul>
      {batch.can_retry && <button type="button" className="secondary-button" disabled={busy}
        onClick={() => retry(batch.id)}>{t("queue.retryFailedReminders", { count: counts.failed })}</button>}
    </div>
  </details>;
}

export function PartReminderBatchResults({ initialBatch, busy, retry }: {
  initialBatch: PartReminderBatch | null;
  busy: boolean;
  retry: (id: string) => void;
}) {
  const { t } = useI18n();
  const [batches, setBatches] = useState<PartReminderBatch[]>(() => initialBatch ? [initialBatch] : []);
  const [nextBefore, setNextBefore] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);

  const load = useCallback(async (before?: string, signal?: AbortSignal) => {
    setLoading(true);
    setFailed(false);
    try {
      const page = await api.partReminderBatches(before, signal);
      if (signal?.aborted) return;
      setBatches((current) => before ? [...current, ...page.batches] : page.batches);
      setNextBefore(page.next_before);
    } catch {
      if (!signal?.aborted) setFailed(true);
    } finally {
      if (!signal?.aborted) setLoading(false);
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void load(undefined, controller.signal);
    return () => controller.abort();
  }, [load]);

  return <section className="panel queue-reminder-history" aria-label={t("queue.reminderHistory")} aria-busy={busy || loading}>
    <h3>{t("queue.reminderHistory")}</h3>
    {batches.map((batch, index) => <ReminderBatch key={batch.id} batch={batch} open={index === 0} busy={busy || loading} retry={retry} />)}
    {loading && <p role="status">{t("common.loading")}</p>}
    {failed && <p role="alert" className="inline-warning">{t("queue.reminderHistoryError")}</p>}
    {!loading && !failed && batches.length === 0 && <p>{t("queue.reminderHistoryEmpty")}</p>}
    {(nextBefore || failed) && <button type="button" className="secondary-button" disabled={busy || loading}
      onClick={() => void load(nextBefore ?? undefined)}>{t(failed ? "common.refresh" : "queue.olderReminderBatches")}</button>}
  </section>;
}
