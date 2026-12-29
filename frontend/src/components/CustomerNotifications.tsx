import { ArrowUpRight, Bell } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";

import { ApiError } from "../api";
import { customerApi } from "../customerPortal";
import { useI18n } from "../i18n";
import { formatCurrency, formatDate } from "../utils";

type CustomerNotice = {
  id: string;
  number: string;
  workshop: string;
  date: string;
} & (
  | { kind: "estimate" | "invoice" }
  | { kind: "payment"; invoiceId: string; amount: string; balance: string; currency: string }
);

const noticeTitle = {
  estimate: "customer.newEstimateNotification",
  invoice: "customer.newInvoiceNotification",
  payment: "customer.invoicePaymentNotification",
} as const;

export function CustomerNotifications({ refreshKey }: { refreshKey: number }) {
  const { language, t } = useI18n();
  const navigate = useNavigate();
  const details = useRef<HTMLDetailsElement>(null);
  const revision = useRef(0);
  const [items, setItems] = useState<CustomerNotice[]>();
  const [busy, setBusy] = useState(false);
  const [loadError, setLoadError] = useState(false);
  const [openError, setOpenError] = useState("");
  const label = t("customer.notifications");

  useEffect(() => {
    const controller = new AbortController();
    async function load() {
      if (document.hidden) return;
      const requested = ++revision.current;
      const [estimates, invoices, payments] = await Promise.allSettled([
        customerApi.estimateNotifications(controller.signal), customerApi.invoiceNotifications(controller.signal),
        customerApi.invoicePaymentNotifications(controller.signal),
      ]);
      if (controller.signal.aborted || requested !== revision.current) return;
      setLoadError([estimates, invoices, payments].some((result) => result.status === "rejected"));
      setItems((current) => {
        const estimateItems: CustomerNotice[] = estimates.status === "fulfilled"
          ? estimates.value.map((item) => ({
            kind: "estimate", id: item.estimate_id, number: item.estimate_number, workshop: item.workshop, date: item.shared_at,
          }))
          : current?.filter((item) => item.kind === "estimate") ?? [];
        const invoiceItems: CustomerNotice[] = invoices.status === "fulfilled"
          ? invoices.value.map((item) => ({
            kind: "invoice", id: item.invoice_id, number: item.invoice_number, workshop: item.workshop, date: item.issued_at,
          }))
          : current?.filter((item) => item.kind === "invoice") ?? [];
        const paymentItems: CustomerNotice[] = payments.status === "fulfilled"
          ? payments.value.map((item) => ({
            kind: "payment", id: item.payment_id, invoiceId: item.invoice_id, number: item.invoice_number,
            workshop: item.workshop, date: item.recorded_at, amount: item.amount, balance: item.balance_due, currency: item.currency,
          }))
          : current?.filter((item) => item.kind === "payment") ?? [];
        return [...estimateItems, ...invoiceItems, ...paymentItems].sort((first, second) => Date.parse(second.date) - Date.parse(first.date));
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
  }, [refreshKey]);

  function remove(notice: CustomerNotice) {
    revision.current += 1;
    setItems((current) => current?.filter((item) => item.kind !== notice.kind || item.id !== notice.id));
  }

  async function open(item: CustomerNotice) {
    setBusy(true);
    setOpenError("");
    try {
      if (item.kind === "payment") await customerApi.readInvoicePaymentNotification(item.id);
      else if (item.kind === "invoice") await customerApi.readInvoiceNotification(item.id);
      else await customerApi.readEstimateNotification(item.id);
      remove(item);
      if (details.current) details.current.open = false;
      const path = item.kind === "estimate" ? `/estimate-approval/${item.id}`
        : `/customer/invoices/${item.kind === "payment" ? item.invoiceId : item.id}`;
      navigate(path, { state: { fromCustomerPortal: true } });
    } catch (problem) {
      if (problem instanceof ApiError && problem.status === 404) {
        remove(item);
        setOpenError(item.kind === "estimate" ? "customer.estimateNotificationUnavailable" : "customer.invoiceUnavailable");
      } else {
        setOpenError(problem instanceof ApiError && problem.status === 401 ? "customer.sessionExpired" : "common.connectionError");
      }
    } finally {
      setBusy(false);
    }
  }

  return <details ref={details} className="part-ready-notifications customer-notifications">
    <summary className="icon-button" title={label} aria-label={label}>
      <Bell size={18} aria-hidden="true" />
      {Boolean(items?.length) && <span className="part-ready-count" aria-live="polite">{items?.length}</span>}
    </summary>
    <section className="panel part-ready-menu" aria-label={label}>
      <h3>{label}</h3>
      {items?.length ? <ul>{items.map((item) => <li key={`${item.kind}:${item.id}`}>
        <button type="button" className="workshop-notice-button customer-notice-button" disabled={busy} onClick={() => void open(item)}>
          <span className="customer-notice-title">{t(noticeTitle[item.kind])}<ArrowUpRight size={15} aria-hidden="true" /></span>
          <strong>{item.number}</strong>
          <span>{item.workshop}</span>
          {item.kind === "payment" && <span className="customer-notice-payment">
            <span>{t("customer.paymentRecordedAmount")} <strong>{formatCurrency(item.amount, language, item.currency)}</strong></span>
            <span>{t("customer.invoiceBalance")} <strong>{formatCurrency(item.balance, language, item.currency)}</strong></span>
          </span>}
          <small><time dateTime={item.date}>{formatDate(item.date, language, "Europe/Istanbul")}</time></small>
        </button>
      </li>)}</ul> : !loadError && <p>{t(items ? "customer.noNotifications" : "common.loading")}</p>}
      {loadError && <p className="inline-warning" role="alert">{t("common.connectionError")}</p>}
      {openError && <p className="inline-warning" role="alert">{t(openError)}</p>}
    </section>
  </details>;
}
