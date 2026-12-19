import { FormEvent, useState } from "react";

import { api } from "../api";
import { useI18n } from "../i18n";
import type { DepositRefund, Estimate, EstimateExtra, EstimateExtraInput, InventoryPart } from "../types";
import { formatCurrency, formatDate } from "../utils";

export function EstimateExtrasList({ extras, refund, defaultTaxRate, renderAction }: {
  extras: EstimateExtra[];
  refund: DepositRefund | null;
  defaultTaxRate: string;
  renderAction?: (extra: EstimateExtra) => React.ReactNode;
}) {
  const { t, language } = useI18n();
  return <>
    {extras.length > 0 && <section className="estimate-convert">
      <h4>{t("extra.title")}</h4>
      {extras.map((item) => <article className="estimate-note" key={item.id}>
        <strong>{item.description} · {formatCurrency(item.charged_amount, language)}</strong>
        <p>{item.quantity} × {formatCurrency(item.unit_price, language)} · {t(`finance.${item.item_type}`)} · {t("finance.vatAtRate", { rate: Number(item.tax_rate ?? defaultTaxRate) })}</p>
        <p>{item.reason}</p>
        <span className={`estimate-status estimate-status-${item.status === "pending" ? "sent" : item.status}`}>{t(`extra.status.${item.status}`)}</span>
        {item.decided_at && <small> · {formatDate(item.decided_at, language)}</small>}
        {item.status === "pending" && renderAction?.(item)}
      </article>)}
    </section>}
    {refund && <section className="estimate-response">
      <strong>{t(refund.reference.startsWith("TEST-REF-") ? "extra.testRefunded" : "extra.refunded")} · {formatCurrency(refund.amount, language)}</strong>
      <p>{refund.reference} · {formatDate(refund.created_at, language)}</p>
      <p>{refund.reason}</p>
    </section>}
  </>;
}

const emptyExtra = (taxRate: string): EstimateExtraInput => ({
  item_type: "labor", inventory_part_id: null, description: "", reason: "", quantity: "1", unit_price: "", tax_rate: taxRate,
});

