import { ArrowUpRight, Bell, CheckCheck, Mail, MailOpen } from "lucide-react";
import { useCallback, useEffect, useId, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";

import { ApiError } from "../api";
import { customerApi, type ArchivedCustomerNotice, type CustomerNoticeFilters, type CustomerServiceStatusNotice } from "../customerPortal";
import { useI18n } from "../i18n";
import { formatCurrency, formatDate, formatDateOnly, formatNumber } from "../utils";
import { CustomerNoticeSavedFilters } from "./CustomerNoticeSavedFilters";

type CustomerNotice = {
  id: string;
  number: string;
  workshop: string;
  date: string;
  read: boolean;
} & (
  | { kind: "estimate" | "invoice" }
  | { kind: "payment"; invoiceId: string; amount: string; balance: string; currency: string }
  | { kind: "service"; workOrderId: string; status: CustomerServiceStatusNotice["status"] }
  | { kind: "delivery"; workOrderId: string; deliveryDate: string | null; deliveryTime: string | null }
  | { kind: "pickup"; workOrderId: string }
  | { kind: "archive"; originalKind: ArchivedCustomerNotice["kind"]; workOrderId: string; estimateId: string | null }
);

const noticeFilters = {
  all: "common.all",
  unread: "customer.noticeUnread",
  read: "customer.noticeRead",
} as const;

const noticeTitle = {
  estimate: "customer.newEstimateNotification",
  invoice: "customer.newInvoiceNotification",
  payment: "customer.invoicePaymentNotification",
  service: "customer.serviceStatusNotification",
  delivery: "customer.deliveryPlanNotification",
  pickup: "customer.pickupNotification",
} as const;

const noticeTypeFilters = {
  all: "customer.allNoticeTypes",
  estimate: "customer.noticeTypeEstimate",
  invoice: "customer.noticeTypeInvoice",
  payment: "customer.noticeTypePayment",
  service: "customer.noticeTypeService",
  delivery: "customer.noticeTypeDelivery",
  pickup: "customer.noticeTypePickup",
} as const satisfies Record<keyof typeof noticeTitle | "all", string>;

const noticeActions = {
  estimate: { read: customerApi.readEstimateNotification, unavailable: "customer.estimateNotificationUnavailable" },
  invoice: { read: customerApi.readInvoiceNotification, unavailable: "customer.invoiceUnavailable" },
  payment: { read: customerApi.readInvoicePaymentNotification, unavailable: "customer.invoiceUnavailable" },
  service: { read: customerApi.readServiceStatusNotification, unavailable: "customer.serviceUnavailable" },
  delivery: { read: customerApi.readDeliveryPlanNotification, unavailable: "customer.deliveryPlanUnavailable" },
  pickup: { read: customerApi.readPickupNotification, unavailable: "customer.pickupUnavailable" },
  archive: { read: customerApi.readArchivedNotification, unavailable: "customer.noticeUnavailable" },
} as const;

const noticeTimeZone = "Europe/Istanbul";
const noticeDay = new Intl.DateTimeFormat("sv-SE", { timeZone: noticeTimeZone });
const emptyDateRange = { start: "", end: "" };

function noticeType(item: CustomerNotice) {
  return item.kind === "archive" ? item.originalKind : item.kind;
}

function noticePath(item: CustomerNotice) {
  if (item.kind === "archive" && item.estimateId) return `/estimate-approval/${item.estimateId}`;
  if (item.kind === "service" && item.status === "delivered") return `/service-tracking/${item.workOrderId}?view=handover`;
  if ("workOrderId" in item) return `/service-tracking/${item.workOrderId}`;
  if (item.kind === "estimate") return `/estimate-approval/${item.id}`;
  return `/customer/invoices/${item.kind === "payment" ? item.invoiceId : item.id}`;
}

export function CustomerNotifications({ refreshKey }: { refreshKey: number }) {
  const { language, t } = useI18n();
  const navigate = useNavigate();
  const details = useRef<HTMLDetailsElement>(null);
  const filtersTouched = useRef(false);
  const revision = useRef(0);
  const searchId = useId();
  const typeFilterId = useId();
  const dateRangeErrorId = useId();
  const [items, setItems] = useState<CustomerNotice[]>();
  const [historyOpen, setHistoryOpen] = useState(false);
  const [appliedPresetId, setAppliedPresetId] = useState<string>();
  const [dismissedPresetId, setDismissedPresetId] = useState<string>();
  const [search, setSearch] = useState("");
  const [filter, setFilter] = useState<keyof typeof noticeFilters>("all");
  const [typeFilter, setTypeFilter] = useState<keyof typeof noticeTypeFilters>("all");
  const [dateRange, setDateRange] = useState(emptyDateRange);
  const [pending, setPending] = useState<"single" | "read-all">();
  const [refreshAfterChange, setRefreshAfterChange] = useState(0);
  const [loadError, setLoadError] = useState(false);
  const [openError, setOpenError] = useState("");
  const label = t("customer.notifications");
  const unreadCount = items?.filter((item) => !item.read).length ?? 0;
  const searchTerm = search.trim().toUpperCase();
  const { start, end } = dateRange;
  const hasDateFilter = Boolean(start || end);
  const hasFilters = Boolean(search || hasDateFilter || typeFilter !== "all" || filter !== "all");
  const invalidDateRange = Boolean(start && end && start > end);
  const matchingItems = invalidDateRange ? [] : items?.filter((item) => {
    if (searchTerm && !item.number.toUpperCase().includes(searchTerm)) return false;
    if (!hasDateFilter) return true;
    const day = noticeDay.format(new Date(item.date));
    return (!start || day >= start) && (!end || day <= end);
  });
  const matchingReadStatus = filter === "all" ? matchingItems : matchingItems?.filter((item) => item.read === (filter === "read"));
  const matchingType = typeFilter === "all" ? matchingItems : matchingItems?.filter((item) => noticeType(item) === typeFilter);
  const visibleItems = typeFilter === "all" ? matchingReadStatus : matchingReadStatus?.filter((item) => noticeType(item) === typeFilter);
  const canShowCounts = Boolean(items && !loadError && !invalidDateRange);
  const matchingTypeCount = matchingType?.length ?? 0;
  const matchingReadCount = matchingType?.filter((item) => item.read).length ?? 0;
  const readStatusCounts = { all: matchingTypeCount, read: matchingReadCount, unread: matchingTypeCount - matchingReadCount };
  const noticeTypeCounts = new Map<keyof typeof noticeTypeFilters, number>();
  noticeTypeCounts.set("all", matchingReadStatus?.length ?? 0);
  for (const item of matchingReadStatus ?? []) {
    const type = noticeType(item);
    noticeTypeCounts.set(type, (noticeTypeCounts.get(type) ?? 0) + 1);
  }
  const emptyMessage = typeFilter !== "all" || hasDateFilter || searchTerm ? "customer.noMatchingNotices" :
    filter === "all" ? "customer.emptyNotificationHistory" :
    filter === "read" ? "customer.noReadNotices" : "customer.noNotifications";

  useEffect(() => {
    const controller = new AbortController();
    async function load() {
      if (document.hidden) return;
      const requested = ++revision.current;
      const results = await Promise.allSettled([
        customerApi.estimateNotifications(controller.signal), customerApi.invoiceNotifications(controller.signal),
        customerApi.invoicePaymentNotifications(controller.signal),
        customerApi.serviceStatusNotifications(controller.signal),
        customerApi.deliveryPlanNotifications(controller.signal),
        customerApi.pickupNotifications(controller.signal),
        customerApi.archivedNotifications(controller.signal),
      ]);
      if (controller.signal.aborted || requested !== revision.current) return;
      const [estimates, invoices, payments, services, deliveries, pickups, archives] = results;
      setLoadError(results.some((result) => result.status === "rejected"));
      setItems((current) => {
        const estimateItems: CustomerNotice[] = estimates.status === "fulfilled"
          ? estimates.value.map((item) => ({
            kind: "estimate", id: item.estimate_id, number: item.estimate_number, workshop: item.workshop, date: item.shared_at,
            read: Boolean(item.read_at),
          }))
          : current?.filter((item) => item.kind === "estimate") ?? [];
        const invoiceItems: CustomerNotice[] = invoices.status === "fulfilled"
          ? invoices.value.map((item) => ({
            kind: "invoice", id: item.invoice_id, number: item.invoice_number, workshop: item.workshop, date: item.issued_at,
            read: Boolean(item.read_at),
          }))
          : current?.filter((item) => item.kind === "invoice") ?? [];
        const paymentItems: CustomerNotice[] = payments.status === "fulfilled"
          ? payments.value.map((item) => ({
            kind: "payment", id: item.payment_id, invoiceId: item.invoice_id, number: item.invoice_number,
            workshop: item.workshop, date: item.recorded_at, amount: item.amount, balance: item.balance_due, currency: item.currency,
            read: Boolean(item.read_at),
          }))
          : current?.filter((item) => item.kind === "payment") ?? [];
        const serviceItems: CustomerNotice[] = services.status === "fulfilled"
          ? services.value.map((item) => ({
            kind: "service", id: item.id, workOrderId: item.work_order_id, number: item.reference,
            workshop: item.workshop, date: item.changed_at, status: item.status,
            read: Boolean(item.read_at),
          }))
          : current?.filter((item) => item.kind === "service") ?? [];
        const deliveryItems: CustomerNotice[] = deliveries.status === "fulfilled"
          ? deliveries.value.map((item) => ({
            kind: "delivery", id: item.id, workOrderId: item.work_order_id, number: item.reference, workshop: item.workshop,
            date: item.changed_at, deliveryDate: item.expected_delivery_on, deliveryTime: item.expected_delivery_time,
            read: Boolean(item.read_at),
          }))
          : current?.filter((item) => item.kind === "delivery") ?? [];
        const pickupItems: CustomerNotice[] = pickups.status === "fulfilled"
          ? pickups.value.map((item) => ({
            kind: "pickup", id: item.id, workOrderId: item.work_order_id, number: item.reference, workshop: item.workshop, date: item.ready_at,
            read: Boolean(item.read_at),
          }))
          : current?.filter((item) => item.kind === "pickup") ?? [];
        const archiveItems: CustomerNotice[] = archives.status === "fulfilled"
          ? archives.value.map((item) => ({
            kind: "archive", originalKind: item.kind, id: item.id, workOrderId: item.work_order_id, estimateId: item.estimate_id,
            number: item.reference, workshop: item.workshop, date: item.occurred_at, read: Boolean(item.read_at),
          }))
          : current?.filter((item) => item.kind === "archive") ?? [];
        return [...estimateItems, ...invoiceItems, ...paymentItems, ...serviceItems, ...deliveryItems, ...pickupItems, ...archiveItems]
          .sort((first, second) => Date.parse(second.date) - Date.parse(first.date));
      });
    }
    void load();
    const interval = window.setInterval(load, 30_000);
    document.addEventListener("visibilitychange", load);
    window.addEventListener("focus", load);
    const menu = details.current;
    const reloadWhenOpen = () => { if (menu?.open) void load(); };
    menu?.addEventListener("toggle", reloadWhenOpen);
    return () => {
      controller.abort();
      window.clearInterval(interval);
      document.removeEventListener("visibilitychange", load);
      window.removeEventListener("focus", load);
      menu?.removeEventListener("toggle", reloadWhenOpen);
    };
  }, [refreshKey, refreshAfterChange]);

  function remove(notice: CustomerNotice) {
    revision.current += 1;
    setItems((current) => current?.filter((item) => item.kind !== notice.kind || item.id !== notice.id));
  }

  async function markAllRead() {
    setPending("read-all");
    setOpenError("");
    try {
      const changed = await customerApi.readAllNotifications();
      const read = new Set(Object.entries(changed).flatMap(([kind, ids]) => ids.map((id) => `${kind}:${id}`)));
      revision.current += 1;
      setItems((current) => current?.map((item) =>
        !item.read && read.has(`${item.kind}:${item.id}`) ? { ...item, read: true } : item,
      ));
      setRefreshAfterChange((value) => value + 1);
    } catch (problem) {
      setOpenError(problem instanceof ApiError && problem.status === 401 ? "customer.sessionExpired" : "customer.noticeReadAllFailed");
    } finally {
      setPending(undefined);
    }
  }

  async function markNotice(item: CustomerNotice, read: boolean) {
    setPending("single");
    setOpenError("");
    const action = noticeActions[item.kind];
    try {
      if (read) {
        await action.read(item.id);
      } else {
        await customerApi.unreadNotification(item.kind, item.id);
      }
      revision.current += 1;
      setItems((current) => current?.map((notice) =>
        notice.id === item.id && notice.kind === item.kind ? { ...notice, read } : notice,
      ));
      setRefreshAfterChange((value) => value + 1);
      return true;
    } catch (problem) {
      if (problem instanceof ApiError && problem.status === 404) {
        remove(item);
        setRefreshAfterChange((value) => value + 1);
        setOpenError(read ? action.unavailable : "customer.noticeUnavailable");
      } else {
        setOpenError(problem instanceof ApiError && problem.status === 401
          ? "customer.sessionExpired" : read ? "customer.noticeMarkReadFailed" : "customer.noticeMarkUnreadFailed");
      }
      return false;
    } finally {
      setPending(undefined);
    }
  }

  function changeFilters(changed = true) {
    filtersTouched.current = true;
    if (changed) {
      setAppliedPresetId(undefined);
      setDismissedPresetId(undefined);
    }
  }

  function clearFilters() {
    changeFilters();
    setSearch("");
    setDateRange(emptyDateRange);
    setTypeFilter("all");
    setFilter("all");
  }

  const applyFilters = useCallback((filters: CustomerNoticeFilters, presetId?: string) => {
    setAppliedPresetId(presetId);
    setDismissedPresetId(undefined);
    setSearch(filters.search);
    setDateRange({ start: filters.start ?? "", end: filters.end ?? "" });
    setTypeFilter(filters.notice_type);
    setFilter(filters.read_status);
  }, []);

  const applyDefaultFilters = useCallback((filters: CustomerNoticeFilters, presetId: string) => {
    if (!filtersTouched.current) applyFilters(filters, presetId);
  }, [applyFilters]);

  const expireDismissal = useCallback((id: string) => {
    setDismissedPresetId((current) => current === id ? undefined : current);
  }, []);

  async function open(item: CustomerNotice) {
    if (!item.read && !(await markNotice(item, true))) return;
    if (details.current) details.current.open = false;
    navigate(noticePath(item), { state: { fromCustomerPortal: true } });
  }

  return <details ref={details} className="part-ready-notifications customer-notifications" onToggle={(event) => {
    if (event.target !== event.currentTarget) return;
    if (!event.currentTarget.open) {
      filtersTouched.current = false;
      setDismissedPresetId(undefined);
    }
    setHistoryOpen(event.currentTarget.open);
  }}>
    <summary className="icon-button" title={label} aria-label={label}>
      <Bell size={18} aria-hidden="true" />
      {unreadCount > 0 && <span className="part-ready-count" aria-live="polite">{unreadCount}</span>}
    </summary>
    <section className="panel part-ready-menu" aria-label={label}>
      <h3>{t("customer.notificationHistory")}</h3>
      <button type="button" className="ghost-button customer-notice-action" disabled={Boolean(pending) || unreadCount === 0}
        onClick={() => void markAllRead()}>
        <CheckCheck size={16} aria-hidden="true" />
        {t(pending === "read-all" ? "common.saving" : "customer.noticeReadAll")}
      </button>
      <div className="customer-notice-filters" role="group" aria-label={t("customer.notificationFilter")}>
        {(Object.keys(noticeFilters) as (keyof typeof noticeFilters)[]).map((value) =>
          <button key={value} type="button" aria-pressed={filter === value}
            disabled={canShowCounts && value !== "all" && readStatusCounts[value] === 0}
            onClick={() => { changeFilters(filter !== value); setFilter(value); }}>
            <span>{t(noticeFilters[value])}</span>
            {canShowCounts && <span className="customer-notice-status-count">
              {formatNumber(readStatusCounts[value], language)}
            </span>}
          </button>,
        )}
      </div>
      <div className="customer-notice-field">
        <label htmlFor={searchId}>{t("customer.noticeSearch")}</label>
        <input id={searchId} type="search" value={search} maxLength={120} autoComplete="off" spellCheck={false}
          onChange={(event) => { changeFilters(); setSearch(event.target.value); }} />
      </div>
      <div className="customer-notice-field">
        <label htmlFor={typeFilterId}>{t("customer.notificationTypeFilter")}</label>
        <select id={typeFilterId} className="customer-notice-type-filter" value={typeFilter}
          onChange={(event) => {
            changeFilters();
            setTypeFilter(event.target.value as keyof typeof noticeTypeFilters);
          }}>
          {(Object.keys(noticeTypeFilters) as (keyof typeof noticeTypeFilters)[]).map((type) => {
            const count = noticeTypeCounts.get(type) ?? 0;
            return <option key={type} value={type} disabled={canShowCounts && type !== "all" && count === 0}>
              {t(noticeTypeFilters[type])}{canShowCounts && ` (${formatNumber(count, language)})`}
            </option>;
          })}
        </select>
      </div>
      <fieldset className="customer-notice-dates" aria-describedby={invalidDateRange ? dateRangeErrorId : undefined}>
        <legend>{t("customer.notificationDateRange")}</legend>
        <div>
          <label>
            {t("vehicleHistory.startDate")}
            <input type="date" value={start} aria-invalid={invalidDateRange || undefined}
              onChange={(event) => { changeFilters(); setDateRange({ start: event.target.value, end }); }} />
          </label>
          <label>
            {t("vehicleHistory.endDate")}
            <input type="date" value={end} aria-invalid={invalidDateRange || undefined}
              onChange={(event) => { changeFilters(); setDateRange({ start, end: event.target.value }); }} />
          </label>
        </div>
      </fieldset>
      <div className="customer-notice-filter-actions">
        {hasDateFilter && <button type="button" className="ghost-button customer-notice-action"
          onClick={() => { changeFilters(); setDateRange(emptyDateRange); }}>
          {t("customer.clearNoticeDates")}
        </button>}
        <button type="button" className="ghost-button customer-notice-action" disabled={!hasFilters}
          onClick={clearFilters}>
          {t("customer.clearNoticeFilters")}
        </button>
      </div>
      {invalidDateRange && <p id={dateRangeErrorId} className="inline-warning" role="alert">
        {t("customer.invalidNoticeDates")}
      </p>}
      <CustomerNoticeSavedFilters
        historyOpen={historyOpen}
        appliedPresetId={appliedPresetId}
        dismissedPresetId={dismissedPresetId}
        filters={{ search, notice_type: typeFilter, read_status: filter, start: start || null, end: end || null }}
        canSave={!invalidDateRange && Boolean(searchTerm || hasDateFilter || typeFilter !== "all" || filter !== "all")}
        onApply={(saved, presetId) => { filtersTouched.current = true; applyFilters(saved, presetId); }}
        onApplyDefault={applyDefaultFilters}
        onClearFilters={clearFilters}
        onDismissApplied={(id) => { clearFilters(); setDismissedPresetId(id); }}
        onDismissalExpired={expireDismissal}
      />
      <div role="status">
        {canShowCounts && items && visibleItems && <p className="customer-notice-result-count">
          {t(hasFilters ? "customer.filteredNoticeCount" : "customer.totalNoticeCount", {
            count: formatNumber(visibleItems.length, language), total: formatNumber(items.length, language),
          })}
        </p>}
      </div>
      {visibleItems?.length ? <ul>{visibleItems.map((item) => {
        const delivered = item.kind === "service" && item.status === "delivered";
        const title = delivered ? "tracking.status.delivered" : noticeTitle[noticeType(item)];
        return <li key={`${item.kind}:${item.id}`}>
          <button type="button" className="workshop-notice-button customer-notice-button" disabled={Boolean(pending)} onClick={() => void open(item)}>
            <span className="customer-notice-title">{t(title)}<ArrowUpRight size={15} aria-hidden="true" /></span>
            <strong>{item.number}</strong>
            <span>{item.workshop}</span>
            {item.kind === "service" && <strong>{t(delivered ? "handover.receipt" : `tracking.status.${item.status}`)}</strong>}
            {item.kind === "delivery" && item.deliveryDate && <strong>
              <time dateTime={item.deliveryTime ? `${item.deliveryDate}T${item.deliveryTime}` : item.deliveryDate}>
                {formatDateOnly(item.deliveryDate, language)}{item.deliveryTime && ` · ${item.deliveryTime.slice(0, 5)}`}
              </time>
            </strong>}
            {item.kind === "payment" && <span className="customer-notice-payment">
              <span>{t("customer.paymentRecordedAmount")} <strong>{formatCurrency(item.amount, language, item.currency)}</strong></span>
              <span>{t("customer.invoiceBalance")} <strong>{formatCurrency(item.balance, language, item.currency)}</strong></span>
            </span>}
            <small className="customer-notice-meta">
              <time dateTime={item.date}>{formatDate(item.date, language, noticeTimeZone)}</time>
              <span className={item.read ? undefined : "customer-notice-unread"}>{t(noticeFilters[item.read ? "read" : "unread"])}</span>
            </small>
          </button>
          <button type="button" className="ghost-button customer-notice-action" disabled={Boolean(pending)}
            onClick={() => void markNotice(item, !item.read)}>
            {item.read ? <Mail size={15} aria-hidden="true" /> : <MailOpen size={15} aria-hidden="true" />}
            {t(item.read ? "customer.noticeMarkUnread" : "customer.noticeMarkRead")}
          </button>
        </li>;
      })}</ul> : !loadError && !invalidDateRange && <p role="status">{t(items ? emptyMessage : "common.loading")}</p>}
      {loadError && <p className="inline-warning" role="alert">{t("common.connectionError")}</p>}
      {openError && <p className="inline-warning" role="alert">{t(openError)}</p>}
    </section>
  </details>;
}
