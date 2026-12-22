import { useCallback, useEffect, useId, useMemo, useRef, useState } from "react";
import { ArrowUpRight, Bell, CalendarClock, ListTodo, PackageCheck, RefreshCw, TriangleAlert, UserRound } from "lucide-react";
import { Link, useLocation } from "react-router-dom";

import { api, ApiError } from "../api";
import { AffectedPartOrders } from "../components/AffectedPartOrders";
import { DeliveryDelayWhatsApp } from "../components/DeliveryDelayWhatsApp";
import { PartNotificationReminderButton, UNREAD_REMINDER_WARNING_AGE_MS } from "../components/PartNotificationReminderButton";
import { PartReminderBatchResults, type ReminderBatchResult, type ReminderBatchTarget } from "../components/PartReminderBatchResults";
import { StatusBadge } from "../components/StatusBadge";
import { useI18n } from "../i18n";
import { sendToMobilePanel } from "../mobilePanel";
import type { PendingPartOrder, WorkshopAction, WorkshopQueue, WorkshopQueueItem } from "../types";
import { formatCurrency, formatDate, formatDateOnly, formatNumber, orderCode, vehicleSearchKey } from "../utils";
import { newClientRequestId } from "../workOrderDraft";

const groups = ["all", "estimate", "parts", "payment", "pickup", "delivered", "workshop"] as const;
type Group = typeof groups[number];
const waitingNotificationStates = ["pending", "renotify"] as const;
type NotificationFilter = "all" | typeof waitingNotificationStates[number];
const partNotificationFilters = ["all", "read", "unread", "remindedUnread", "overdueReminder"] as const;
type PartNotificationFilter = typeof partNotificationFilters[number];
const reminderSkipReasons = new Set([
  "part_reminder_closed", "part_reminder_changed", "part_reminder_read",
  "part_reminder_no_recipient", "part_reminder_cooldown", "part_reminder_not_overdue",
]);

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
  delivered: "delivered",
  in_workshop: "workshop",
};

