import { useCallback, useEffect, useMemo, useState } from "react";
import { ArrowUpRight, ListTodo, RefreshCw } from "lucide-react";
import { Link } from "react-router-dom";

import { api } from "../api";
import { StatusBadge } from "../components/StatusBadge";
import { useI18n } from "../i18n";
import type { WorkshopAction, WorkshopQueue, WorkshopQueueItem } from "../types";
import { formatCurrency, formatDateOnly, orderCode } from "../utils";

const groups = ["all", "estimate", "parts", "payment", "pickup", "workshop"] as const;
type Group = typeof groups[number];

const actionGroup: Record<WorkshopAction, Exclude<Group, "all">> = {
  send_estimate: "estimate",
  renew_estimate: "estimate",
  await_approval: "estimate",
  await_extra_approval: "estimate",
  waiting_parts: "parts",
  parts_received: "parts",
  await_deposit: "payment",
  renew_deposit: "payment",
  create_invoice: "payment",
  await_balance: "payment",
  ready_for_pickup: "pickup",
  in_workshop: "workshop",
};

function nextLink(order: WorkshopQueueItem) {
  const group = actionGroup[order.action];
  if (group === "estimate" || order.action === "await_deposit" || order.action === "renew_deposit"
    || (order.action === "create_invoice" && order.has_estimate)) {
    return { url: `/estimates?workOrder=${order.work_order_id}`, label: "queue.openEstimate" };
  }
  if (order.action === "create_invoice") {
    return { url: `/finance?newInvoiceFor=${order.work_order_id}`, label: "finance.newInvoice" };
  }
  if (order.action === "await_balance" && order.invoice_id) {
    return { url: `/finance?invoice=${order.invoice_id}`, label: "queue.openInvoice" };
  }
  return { url: `/work-orders?order=${order.work_order_id}`, label: "queue.openOrder" };
}

export function WorkshopQueuePage() {
  const { language, t } = useI18n();
  const [queue, setQueue] = useState<WorkshopQueue | null>(null);
  const [group, setGroup] = useState<Group>("all");
  const [query, setQuery] = useState("");
  const [overdueOnly, setOverdueOnly] = useState(false);
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);

  const load = useCallback(async (signal?: AbortSignal) => {
    setLoading(true);
    setFailed(false);
    try {
      const result = await api.workshopQueue(signal);
      if (!signal?.aborted) setQueue(result);
    } catch {
      if (!signal?.aborted) setFailed(true);
    } finally {
      if (!signal?.aborted) setLoading(false);
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void load(controller.signal);
    return () => controller.abort();
  }, [load]);

  const view = useMemo(() => {
    const counts: Record<Group, number> = { all: 0, estimate: 0, parts: 0, payment: 0, pickup: 0, workshop: 0 };
    const rows = [];
    let overdueCount = 0;
    const locale = language === "tr" ? "tr-TR" : "en-GB";
    const normalized = query.trim().toLocaleLowerCase(locale);
    for (const order of queue?.orders ?? []) {
      const category = actionGroup[order.action];
      const overdue = Boolean(order.expected_delivery_on && queue && order.expected_delivery_on < queue.workshop_date);
      counts.all++;
      counts[category]++;
      if (overdue) overdueCount++;
      if ((group !== "all" && category !== group) || (overdueOnly && !overdue)) continue;
      const matches = [orderCode(order.work_order_id), order.vehicle_code, order.vehicle_description, order.technician_name]
        .some((value) => value?.toLocaleLowerCase(locale).includes(normalized));
      if (matches) rows.push({ order, overdue, next: nextLink(order) });
    }
    return { counts, rows, overdueCount };
  }, [queue, query, group, overdueOnly, language]);

  return <div className="page-stack">
    <section className="page-title-row">
      <div><h2>{t("queue.title")}</h2><p>{t("queue.help")}</p></div>
      <button type="button" className="ghost-button" onClick={() => void load()} disabled={loading}>
        <RefreshCw size={17} className={loading ? "spin" : undefined} /> {t("common.refresh")}
      </button>
    </section>
    {failed && <p className="inline-warning" role="alert">{t(queue ? "queue.stale" : "queue.loadError")}</p>}
    {!queue && loading && <p className="loading-card" role="status">{t("common.loading")}</p>}
    {queue && <section className="panel workshop-queue" aria-busy={loading}>
      <div className="queue-filters" role="group" aria-label={t("queue.groups")}>
        {groups.map((item) => <button key={item} type="button" className="ghost-button" aria-pressed={group === item} onClick={() => setGroup(item)}>
          {t(`queue.group.${item}`)} <span>{view.counts[item]}</span>
        </button>)}
      </div>
      <div className="queue-search">
        <label>{t("queue.search")}<input type="search" value={query} onChange={(event) => setQuery(event.target.value)} /></label>
        <label className="queue-overdue-filter">
          <input type="checkbox" checked={overdueOnly} onChange={(event) => setOverdueOnly(event.target.checked)} />
          {t("queue.overdueOnly", { count: view.overdueCount })}
        </label>
      </div>
      {view.rows.length > 0 ? <ul className="queue-list">
        {view.rows.map(({ order, overdue, next }) => <li className="queue-row" key={order.work_order_id}>
          <div>
            <Link className="queue-order-link" to={`/work-orders?order=${order.work_order_id}`}>
              {order.vehicle_description}
            </Link>
            <small>{orderCode(order.work_order_id)} · {order.vehicle_code}</small>
            <small>{order.technician_name ?? t("orders.noTechnician")}</small>
          </div>
          <div><StatusBadge status={order.status} /><strong>{t(`queue.action.${order.action}`)}</strong></div>
          <div>
            {order.parts_expected_on && <span>
              <small>{t("queue.partsExpected", { count: order.ordered_parts_count })}</small>
              <time dateTime={order.parts_expected_on}>{formatDateOnly(order.parts_expected_on, language)}</time>
            </span>}
            {order.expected_delivery_on && <span>
              <small>{t("tracking.expected")}</small>
              <time dateTime={order.expected_delivery_on}>{formatDateOnly(order.expected_delivery_on, language)}</time>
              {overdue && <small className="queue-overdue">{t("queue.overdue")}</small>}
            </span>}
            {order.action === "await_balance" && order.balance_due != null && <span>
              <small>{t("finance.balance")}</small>
              <strong>{formatCurrency(order.balance_due, language)}</strong>
            </span>}
          </div>
          <Link className="ghost-button" to={next.url}>{t(next.label)} <ArrowUpRight size={15} /></Link>
        </li>)}
      </ul> : <div className="empty-state"><ListTodo size={26} /><p>{t(view.counts.all ? "queue.noMatch" : "queue.empty")}</p></div>}
    </section>}
  </div>;
}