export function EstimateExtraControls({ estimate, parts, canRefund, busy, onChange, actionPage }: {
  estimate: Estimate;
  parts: InventoryPart[];
  canRefund: boolean;
  busy: boolean;
  onChange: (value: Estimate) => void;
  actionPage?: { form?: "extra" | "refund"; open: (form: "extra" | "refund") => void; close: () => void };
}) {
  const { t, language } = useI18n();
  const [extra, setExtra] = useState(() => emptyExtra(estimate.tax_rate));
  const [inlineForm, setInlineForm] = useState<"extra" | "refund">();
  const form = actionPage ? actionPage.form : inlineForm;
  const showExtra = form === "extra";
  const showRefund = form === "refund";
  const [reason, setReason] = useState("");
  const [returnParts, setReturnParts] = useState(false);
  const [manualRefundConfirmed, setManualRefundConfirmed] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const disabled = busy || saving;
  const isManualRefund = estimate.deposit_payment != null && estimate.deposit_payment.method !== "test_card";

  function openForm(form: "extra" | "refund") {
    if (actionPage) actionPage.open(form);
    else setInlineForm(form);
  }

  function closeForm() {
    if (actionPage?.form) actionPage.close();
    else setInlineForm(undefined);
  }

  async function run(action: () => Promise<Estimate>) {
    setSaving(true);
    setError("");
    try {
      onChange(await action());
      closeForm();
      setExtra(emptyExtra(estimate.tax_rate));
      setReason("");
      setReturnParts(false);
      setManualRefundConfirmed(false);
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : t("extra.error"));
    } finally {
      setSaving(false);
    }
  }

  function submitExtra(event: FormEvent) {
    event.preventDefault();
    void run(() => api.requestEstimateExtra(estimate.id, extra));
  }

  return <>
    {!actionPage?.form && <><EstimateExtrasList extras={estimate.extras} refund={estimate.refund} defaultTaxRate={estimate.tax_rate} renderAction={(item) =>
      <button className="ghost-button full-button" disabled={disabled} onClick={() => void run(() => api.withdrawEstimateExtra(estimate.id, item.id))}>{t("extra.withdraw")}</button>
    } />
    {estimate.extras.some((item) => item.status === "pending") && <p className="muted-text">{t("extra.shareHelp")}</p>}
    {estimate.can_request_extra && !showExtra && <button className="secondary-button full-button" disabled={disabled} onClick={() => openForm("extra")}>{t("extra.add")}</button>}
    </>}
    {showExtra && estimate.can_request_extra && <form className="estimate-convert" onSubmit={submitExtra}>
      <h4>{t("extra.add")}</h4>
      <label>{t("finance.itemType")}<select value={extra.item_type} onChange={(event) => setExtra({ ...extra, item_type: event.target.value as EstimateExtraInput["item_type"], inventory_part_id: null })}>
        {(["labor", "part", "other"] as const).map((type) => <option key={type} value={type}>{t(`finance.${type}`)}</option>)}
      </select></label>
      {extra.item_type === "part" && <label>{t("extra.stockPart")}<select value={extra.inventory_part_id ?? ""} onChange={(event) => {
        const part = parts.find((item) => item.id === event.target.value);
        setExtra({ ...extra, inventory_part_id: part?.id ?? null, description: part?.name ?? extra.description, unit_price: part?.sale_price ?? extra.unit_price });
      }}><option value="">{t("finance.manualPart")}</option>{parts.map((part) => <option key={part.id} value={part.id}>{part.name} · {part.available_quantity}</option>)}</select></label>}
      <label>{t("finance.description")}<input required minLength={2} maxLength={240} value={extra.description} onChange={(event) => setExtra({ ...extra, description: event.target.value })} /></label>
      <label>{t("extra.reason")}<textarea required minLength={3} maxLength={1000} value={extra.reason} onChange={(event) => setExtra({ ...extra, reason: event.target.value })} /></label>
      <div className="estimate-form-top">
        <label>{t("finance.quantity")}<input required type="number" min="0.01" max="100000" step="0.01" value={extra.quantity} onChange={(event) => setExtra({ ...extra, quantity: event.target.value })} /></label>
        <label>{t("finance.unitPrice")}<input required type="number" min="0.01" max="100000000" step="0.01" value={extra.unit_price} onChange={(event) => setExtra({ ...extra, unit_price: event.target.value })} /></label>
        <label>{t("finance.taxRate")}<input required type="number" min="0" max="100" step="0.01" value={extra.tax_rate} onChange={(event) => setExtra({ ...extra, tax_rate: event.target.value })} /></label>
      </div>
      <div className="form-actions"><button type="button" className="ghost-button" disabled={disabled} onClick={closeForm}>{t("common.cancel")}</button><button className="primary-button" disabled={disabled}>{t("extra.request")}</button></div>
    </form>}
    {canRefund && estimate.can_refund_deposit && !showRefund && !actionPage?.form && <button className="ghost-button full-button" disabled={disabled}
      onClick={() => openForm("refund")}>{t("extra.cancelRefund")}</button>}
    {canRefund && estimate.can_refund_deposit && showRefund && <form className="estimate-convert" onSubmit={(event) => {
      event.preventDefault();
      void run(() => api.refundDeposit(estimate.id, reason, returnParts, isManualRefund && manualRefundConfirmed));
    }}>
      <p>{t(isManualRefund ? "extra.manualRefundHelp" : "extra.refundHelp", { amount: formatCurrency(estimate.deposit_paid, language) })}</p>
      <label>{t("extra.refundReason")}<textarea required minLength={3} maxLength={1000} value={reason} onChange={(event) => setReason(event.target.value)} /></label>
      {isManualRefund && <label className="check-label"><input type="checkbox" required checked={manualRefundConfirmed} onChange={(event) => setManualRefundConfirmed(event.target.checked)} />{t("extra.manualRefundConfirmed")}</label>}
      {estimate.converted_invoice_id && <label className="check-label"><input type="checkbox" checked={returnParts} onChange={(event) => setReturnParts(event.target.checked)} />{t("extra.returnParts")}</label>}
      <div className="form-actions estimate-refund-actions">
        <button type="button" className="ghost-button" disabled={disabled} onClick={() => {
          closeForm();
          setManualRefundConfirmed(false);
        }}>{t("common.cancel")}</button>
        <button
          type="submit"
          className="primary-button"
          disabled={disabled || reason.trim().length < 3 || (isManualRefund && !manualRefundConfirmed)}
        >
          {t("extra.confirmRefund")}
        </button>
      </div>
    </form>}
    {error && <p className="inline-warning" role="alert">{error}</p>}
  </>;
}