function nextLink(order: WorkshopQueueItem) {
  const group = actionGroup[order.action];
  if (group === "pickup" || group === "delivered") {
    return { url: `/work-orders/${order.work_order_id}/handover`, label: "handover.open" };
  }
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

function reasonKey(order: WorkshopQueueItem) {
  if (order.action === "in_workshop" && ["draft", "inspection", "repairing"].includes(order.status)) {
    return `queue.workshop.${order.status}`;
  }
  return `queue.action.${order.action}`;
}

function unreadReminderDeadline(order: WorkshopQueueItem) {
  if (order.part_notification?.state !== "unread" || !order.last_part_reminder) return undefined;
  return Date.parse(order.last_part_reminder.reminded_at) + UNREAD_REMINDER_WARNING_AGE_MS;
}

export function WorkshopQueuePage({ onChanged, notify }: { onChanged: () => Promise<void>; notify: (message: string) => void }) {
  const { language, t } = useI18n();
  const { state } = useLocation();
  const updatedOrderId = typeof state?.updatedDeliveryOrderId === "string" ? state.updatedDeliveryOrderId : "";
  const [queue, setQueue] = useState<WorkshopQueue | null>(null);
  const [now, setNow] = useState(Date.now);
  const [group, setGroup] = useState<Group>("all");
  const [query, setQuery] = useState(() => updatedOrderId ? orderCode(updatedOrderId) : "");
  const [overdueOnly, setOverdueOnly] = useState(false);
  const [affectedOnly, setAffectedOnly] = useState(false);
  const [technician, setTechnician] = useState("");
  const [notificationFilter, setNotificationFilter] = useState<NotificationFilter>("all");
  const [partNotificationFilter, setPartNotificationFilter] = useState<PartNotificationFilter>("all");
  const technicianFilterId = useId();
  const partNotificationFilterId = useId();
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);
  const [confirmation, setConfirmation] = useState<string | null>(null);
  const [receiving, setReceiving] = useState(false);
  const [receiptError, setReceiptError] = useState("");
  const [selectedReminders, setSelectedReminders] = useState(new Set<string>());
  const [sendingReminders, setSendingReminders] = useState(false);
  const [reminderBatchResults, setReminderBatchResults] = useState<ReminderBatchResult[]>([]);
  const reminderRequestIds = useRef(new Map<string, string>());
  const inFlight = useRef(false);
  const requestVersion = useRef(0);

  const load = useCallback(async (signal?: AbortSignal, silent = false) => {
    const version = ++requestVersion.current;
    if (!silent) {
      setLoading(true);
      setFailed(false);
    }
    try {
      const result = await api.workshopQueue(signal);
      if (!signal?.aborted && version === requestVersion.current) {
        setQueue(result);
        setNow(Date.now());
        setFailed(false);
      }
    } catch {
      if (!silent && !signal?.aborted && version === requestVersion.current) setFailed(true);
    } finally {
      if (!signal?.aborted && version === requestVersion.current) setLoading(false);
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void load(controller.signal);
    const refreshInBackground = () => {
      if (!document.hidden && !inFlight.current) void load(controller.signal, true);
    };
    const timer = window.setInterval(refreshInBackground, 30_000);
    document.addEventListener("visibilitychange", refreshInBackground);
    return () => {
      controller.abort();
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", refreshInBackground);
    };
  }, [load]);

  const reminderSummary = useMemo(() => {
    let total = 0;
    let nextDeadline = Infinity;
    for (const order of queue?.orders ?? []) {
      const deadline = unreadReminderDeadline(order);
      if (deadline === undefined) continue;
      if (deadline <= now) total++;
      else if (deadline < nextDeadline) nextDeadline = deadline;
    }
    return { total, nextDeadline };
  }, [queue, now]);

  useEffect(() => {
    if (!Number.isFinite(reminderSummary.nextDeadline)) return;
    const timer = window.setTimeout(() => setNow(Date.now()), Math.max(0, reminderSummary.nextDeadline - Date.now()));
    return () => window.clearTimeout(timer);
  }, [reminderSummary.nextDeadline, now]);

  function showOverdueReminders() {
    setGroup("all");
    setQuery("");
    setTechnician("");
    setOverdueOnly(false);
    setAffectedOnly(false);
    setNotificationFilter("all");
    setSelectedReminders(new Set());
    setPartNotificationFilter("overdueReminder");
  }

  async function receivePart(orderId: string, part: PendingPartOrder) {
    if (inFlight.current) return;
    inFlight.current = true;
    setReceiving(true);
    setReceiptError("");
    try {
      await api.updatePartOrder(orderId, part.id, "received");
      setConfirmation(null);
      notify(t("partsReady.receiptSaved"));
      await Promise.all([load(), onChanged()]);
    } catch (error) {
      setReceiptError(error instanceof Error ? error.message : t("procurement.saveError"));
    } finally {
      inFlight.current = false;
      setReceiving(false);
    }
  }

  const view = useMemo(() => {
    const counts: Record<Group, number> = { all: 0, estimate: 0, parts: 0, payment: 0, pickup: 0, delivered: 0, workshop: 0 };
    const notificationCounts = { pending: 0, renotify: 0 };
    const partNotificationCounts = { read: 0, unread: 0, remindedUnread: 0, overdueReminder: 0 };
    const rows = [];
    let overdueCount = 0;
    let affectedCount = 0;
    const locale = language === "tr" ? "tr-TR" : "en-GB";
    const normalized = vehicleSearchKey(query);
    const technicians = new Map<string, string>();
    const orders = queue?.orders ?? [];
    const delivered = queue?.delivered_orders ?? [];
    counts.delivered = delivered.length;
    for (const order of group === "delivered" ? [...orders, ...delivered] : orders) {
      const category = actionGroup[order.action];
      const overdue = order.delivery_state === "overdue";
      if (category !== "delivered") {
        counts.all++;
        counts[category]++;
      }
      if ((group === "delivered") === (category === "delivered") && order.technician_id && order.technician_name) {
        technicians.set(order.technician_id, order.technician_name);
      }
      if (overdue) overdueCount++;
      if ((group !== "all" && category !== group) || (overdueOnly && !overdue)) continue;
      if (technician && (order.technician_id ?? "unassigned") !== technician) continue;
      const affectedParts = order.affected_parts ?? [];
      const matches = [orderCode(order.work_order_id), order.vehicle_code, order.vehicle_description, order.technician_name,
        order.delivered_by_name, order.delivery_delay_reason, t(reasonKey(order)),
        ...(order.pending_parts ?? affectedParts).flatMap(({ part_name, sku }) => [part_name, sku])]
        .some((value) => value && vehicleSearchKey(value).includes(normalized));
      if (!matches) continue;
      if (affectedParts.length > 0) affectedCount++;
      if (affectedOnly && affectedParts.length === 0) continue;
      const notificationState = order.customer_notification_state;
      const partNotificationState = order.part_notification?.state;
      const reminderDeadline = unreadReminderDeadline(order);
      const remindedUnread = reminderDeadline !== undefined;
      const overdueReminder = remindedUnread && reminderDeadline <= now;
      const matchesCustomerNotification = notificationFilter === "all" || notificationFilter === notificationState;
      const matchesPartNotification = partNotificationFilter === "all" || partNotificationFilter === partNotificationState
        || (partNotificationFilter === "remindedUnread" && remindedUnread)
        || (partNotificationFilter === "overdueReminder" && overdueReminder);
      if (matchesPartNotification && category !== "delivered" && (notificationState === "pending" || notificationState === "renotify")) {
        notificationCounts[notificationState]++;
      }
      if (matchesCustomerNotification && (partNotificationState === "read" || partNotificationState === "unread")) {
        partNotificationCounts[partNotificationState]++;
        if (remindedUnread) partNotificationCounts.remindedUnread++;
        if (overdueReminder) partNotificationCounts.overdueReminder++;
      }
      if (matchesCustomerNotification && matchesPartNotification) {
        rows.push({ order, next: nextLink(order), receiptId: order.part_notification?.receipt_id });
      }
    }
    if (partNotificationFilter === "remindedUnread" || partNotificationFilter === "overdueReminder") {
      rows.sort((a, b) => {
        const first = a.order.last_part_reminder;
        const second = b.order.last_part_reminder;
        return first && second ? Date.parse(first.reminded_at) - Date.parse(second.reminded_at) : 0;
      });
    }
    return {
      counts, rows, overdueCount, affectedCount, notificationCounts, partNotificationCounts,
      technicians: [...technicians].sort(([, a], [, b]) => a.localeCompare(b, locale)),
    };
  }, [queue, query, group, overdueOnly, affectedOnly, language, technician, notificationFilter, partNotificationFilter, now, t]);

  const overdueRemindersSelected = partNotificationFilter === "overdueReminder"
    ? view.rows.flatMap(({ order, receiptId }) => {
      return receiptId && selectedReminders.has(receiptId) ? [{
        orderId: order.work_order_id, receiptId, vehicleCode: order.vehicle_code, vehicleDescription: order.vehicle_description,
      }] : [];
    })
    : [];

  function toggleReminder(receiptId: string, checked: boolean) {
    setSelectedReminders((current) => {
      const next = new Set(current);
      if (checked) next.add(receiptId);
      else next.delete(receiptId);
      return next;
    });
  }

  async function sendSelectedReminders(targets: ReminderBatchTarget[], retry = false) {
    if (inFlight.current || loading || !targets.length) return;
    inFlight.current = true;
    setSendingReminders(true);
    if (!retry) setReminderBatchResults([]);
    const results: ReminderBatchResult[] = [];
    try {
      for (let offset = 0; offset < targets.length; offset += 4) {
        const batch = await Promise.all(targets.slice(offset, offset + 4).map(async (target): Promise<ReminderBatchResult> => {
          const { orderId, receiptId } = target;
          try {
            const requestId = reminderRequestIds.current.get(receiptId) ?? newClientRequestId();
            reminderRequestIds.current.set(receiptId, requestId);
            await api.remindPartNotification(orderId, receiptId, requestId, true);
            reminderRequestIds.current.delete(receiptId);
            return { ...target, status: "sent" };
          } catch (error) {
            if (error instanceof ApiError && [401, 403, 404, 409, 429].includes(error.status)) {
              reminderRequestIds.current.delete(receiptId);
              const detail = error.detail;
              if (detail && typeof detail === "object" && "code" in detail && typeof detail.code === "string"
                && reminderSkipReasons.has(detail.code)) {
                return { ...target, status: "skipped", reason: detail.code };
              }
              const reason = error.status === 404 ? "notFound" : [401, 403].includes(error.status) ? "access" : "changed";
              return { ...target, status: "skipped", reason };
            }
            return { ...target, status: "failed", reason: "unconfirmed" };
          }
        }));
        results.push(...batch);
      }
      setSelectedReminders(new Set());
      const byReceipt = new Map(results.map((result) => [result.receiptId, result]));
      setReminderBatchResults((previous) => retry ? previous.map((result) => byReceipt.get(result.receiptId) ?? result) : results);
      await load();
    } finally {
      inFlight.current = false;
      setSendingReminders(false);
    }
  }

  return <div className="page-stack">
    <section className="page-title-row">
      <div><h2>{t("queue.title")}</h2><p>{t("queue.help")}</p></div>
      <div className="queue-filters">
        {queue && <button type="button" className={reminderSummary.total ? "secondary-button queue-reminder-summary" : "ghost-button"}
          onClick={showOverdueReminders} disabled={sendingReminders}>
          <TriangleAlert size={17} aria-hidden="true" /> {t("queue.overdueReminderSummary")}
          <span aria-live="polite">{formatNumber(reminderSummary.total, language)}</span>
        </button>}
        <button type="button" className="ghost-button" onClick={() => void load()} disabled={loading || receiving || sendingReminders}>
          <RefreshCw size={17} className={loading ? "spin" : undefined} /> {t("common.refresh")}
        </button>
      </div>
    </section>
    {failed && <p className="inline-warning" role="alert">{t(queue ? "queue.stale" : "queue.loadError")}</p>}
    {receiptError && <p className="inline-warning" role="alert">{receiptError}</p>}
    {!queue && loading && <p className="loading-card" role="status">{t("common.loading")}</p>}
    {queue && <section className="panel workshop-queue" aria-busy={loading}>
      <div className="queue-filters" role="group" aria-label={t("queue.groups")}>
        {groups.map((item) => <button key={item} type="button" className="ghost-button" aria-pressed={group === item} onClick={() => {
          setGroup(item);
          if (item === "delivered") {
            setOverdueOnly(false);
            setAffectedOnly(false);
            setNotificationFilter("all");
          }
          if ((item === "delivered") !== (group === "delivered")) setTechnician("");
        }}>
          {t(`queue.group.${item}`)} <span>{view.counts[item]}</span>
        </button>)}
      </div>
      <div className="queue-search">
        <label>{t("queue.search")}<input type="search" value={query} onChange={(event) => setQuery(event.target.value)} /></label>
        <div className="queue-technician-filter">
          <label htmlFor={technicianFilterId}>{t("queue.technician")}</label>
          <select id={technicianFilterId} value={technician} onChange={(event) => setTechnician(event.target.value)}>
            <option value="">{t("queue.allTechnicians")}</option>
            <option value="unassigned">{t("orders.noTechnician")}</option>
            {technician && technician !== "unassigned" && !view.technicians.some(([id]) => id === technician) &&
              <option value={technician}>{t("queue.previousTechnician")}</option>}
            {view.technicians.map(([id, name]) => <option value={id} key={id}>{name}</option>)}
          </select>
        </div>
        {group !== "delivered" && <label className="queue-overdue-filter">
          <input type="checkbox" checked={overdueOnly} onChange={(event) => setOverdueOnly(event.target.checked)} />
          {t("queue.overdueOnly", { count: view.overdueCount })}
        </label>}
        {group !== "delivered" && <label className="queue-overdue-filter">
          <input type="checkbox" checked={affectedOnly} onChange={(event) => setAffectedOnly(event.target.checked)} />
          {t("queue.affectedPartsFilter", { count: view.affectedCount })}
        </label>}
      </div>
      {group !== "delivered" && <div className="queue-filters queue-notification-filters" role="group"
        aria-label={t("queue.notificationFilters")}>
        <button type="button" className="ghost-button" aria-pressed={notificationFilter === "all"}
          onClick={() => setNotificationFilter("all")}>{t("queue.allNotificationStates")}</button>
        {waitingNotificationStates.map((item) => <button key={item} type="button" className="ghost-button"
          aria-pressed={notificationFilter === item} onClick={() => setNotificationFilter(item)}>
          {t(`customerNotification.queue.${item}`)} <span>{view.notificationCounts[item]}</span>
        </button>)}
      </div>}
      <div className="queue-notification-filters" role="group" aria-labelledby={partNotificationFilterId}>
        <p className="queue-filter-title" id={partNotificationFilterId}>{t("queue.partNotificationFilters")}</p>
        <div className="queue-filters">
          {partNotificationFilters.map((item) => <button key={item} type="button" className="ghost-button"
            aria-pressed={partNotificationFilter === item} disabled={sendingReminders} onClick={() => {
              if (partNotificationFilter === item) return;
              setSelectedReminders(new Set());
              setPartNotificationFilter(item);
            }}>
            {t(`queue.partNotificationFilter.${item}`)}
            {item !== "all" && <span aria-live="polite">{formatNumber(view.partNotificationCounts[item], language)}</span>}
          </button>)}
        </div>
      </div>
      {partNotificationFilter === "overdueReminder" && <>
        {view.rows.length > 0 && <div className="queue-filters queue-bulk-reminders">
          <button type="button" className="secondary-button" onClick={() => void sendSelectedReminders(overdueRemindersSelected)}
            disabled={loading || receiving || sendingReminders || overdueRemindersSelected.length === 0}>
            <Bell size={16} aria-hidden="true" /> {t(sendingReminders ? "common.saving" : "queue.sendSelectedReminders")}
            <span>{formatNumber(overdueRemindersSelected.length, language)}</span>
          </button>
        </div>}
        {reminderBatchResults.length > 0 && <PartReminderBatchResults results={reminderBatchResults}
          busy={sendingReminders || loading || receiving} retry={(targets) => void sendSelectedReminders(targets, true)} />}
      </>}
      {view.rows.length > 0 ? <ul className="queue-list">
        {view.rows.map(({ order, next, receiptId }) => <li className={`queue-row${order.delivery_state === "overdue" ? " queue-row-overdue" : ""}`} key={order.work_order_id}>
          <div className="queue-vehicle">
            {partNotificationFilter === "overdueReminder" && receiptId && <label className="queue-reminder-select">
              <input type="checkbox" checked={selectedReminders.has(receiptId)} disabled={sendingReminders}
                aria-label={t("queue.selectReminderOrder", { code: orderCode(order.work_order_id) })}
                onChange={(event) => toggleReminder(receiptId, event.target.checked)} />
              {t("queue.selectReminder")}
            </label>}
            <Link className="queue-order-link" to={`/work-orders?order=${order.work_order_id}`}>
              {order.vehicle_description}
            </Link>
            <small>{orderCode(order.work_order_id)} · {order.vehicle_code}</small>
            {order.action === "delivered" || order.action === "ready_for_pickup"
              ? <span className={`queue-handover-state ${order.action}`}>{t(`handover.state.${order.action}`)}</span>
              : <StatusBadge status={order.status} />}
          </div>
          <div className="queue-reason">
            <small>{t("queue.reason")}</small>
            <strong>{t(reasonKey(order))}</strong>
            {order.ordered_parts_count > 0 && <small>{t("queue.partsExpected", { count: order.ordered_parts_count })}</small>}
            {order.parts_expected_on && <span>
              <small>{t("queue.partsDate")}</small>
              <time dateTime={order.parts_expected_on}>{formatDateOnly(order.parts_expected_on, language)}</time>
            </span>}
            {!!order.affected_parts?.length && <div className="queue-parts-impact">
              <strong>{t(order.parts_delivery_conflict ? "queue.partsConflict" : "queue.affectedParts")}</strong>
              <AffectedPartOrders parts={order.affected_parts} />
              <Link className="text-button" to={`/work-orders?order=${order.work_order_id}#part-orders`}>
                {t("procurement.title")} <ArrowUpRight size={13} aria-hidden="true" />
              </Link>
            </div>}
            {!!order.pending_parts?.length && !["completed", "cancelled"].includes(order.status) && <ul className="queue-part-receipts">
              {order.pending_parts.map((part) => <li key={part.id}>
                <strong>{part.part_name}</strong>
                <small>{part.sku} · {formatNumber(Number(part.quantity), language)} {t(`inventory.unit.${part.unit}`)}</small>
                {confirmation === part.id ? <div className="queue-receipt-confirmation">
                  <small>{t("partsReady.receiptHelp")}</small>
                  <div className="procurement-actions">
                    <button type="button" className="primary-button" disabled={receiving}
                      onClick={() => void receivePart(order.work_order_id, part)}>{t(receiving ? "common.saving" : "partsReady.confirmReceipt")}</button>
                    <button type="button" className="ghost-button" disabled={receiving} onClick={() => setConfirmation(null)}>{t("common.cancel")}</button>
                  </div>
                </div> : <button type="button" className="secondary-button" disabled={loading || receiving}
                  onClick={() => { setReceiptError(""); setConfirmation(part.id); }}>
                  <PackageCheck size={16} aria-hidden="true" /> {t("procurement.receive")}
                </button>}
              </li>)}
            </ul>}
            {order.action === "await_balance" && order.balance_due != null && <span>
              <small>{t("finance.balance")}</small>
              <strong>{formatCurrency(order.balance_due, language)}</strong>
            </span>}
          </div>
          <div className="queue-technical">
            <small className="queue-field-label"><UserRound size={15} aria-hidden="true" />{t("queue.technician")}</small>
            <strong>{order.technician_name ?? t("orders.noTechnician")}</strong>
            {order.part_notification && <div className="queue-customer-notification queue-part-notification">
              <span className={`queue-notification-state ${order.part_notification.state === "read" ? "notified" : order.part_notification.state === "unread" ? "pending" : ""}`}>
                {t(`partsReady.readStatus.${order.part_notification.state}`)}
              </span>
              {(order.part_notification.state === "unread" || order.last_part_reminder) && <PartNotificationReminderButton
                key={order.part_notification.receipt_id} orderId={order.work_order_id}
                receiptId={order.part_notification.receipt_id} lastReminder={order.last_part_reminder}
                canSend={order.part_notification.state === "unread"}
                showWaitWarning={partNotificationFilter === "remindedUnread" || partNotificationFilter === "overdueReminder"}
                onChanged={load} notify={notify} />}
            </div>}
          </div>
          <div className="queue-delivery">
            <small className="queue-field-label"><CalendarClock size={15} aria-hidden="true" />
              {t(order.delivered_at ? "handover.timestamp" : "queue.delivery")}</small>
            {order.delivered_at ? <>
              <time dateTime={order.delivered_at}>{formatDate(order.delivered_at, language, "Europe/Istanbul")}</time>
              <small>{t("handover.actor")} · {order.delivered_by_name ?? t("handover.unknownActor")}</small>
            </> : order.expected_delivery_on ? <>
              <time dateTime={order.expected_delivery_time ? `${order.expected_delivery_on}T${order.expected_delivery_time}` : order.expected_delivery_on}>
                {formatDateOnly(order.expected_delivery_on, language)}
                {order.expected_delivery_time && ` · ${order.expected_delivery_time.slice(0, 5)}`}
              </time>
              {!order.expected_delivery_time && <small>{t("queue.noDeliveryTime")}</small>}
              {order.delivery_state === "today" && <small className="queue-today">{t("queue.today")}</small>}
              {order.delivery_state === "overdue" && <small className="queue-overdue">{t("queue.overdue")}</small>}
            </> : <strong>{t("queue.unscheduled")}</strong>}
            {order.delivery_delay_reason && <small className="queue-delay-reason">
              {t("delay.reason")} · {order.delivery_delay_reason}
            </small>}
            {order.customer_notification_state && <div className="queue-customer-notification">
              <span className={`queue-notification-state ${order.customer_notification_state}`}>
                {t(`customerNotification.queue.${order.customer_notification_state}`)}
              </span>
              {order.customer_notified_at && <small>
                {t("customerNotification.last")} · <time dateTime={order.customer_notified_at}>
                  {formatDate(order.customer_notified_at, language, "Europe/Istanbul")}
                </time>
              </small>}
            </div>}
            {order.action !== "delivered" && order.status !== "cancelled" && <>
              <Link className="ghost-button queue-reschedule" to={`/work-orders/${order.work_order_id}/delivery-plan`}>
                {t(order.affected_parts?.length ? "queue.updateDeliveryPlan" : "delay.open")}
              </Link>
              {order.delivery_delay_reason && !order.parts_delivery_conflict && <DeliveryDelayWhatsApp orderId={order.work_order_id} />}
            </>}
          </div>
          <Link className="ghost-button" to={next.url} onClick={(event) => {
            if (!event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey && next.label === "handover.open" &&
              sendToMobilePanel({ kind: "vehicle-handover", orderId: order.work_order_id })) {
              event.preventDefault();
            }
          }}>{t(next.label)} <ArrowUpRight size={15} /></Link>
        </li>)}
      </ul> : <div className="empty-state"><ListTodo size={26} /><p>{t(view.counts.all || group === "delivered" ? "queue.noMatch" : "queue.empty")}</p></div>}
    </section>}
  </div>;
}
