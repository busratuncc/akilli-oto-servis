import { ArrowUpRight, Bell } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";

import { ApiError } from "../api";
import { customerApi, type CustomerEstimateNotice } from "../customerPortal";
import { useI18n } from "../i18n";
import { formatDate } from "../utils";

export function CustomerEstimateNotifications({ refreshKey }: { refreshKey: number }) {
  const { language, t } = useI18n();
  const navigate = useNavigate();
  const details = useRef<HTMLDetailsElement>(null);
  const revision = useRef(0);
  const [items, setItems] = useState<CustomerEstimateNotice[]>();
  const [busy, setBusy] = useState(false);
  const [loadError, setLoadError] = useState(false);
  const [openError, setOpenError] = useState("");
  const label = t("customer.notifications");

  useEffect(() => {
    const controller = new AbortController();
    async function load() {
      if (document.hidden) return;
      const requested = ++revision.current;
      try {
        const notices = await customerApi.estimateNotifications(controller.signal);
        if (controller.signal.aborted || requested !== revision.current) return;
        setItems(notices);
        setLoadError(false);
      } catch {
        if (!controller.signal.aborted && requested === revision.current) setLoadError(true);
      }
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

  function remove(estimateId: string) {
    revision.current += 1;
    setItems((current) => current?.filter((item) => item.estimate_id !== estimateId));
  }

  async function open(item: CustomerEstimateNotice) {
    setBusy(true);
    setOpenError("");
    try {
      await customerApi.readEstimateNotification(item.estimate_id);
      remove(item.estimate_id);
      if (details.current) details.current.open = false;
      navigate(`/estimate-approval/${item.estimate_id}`, { state: { fromCustomerPortal: true } });
    } catch (problem) {
      if (problem instanceof ApiError && problem.status === 404) {
        remove(item.estimate_id);
        setOpenError("customer.estimateNotificationUnavailable");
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
      {items?.length ? <ul>{items.map((item) => <li key={item.estimate_id}>
        <button type="button" className="workshop-notice-button customer-notice-button" disabled={busy} onClick={() => void open(item)}>
          <span className="customer-notice-title">{t("customer.newEstimateNotification")}<ArrowUpRight size={15} aria-hidden="true" /></span>
          <strong>{item.estimate_number}</strong>
          <span>{item.workshop}</span>
          <small><time dateTime={item.shared_at}>{formatDate(item.shared_at, language, "Europe/Istanbul")}</time></small>
        </button>
      </li>)}</ul> : !loadError && <p>{t(items ? "customer.noNotifications" : "common.loading")}</p>}
      {loadError && <p className="inline-warning" role="alert">{t("common.connectionError")}</p>}
      {openError && <p className="inline-warning" role="alert">{t(openError)}</p>}
    </section>
  </details>;
}
