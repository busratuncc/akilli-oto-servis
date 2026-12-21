import { useCallback, useEffect, useRef, useState } from "react";
import { useLocation } from "react-router-dom";

import { api } from "../api";
import { useI18n } from "../i18n";
import { createCustomerNotificationsHook } from "../useWorkOrderCustomerNotifications";
import { formatDate } from "../utils";
import { newClientRequestId } from "../workOrderDraft";

const useCustomerNotifications = createCustomerNotificationsHook({ useEffect, useRef, useState });

export function WorkOrderCustomerNotifications({ orderId, planRevision }: { orderId: string; planRevision?: number }) {
  const { t, language } = useI18n();
  const location = useLocation();
  const section = useRef<HTMLElement>(null);
  const read = useCallback(() => api.workOrderCustomerNotifications(orderId), [orderId]);
  const write = useCallback((id: string) => api.recordWorkOrderCustomerNotification(orderId, id, planRevision), [orderId, planRevision]);
  const { history, failed, confirming, saving, saveError, reload, setConfirming, cancel, confirm } =
    useCustomerNotifications(read, write, newClientRequestId);
  useEffect(() => {
    if (location.hash === "#customer-notifications") {
      section.current?.focus({ preventScroll: true });
      section.current?.scrollIntoView({ block: "start" });
    }
  }, [location.hash]);

  return <section ref={section} id="customer-notifications" tabIndex={-1} className="order-review-panel"
    aria-label={t("customerNotification.history")}>
    <h4>{t("customerNotification.history")}</h4>
    {!history && !failed && <p role="status">{t("common.loading")}</p>}
    {failed && <>
      <p role="alert" className="inline-warning">{t("customerNotification.loadError")}</p>
      <button type="button" className="ghost-button" onClick={reload}>{t("common.refresh")}</button>
    </>}
    {history?.length === 0 && <p className="muted-text">{t("customerNotification.empty")}</p>}
    {history && history.length > 0 && <ul className="customer-notification-history">
      {history.map(record => <li key={record.id}>
        <strong>{t("customerNotification.recorded")}</strong>
        <span>{record.actor_name} · <time dateTime={record.notified_at}>{formatDate(record.notified_at, language, "Europe/Istanbul")}</time></span>
      </li>)}
    </ul>}
    {history && <div className="customer-notification-action">
      {confirming ? <>
        <p>{t("customerNotification.confirmText")}</p>
        <div className="customer-notification-buttons">
          <button type="button" className="ghost-button" disabled={saving} onClick={cancel}>{t("common.cancel")}</button>
          <button type="button" className="primary-button" disabled={saving || saveError === "planChanged"} onClick={() => void confirm()}>
            {t(saving ? "common.saving" : "customerNotification.confirm")}
          </button>
        </div>
        {saveError && <p role="alert" className="inline-warning">{t(`customerNotification.${saveError}`)}</p>}
      </> : <button type="button" className="secondary-button" onClick={() => setConfirming(true)}>
        {t(history.length ? "customerNotification.markAgain" : "customerNotification.mark")}
      </button>}
    </div>}
  </section>;
}
