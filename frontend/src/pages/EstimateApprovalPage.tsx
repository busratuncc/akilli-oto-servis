import { useEffect, useRef, useState } from "react";
import {
  CheckCircle2,
  Clock3,
  FileCheck2,
  LoaderCircle,
  ShieldCheck,
  Wrench,
  XCircle,
} from "lucide-react";
import { useParams, useSearchParams } from "react-router-dom";

import { api, ApiError } from "../api";
import { testCardPaymentsEnabled } from "../releaseConfig";
import { PublicServiceProgress } from "../components/CustomerProgress";
import { EstimateExtrasList } from "../components/EstimateExtras";
import { VatBreakdown } from "../components/VatBreakdown";
import { CustomerWorkOrderPhotos } from "../components/WorkOrderPhotos";
import { CustomerHandover } from "../components/CustomerHandover";
import { useI18n } from "../i18n";
import type { CustomerPaymentStage, PublicEstimate } from "../types";
import { formatCurrency, formatDate, formatDateOnly } from "../utils";

type EstimateDecision = "approved" | "rejected";

export function EstimateApprovalPage() {
  const { language, t } = useI18n();
  const { estimateId = "" } = useParams();
  const [searchParams] = useSearchParams();
  const token = new URLSearchParams(window.location.hash.slice(1)).get("token")
    ?? searchParams.get("token");
  const [estimate, setEstimate] = useState<PublicEstimate | null>(null);
  const [note, setNote] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [pendingDecision, setPendingDecision] = useState<EstimateDecision | null>(null);
  const [decisionSaved, setDecisionSaved] = useState(false);
  const decisionConfirmation = useRef<HTMLElement>(null);
  const decisionResult = useRef<HTMLDivElement>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [refreshError, setRefreshError] = useState("");
  const [photoVersion, setPhotoVersion] = useState(0);

  useEffect(() => {
    let active = true;
    if (!estimateId) {
      setError(t("publicEstimate.invalid"));
      setEstimate(null);
      setLoading(false);
      return;
    }
    void api.publicEstimateDetails(estimateId, token)
      .then((data) => { if (active) setEstimate(data); })
      .catch((requestError) => {
        if (!active) return;
        setEstimate(null);
        setError(requestError instanceof Error ? requestError.message : t("publicEstimate.invalid"));
      })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [estimateId, t, token]);

  useEffect(() => {
    if (decisionSaved) decisionResult.current?.focus();
  }, [decisionSaved]);

  useEffect(() => {
    if (pendingDecision) decisionConfirmation.current?.focus();
  }, [pendingDecision]);

  async function refresh() {
    setRefreshing(true);
    setRefreshError("");
    setError("");
    try {
      setEstimate(await api.publicEstimateDetails(estimateId, token));
      setPhotoVersion((current) => current + 1);
    } catch (requestError) {
      if (requestError instanceof ApiError && [404, 410].includes(requestError.status)) {
        setEstimate(null);
        setError(t("publicEstimate.invalid"));
      } else {
        setRefreshError(t("tracking.refreshError"));
      }
    } finally {
      setRefreshing(false);
    }
  }

  async function decide(decision: EstimateDecision) {
    setSubmitting(true);
    setError("");
    try {
      const updated = await api.publicEstimateDecision(estimateId, token, decision, note.trim() || null);
      setEstimate(updated);
      setPendingDecision(null);
      if (!token) setDecisionSaved(true);
      if (token && testCardPaymentsEnabled && decision === "approved" && updated.deposit_state === "awaiting_payment") {
        await pay("deposit");
      }
    } catch (requestError) {
      if (!token && requestError instanceof ApiError && [401, 404, 409, 410].includes(requestError.status)) {
        await refresh();
      }
      setError(requestError instanceof Error ? requestError.message : t("publicEstimate.decisionError"));
    } finally {
      setSubmitting(false);
    }
  }

  async function pay(stage: CustomerPaymentStage) {
    setSubmitting(true);
    setError("");
    try {
      const result = await api.startCustomerPayment(estimateId, token, stage);
      window.location.assign(result.redirect_url);
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : t("card.startError"));
      setSubmitting(false);
    }
  }

  async function decideExtra(extraId: string, decision: "approved" | "rejected") {
    setSubmitting(true);
    setError("");
    try {
      setEstimate(await api.decideEstimateExtra(estimateId, extraId, token, decision));
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : t("extra.error"));
    } finally {
      setSubmitting(false);
    }
  }

  if (loading) return <div className="public-estimate-page"><div className="public-estimate-loading"><LoaderCircle className="spin" size={30} /><strong>{t("publicEstimate.loading")}</strong></div></div>;

  if (error && !estimate) return <div className="public-estimate-page"><div className="public-estimate-error"><XCircle size={42} /><h2>{t("publicEstimate.unavailable")}</h2><p>{error}</p></div></div>;

  if (!estimate) return null;
  const decided = ["approved", "rejected", "converted"].includes(estimate.status);
  const serviceStatus = estimate.service_progress?.status;
  const actionable = estimate.status === "sent" && serviceStatus !== "cancelled" && (token !== null || serviceStatus !== "delivered");
  const paymentStage = estimate.deposit_state === "awaiting_payment" ? "deposit"
    : estimate.balance_payment_available ? "balance" : null;

  return <div className="public-estimate-page">
    <div className="public-estimate-shell">
      <header className="public-estimate-header"><span className="brand-mark"><Wrench size={21} /></span><div><strong>{estimate.workshop_name}</strong><small>{t("tracking.header")}</small></div><span className="public-security"><ShieldCheck size={16} /> {t(token ? "publicEstimate.privateLink" : "publicEstimate.customerAccount")}</span></header>

      <main className="public-estimate-content">
        {decided && <div className={`decision-banner decision-${estimate.status}`} ref={decisionResult} tabIndex={-1} role="status">
          {estimate.status === "rejected" ? <XCircle size={24} /> : <CheckCircle2 size={24} />}
          <span><strong>{t(`publicEstimate.result.${estimate.status}`)}</strong><small>{estimate.status === "converted" ? t("publicEstimate.convertedHelp") : t("publicEstimate.decisionRecorded")}</small></span>
        </div>}
        {estimate.status === "expired" && <div className="decision-banner decision-expired"><Clock3 size={24} /><span><strong>{t("publicEstimate.result.expired")}</strong><small>{t("publicEstimate.expiredHelp")}</small></span></div>}
        {estimate.status === "cancelled" && <div className="decision-banner decision-rejected"><XCircle size={24} /><strong>{t("estimate.status.cancelled")}</strong></div>}

        <section className="public-estimate-title"><div><span className="section-kicker">{estimate.estimate_number}</span><h1>{t("publicEstimate.title")}</h1><p>{estimate.vehicle_code} · {estimate.vehicle_description}</p></div><div className="public-total"><small>{t("publicEstimate.total")}</small><strong>{formatCurrency(estimate.total_amount, language)}</strong><span>{t("publicEstimate.taxIncluded")}</span></div></section>

        {estimate.service_progress && <PublicServiceProgress progress={estimate.service_progress} busy={refreshing || submitting} refreshing={refreshing} onRefresh={() => void refresh()} />}
        {refreshError && <p className="card-form-error" role="alert">{refreshError}</p>}

        <section className="public-estimate-context"><span><FileCheck2 size={16} /><span><small>{t("publicEstimate.reportedIssue")}</small><strong>{estimate.complaint}</strong></span></span><span><Clock3 size={16} /><span><small>{t("publicEstimate.validUntil")}</small><strong>{formatDateOnly(estimate.valid_until, language)}</strong></span></span></section>

        <section className="public-estimate-lines"><div className="public-line public-line-head"><span>{t("publicEstimate.service")}</span><span>{t("publicEstimate.quantity")}</span><span>{t("publicEstimate.unitPrice")}</span><span>{t("publicEstimate.amount")}</span></div>{estimate.line_items.map((item) => <div className="public-line" key={item.id}><span><strong>{item.description}</strong><small>{t(`finance.${item.item_type}`)} · {t("finance.vatAtRate", { rate: Number(item.tax_rate ?? estimate.tax_rate) })}</small></span><span>{item.quantity}</span><span>{formatCurrency(item.unit_price, language)}</span><strong>{formatCurrency(item.line_total, language)}</strong></div>)}</section>

        <section className="public-estimate-totals"><span>{t("finance.subtotal")}<strong>{formatCurrency(estimate.subtotal, language)}</strong></span>{Number(estimate.discount_amount) > 0 && <span>{t("finance.discount")}<strong>-{formatCurrency(estimate.discount_amount, language)}</strong></span>}<VatBreakdown groups={estimate.tax_breakdown} /><span className="public-grand-total">{t("publicEstimate.total")}<strong>{formatCurrency(estimate.total_amount, language)}</strong></span></section>

        {estimate.notes && <section className="public-estimate-note"><strong>{t("publicEstimate.workshopNote")}</strong><p>{estimate.notes}</p></section>}
        {estimate.response_note && <section className="public-estimate-note response"><strong>{t("publicEstimate.yourNote")}</strong><p>{estimate.response_note}</p></section>}

        <div id="estimate-extras" tabIndex={-1}><EstimateExtrasList extras={estimate.extras} refund={estimate.refund} defaultTaxRate={estimate.tax_rate} renderAction={(item) => (
          <div className="public-decision-actions">
            <button className="reject-button" disabled={refreshing || submitting} onClick={() => void decideExtra(item.id, "rejected")}>{t("extra.reject")}</button>
            <button className="approve-button" disabled={refreshing || submitting} onClick={() => void decideExtra(item.id, "approved")}>{t("extra.approve")}</button>
          </div>
        )} /></div>
        {estimate.revised_total !== estimate.total_amount && <div className="public-estimate-totals">
          <VatBreakdown groups={estimate.revised_tax_breakdown} />
          <span className="public-grand-total">{t("extra.revisedTotal")}<strong>{formatCurrency(estimate.revised_total, language)}</strong></span>
        </div>}

        {actionable && <section className="public-decision" id="estimate-decision" tabIndex={-1}>
          <div><h3>{t("publicEstimate.decisionTitle")}</h3><p>{t("publicEstimate.decisionHelp")}</p></div>
          <label>{t("publicEstimate.optionalNote")}<textarea rows={3} maxLength={1000} value={note} onChange={(event) => setNote(event.target.value)} placeholder={t("publicEstimate.notePlaceholder")} /></label>
          {!token && pendingDecision ? <>
            <strong ref={decisionConfirmation} tabIndex={-1}>{t(pendingDecision === "approved" ? "publicEstimate.confirmApprove" : "publicEstimate.confirmReject")}</strong>
            <div className="public-decision-actions">
              <button type="button" className="ghost-button" disabled={refreshing || submitting} onClick={() => {
                setPendingDecision(null);
                setError("");
                document.getElementById("estimate-decision")?.focus();
              }}>{t("common.cancel")}</button>
              <button type="button" className={pendingDecision === "approved" ? "approve-button" : "reject-button"} disabled={refreshing || submitting}
                onClick={() => void decide(pendingDecision)}>{t(submitting ? "common.saving" : "publicEstimate.sendDecision")}</button>
            </div>
          </> : <div className="public-decision-actions">
            <button type="button" className="reject-button" disabled={refreshing || submitting}
              onClick={() => token ? void decide("rejected") : setPendingDecision("rejected")}><XCircle size={18} /> {t("publicEstimate.reject")}</button>
            <button type="button" className="approve-button" disabled={refreshing || submitting}
              onClick={() => token ? void decide("approved") : setPendingDecision("approved")}><CheckCircle2 size={18} /> {submitting ? t("common.saving") : t(token && testCardPaymentsEnabled && Number(estimate.deposit_required) > 0 ? "estimate.approveAndContinue" : "publicEstimate.approve")}</button>
          </div>}
          {error && <div className="card-form-error" role="alert">{error}</div>}
        </section>}

        {estimate.status !== "cancelled" && estimate.service_progress?.status !== "cancelled" && (Number(estimate.deposit_required) > 0 || estimate.status === "converted") && <section className="public-decision" id="estimate-payment" tabIndex={-1}>
          <h3>{t("estimate.paymentTitle")}</h3>
          {Number(estimate.deposit_required) > 0 && <div className="invoice-totals">
            <span>{t("estimate.depositRequired")}<strong>{formatCurrency(estimate.deposit_required, language)}</strong></span>
            <span>{t("estimate.depositPaid")}<strong>{formatCurrency(estimate.deposit_paid, language)}</strong></span>
          </div>}
          <div className="invoice-totals"><span>{t("finance.balance")}<strong>{formatCurrency(estimate.balance_due, language)}</strong></span></div>
          {Number(estimate.deposit_required) > 0 && <p>{t(`estimate.depositState.${estimate.deposit_state}`)}</p>}
          {estimate.deposit_state === "awaiting_payment" && estimate.deposit_due_at && <p>{t("estimate.depositDeadline", { date: formatDate(estimate.deposit_due_at, language) })}</p>}
          {testCardPaymentsEnabled && paymentStage && <>
            <div className="test-mode-banner"><ShieldCheck size={19} /><span>{t("estimate.testPaymentHelp")}</span></div>
            <button className="approve-button" disabled={refreshing || submitting} onClick={() => void pay(paymentStage)}>
              {submitting ? t("card.redirecting") : t(paymentStage === "deposit" ? "estimate.payDeposit" : "estimate.payBalance")}
            </button>
            {paymentStage === "deposit" && <p>{t("estimate.cashHelp")}</p>}
          </>}
          {!testCardPaymentsEnabled && (estimate.deposit_state === "awaiting_payment" || (estimate.status === "converted" && Number(estimate.balance_due) > 0)) && <p>{t("estimate.offlinePayment")}</p>}
          {estimate.status === "converted" && Number(estimate.balance_due) === 0 && <p>{t("estimate.paidInFull")}</p>}
          {estimate.extras.some((item) => item.status === "pending") ? <p>{t("extra.paymentHold")}</p>
            : testCardPaymentsEnabled && estimate.status === "converted" && Number(estimate.balance_due) > 0 && !paymentStage && <p>{t("estimate.balanceAfterRepair")}</p>}
        </section>}
        {!actionable && error && <div className="card-form-error" role="alert">{error}</div>}
        {estimate.handover && <CustomerHandover receipt={estimate.handover} resource="estimates"
          id={estimateId} token={token} />}
        <CustomerWorkOrderPhotos key={`${estimateId}:${token}:${photoVersion}`} id={estimateId} token={token} />
      </main>
    </div>
  </div>;
}
