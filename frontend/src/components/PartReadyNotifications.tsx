import { useEffect, useRef, useState } from "react";
import { Bell, CheckCircle2, XCircle } from "lucide-react";
import { useNavigate } from "react-router-dom";

import { api, ApiError } from "../api";
import { useI18n } from "../i18n";
import type { EstimateDecisionNotification, PartReadyNotification, WorkshopRole } from "../types";
import { formatDate, orderCode } from "../utils";

type Notice =
  | { kind: "part"; id: string; timestamp: string; item: PartReadyNotification }
  | { kind: "estimate"; id: string; timestamp: string; item: EstimateDecisionNotification };

export function WorkshopNotifications({ role, onOpenOrder }: { role: WorkshopRole; onOpenOrder: () => Promise<void> }) {
  const { language, t } = useI18n();
  const navigate = useNavigate();
  const details = useRef<HTMLDetailsElement>(null);
  const revision = useRef(0);
  const canReceiveParts = role !== "advisor";
  const canReceiveEstimates = role !== "mechanic";
  const label = t(canReceiveEstimates ? "workshopNotifications.title" : "partsReady.notifications");
  const [parts, setParts] = useState<PartReadyNotification[]>([]);
  const [estimates, setEstimates] = useState<EstimateDecisionNotification[]>([]);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    async function load() {
      if (document.hidden) return;
      const requested = ++revision.current;
      const [partResult, estimateResult] = await Promise.allSettled([
        canReceiveParts ? api.partReadyNotifications(controller.signal) : Promise.resolve([]),
        canReceiveEstimates ? api.estimateDecisionNotifications(controller.signal) : Promise.resolve([]),
      ]);
      if (controller.signal.aborted || revision.current !== requested) return;
      if (partResult.status === "fulfilled") setParts(partResult.value);
      if (estimateResult.status === "fulfilled") setEstimates(estimateResult.value);
    }
    void load();
    const interval = window.setInterval(() => void load(), 30_000);
    document.addEventListener("visibilitychange", load);
    window.addEventListener("focus", load);
    return () => {
      controller.abort();
      window.clearInterval(interval);
      document.removeEventListener("visibilitychange", load);
      window.removeEventListener("focus", load);
    };
  }, [canReceiveParts, canReceiveEstimates]);

  const items: Notice[] = [
    ...parts.map((item) => ({ kind: "part" as const, id: item.receipt_id, timestamp: item.reminded_at ?? item.created_at, item })),
    ...estimates.map((item) => ({ kind: "estimate" as const, id: item.id, timestamp: item.created_at, item })),
  ];
  items.sort((first, second) => Date.parse(second.timestamp) - Date.parse(first.timestamp));

  async function open(notice: Notice) {
    setBusy(true);
    setFailed(false);
    try {
      if (notice.kind === "part") {
        await api.readPartReadyNotification(notice.id);
        await onOpenOrder();
      } else {
        await api.readEstimateDecisionNotification(notice.id);
      }
      if (details.current) details.current.open = false;
      const destination = notice.kind === "part" ? `/work-orders?order=${notice.item.work_order_id}#part-orders`
        : `/estimates?estimate=${notice.item.estimate_id}`;
      navigate(destination);
      remove(notice);
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) remove(notice);
      else setFailed(true);
    } finally {
      setBusy(false);
    }
  }

  function remove(notice: Notice) {
    revision.current += 1;
    if (notice.kind === "part") setParts((current) => current.filter((item) => item.receipt_id !== notice.id));
    else setEstimates((current) => current.filter((item) => item.id !== notice.id));
  }

  return <details ref={details} className="part-ready-notifications">
    <summary className="icon-button" title={label} aria-label={label}>
      <Bell size={18} aria-hidden="true" />
      {items.length > 0 && <span className="part-ready-count" aria-live="polite">{items.length}</span>}
    </summary>
    <section className="panel part-ready-menu" aria-label={label}>
      <h3>{label}</h3>
      {items.length === 0 ? <p>{t(canReceiveEstimates ? "workshopNotifications.empty" : "partsReady.empty")}</p> : <ul>{items.map((notice) => {
        const time = <time dateTime={notice.timestamp}>{formatDate(notice.timestamp, language, "Europe/Istanbul")}</time>;
        if (notice.kind === "part") {
          const { item } = notice;
          return <li key={`part:${notice.id}`}>
            <strong>{t(item.reminded_at ? "partsReady.reminder" : "partsReady.message")}</strong>
            <span>{item.vehicle_description} · {item.vehicle_code}</span>
            <small>{orderCode(item.work_order_id)} · {time}</small>
            <button type="button" className="ghost-button" disabled={busy} onClick={() => void open(notice)}>{t("queue.openOrder")}</button>
          </li>;
        }
        const { item } = notice;
        const approved = item.decision === "approved";
        const Icon = approved ? CheckCircle2 : XCircle;
        return <li key={`estimate:${notice.id}`}>
          <button type="button" className="workshop-notice-button" disabled={busy} onClick={() => void open(notice)}>
            <span className={`estimate-status estimate-status-${item.decision}`}>
              <Icon size={14} aria-hidden="true" /> {t(`workshopNotifications.estimate.${item.decision}`)}
            </span>
            <strong>{item.estimate_number}</strong>
            <small>{time}</small>
          </button>
        </li>;
      })}</ul>}
      {failed && <p className="inline-warning" role="alert">{t("common.connectionError")}</p>}
    </section>
  </details>;
}
