import { useCallback, useEffect, useId, useRef, useState } from "react";
import { api } from "../api";
import { useI18n } from "../i18n";
import type { WorkOrderCustomerPhoneUpdate } from "../types";
import { createWorkOrderCustomerPhoneHook } from "../useWorkOrderCustomerPhone";

const useWorkOrderCustomerPhone = createWorkOrderCustomerPhoneHook({ useCallback, useEffect, useRef, useState });

export function WorkOrderCustomerPhoneEditor({ orderId }: { orderId: string }) {
  const { t } = useI18n();
  const read = useCallback(() => api.workOrderCustomerPhone(orderId), [orderId]);
  const write = useCallback((payload: WorkOrderCustomerPhoneUpdate) => api.updateWorkOrderCustomerPhone(orderId, payload), [orderId]);
  const phone = useWorkOrderCustomerPhone(read, write);
  const inputId = useId();

  return <section className="order-review-panel" aria-label={t("orders.customerPhoneTitle")}>
    <form className="work-order-customer-phone" onSubmit={(event) => { event.preventDefault(); void phone.save(); }}>
      <label htmlFor={inputId}>{t("orders.customerPhoneOptional")}</label>
      <div className="work-order-customer-phone-actions">
        <input id={inputId} type="tel" inputMode="tel" maxLength={40} placeholder="+90 5XX XXX XX XX"
          value={phone.input} disabled={phone.saved === undefined || phone.saving || phone.needsReload}
          aria-invalid={phone.invalid} aria-describedby={`${inputId}-help`} onChange={(event) => phone.edit(event.target.value)} />
        {phone.needsReload ? <button type="button" className="ghost-button" onClick={phone.reload}>{t("common.refresh")}</button>
          : <button type="submit" className="secondary-button" disabled={!phone.canSave}>
            {t(phone.saving ? "common.saving" : "orders.customerPhoneSave")}
          </button>}
      </div>
      <small id={`${inputId}-help`} className={phone.invalid ? "field-error" : "field-help"}>
        {t(phone.invalid ? "orders.customerPhoneInvalid" : "orders.customerPhoneEditHelp")}
      </small>
      {phone.feedback && <small role={phone.feedback === "saved" ? "status" : "alert"}
        className={phone.feedback === "saved" ? "muted-text" : "field-error"}>
        {t(`orders.customerPhone.${phone.feedback}`)}
      </small>}
      {phone.saved === undefined && !phone.needsReload && <small role="status">{t("common.loading")}</small>}
    </form>
  </section>;
}
