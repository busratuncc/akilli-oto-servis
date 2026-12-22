import { useEffect, useRef, useState } from "react";
import { Bell } from "lucide-react";
import { useNavigate } from "react-router-dom";

import { api, ApiError } from "../api";
import { useI18n } from "../i18n";
import type { PartReadyNotification } from "../types";
import { formatDate, orderCode } from "../utils";

export function PartReadyNotifications({ onOpenOrder }: { onOpenOrder: () => Promise<void> }) {
  const { language, t } = useI18n();
  const navigate = useNavigate();
  const details = useRef<HTMLDetailsElement>(null);
  const revision = useRef(0);
  const [items, setItems] = useState<PartReadyNotification[]>([]);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    async function load() {
      if (document.hidden) return;
      const requested = ++revision.current;
      try {
        const rows = await api.partReadyNotifications(controller.signal);
        if (!controller.signal.aborted && revision.current === requested) setItems(rows);
      } catch {
        // The next refresh retries without clearing already loaded notices.
      }
    }
    void load();
    const interval = window.setInterval(() => void load(), 30_000);
    document.addEventListener("visibilitychange", load);
    return () => {
      controller.abort();
      window.clearInterval(interval);
      document.removeEventListener("visibilitychange", load);
    };
  }, []);

  async function open(item: PartReadyNotification) {
    setBusy(true);
    setFailed(false);
    try {
      await api.readPartReadyNotification(item.receipt_id);
      await onOpenOrder();
      if (details.current) details.current.open = false;
      navigate(`/work-orders?order=${item.work_order_id}#part-orders`);
      remove(item);
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) remove(item);
      else setFailed(true);
    } finally {
      setBusy(false);
    }
  }

  function remove(item: PartReadyNotification) {
    revision.current += 1;
    setItems((current) => current.filter((notice) => notice.receipt_id !== item.receipt_id));
  }

  return <details ref={details} className="part-ready-notifications">
    <summary className="icon-button" title={t("partsReady.notifications")} aria-label={t("partsReady.notifications")}>
      <Bell size={18} aria-hidden="true" />
      {items.length > 0 && <span className="part-ready-count" aria-live="polite">{items.length}</span>}
    </summary>
    <section className="panel part-ready-menu" aria-label={t("partsReady.notifications")}>
      <h3>{t("partsReady.notifications")}</h3>
      {items.length === 0 ? <p>{t("partsReady.empty")}</p> : <ul>{items.map((item) => <li key={item.receipt_id}>
        <strong>{t(item.reminded_at ? "partsReady.reminder" : "partsReady.message")}</strong>
        <span>{item.vehicle_description} · {item.vehicle_code}</span>
        <small>{orderCode(item.work_order_id)} · {formatDate(item.reminded_at ?? item.created_at, language, "Europe/Istanbul")}</small>
        <button type="button" className="ghost-button" disabled={busy} onClick={() => void open(item)}>{t("queue.openOrder")}</button>
      </li>)}</ul>}
      {failed && <p className="inline-warning" role="alert">{t("common.connectionError")}</p>}
    </section>
  </details>;
}
