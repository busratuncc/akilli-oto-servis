import { useEffect, useState } from "react";

import { api } from "../api";
import { useI18n } from "../i18n";
import type { PartNotificationStatus } from "../types";
import { formatDate } from "../utils";

export function WorkOrderPartNotificationHistory({ orderId }: { orderId: string }) {
  const { language, t } = useI18n();
  const [rows, setRows] = useState<PartNotificationStatus[]>([]);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    function load() {
      void api.workOrderPartNotifications(orderId, controller.signal).then((items) => {
        if (controller.signal.aborted) return;
        setRows(items);
        setFailed(false);
      }).catch(() => {
        if (!controller.signal.aborted) setFailed(true);
      });
    }
    load();
    const timer = window.setInterval(() => { if (!document.hidden) load(); }, 30_000);
    return () => { controller.abort(); window.clearInterval(timer); };
  }, [orderId]);

  if (!rows.length && !failed) return null;
  return <section className="order-review-panel" aria-label={t("partsReady.readHistory")}>
    <h4>{t("partsReady.readHistory")}</h4>
    {failed && <p className="inline-warning" role="alert">{t("partsReady.historyError")}</p>}
    <ul className="customer-notification-history">
      {rows.map((item) => <li key={item.receipt_id}>
        <strong>{t(`partsReady.readStatus.${item.state}`)}</strong>
        <span>{t("partsReady.createdAt")} · <time dateTime={item.created_at}>{formatDate(item.created_at, language, "Europe/Istanbul")}</time></span>
        {item.read_at && <span>
          {item.read_by_name ?? t("partsReady.unknownReader")} · {t("partsReady.readAt")} ·{" "}
          <time dateTime={item.read_at}>{formatDate(item.read_at, language, "Europe/Istanbul")}</time>
        </span>}
        {item.reminders?.map((reminder) => <span key={reminder.id}>
          {t("partsReady.reminder")} · {reminder.actor_name ?? t("partsReady.unknownSender")} ·{" "}
          <time dateTime={reminder.reminded_at}>{formatDate(reminder.reminded_at, language, "Europe/Istanbul")}</time>
        </span>)}
      </li>)}
    </ul>
  </section>;
}
