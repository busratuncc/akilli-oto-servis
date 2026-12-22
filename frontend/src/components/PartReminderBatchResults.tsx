import { Link } from "react-router-dom";

import { useI18n } from "../i18n";
import { orderCode } from "../utils";

export type ReminderBatchTarget = {
  orderId: string;
  receiptId: string;
  vehicleCode: string;
  vehicleDescription: string;
};

export type ReminderBatchResult = ReminderBatchTarget & (
  { status: "sent" }
  | { status: "skipped"; reason: string }
  | { status: "failed"; reason: string }
);

export function PartReminderBatchResults({ results, busy, retry }: {
  results: ReminderBatchResult[];
  busy: boolean;
  retry: (targets: ReminderBatchTarget[]) => void;
}) {
  const { t } = useI18n();
  const counts = { sent: 0, skipped: 0, failed: 0 };
  for (const result of results) counts[result.status]++;
  const failed = results.filter((result) => result.status === "failed");

  return <section className="queue-reminder-results" aria-label={t("queue.reminderResults")} aria-busy={busy}>
    <div className="queue-reminder-result-heading">
      <h3>{t("queue.reminderResults")}</h3>
      {failed.length > 0 && <button type="button" className="secondary-button" disabled={busy}
        onClick={() => retry(failed)}>{t("queue.retryFailedReminders", { count: failed.length })}</button>}
    </div>
    <p className="queue-reminder-result" role="status">
      {t("queue.remindersSentCount", { count: counts.sent })}
      {counts.skipped > 0 && ` · ${t("queue.remindersSkippedCount", { count: counts.skipped })}`}
      {counts.failed > 0 && ` · ${t("queue.remindersFailedCount", { count: counts.failed })}`}
    </p>
    <ul className="customer-notification-history">
      {results.map((result) => <li key={result.receiptId}>
        <div className="queue-reminder-result-heading">
          <Link to={`/work-orders?order=${result.orderId}#part-orders`} className="queue-order-link">
            {orderCode(result.orderId)} · {result.vehicleCode} · {result.vehicleDescription}
          </Link>
          <strong>{t(`queue.reminderResult.${result.status}`)}</strong>
        </div>
        {result.status !== "sent" && <small>{t(`queue.reminderReason.${result.reason}`)}</small>}
      </li>)}
    </ul>
  </section>;
}
