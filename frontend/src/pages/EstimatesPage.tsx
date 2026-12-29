import { FormEvent, Fragment, useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowUpRight,
  CheckCircle2,
  ClipboardCopy,
  Clock3,
  FileCheck2,
  Link2,
  Plus,
  ReceiptText,
  RefreshCw,
  Send,
  ShieldCheck,
  Trash2,
  XCircle,
} from "lucide-react";
import { Link, useLocation, useNavigate, useSearchParams } from "react-router-dom";

import { CreationPage, useCreationPage } from "../components/CreationPage";
import { api } from "../api";
import { EstimateExtraControls } from "../components/EstimateExtras";
import { VatBreakdown } from "../components/VatBreakdown";
import { PdfDownloadButton } from "../components/PdfDownloadButton";
import { hasMobilePanel } from "../mobilePanel";
import { useI18n } from "../i18n";
import { invoicePreview } from "../invoiceCalculation";
import type { DepositMode, Estimate, InventoryPart, InvoiceItemType, ManualDepositMethod, ManualDepositPayload, Vehicle, WorkOrder } from "../types";
import { formatCurrency, formatDate, formatDateOnly, orderCode } from "../utils";

type DraftLine = {
  item_type: InvoiceItemType;
  inventory_part_id: string | null;
  description: string;
  quantity: string;
  unit_price: string;
  tax_rate: string;
};

type Props = {
  canCollect: boolean;
  vehicles: Vehicle[];
  orders: WorkOrder[];
  notify: (message: string) => void;
  reportError: (message: string) => void;
};

const emptyLine = (): DraftLine => ({
  item_type: "labor",
  inventory_part_id: null,
  description: "",
  quantity: "1",
  unit_price: "",
  tax_rate: "20",
});

function defaultValidUntil() {
  const date = new Date();
  date.setDate(date.getDate() + 7);
  return date.toISOString().slice(0, 10);
}

function estimatePaymentStatus(invoice: NonNullable<Estimate["invoice_summary"]>) {
  return invoice.status !== "cancelled" && Number(invoice.balance_due) === 0 ? "paid" : invoice.status;
}

function DepositForm({ amount, saving, onRecord }: {
  amount: string;
  saving: boolean;
  onRecord: (payload: ManualDepositPayload) => Promise<void>;
}) {
  const { language, t } = useI18n();
  const [method, setMethod] = useState<ManualDepositMethod>("cash");
  const [reference, setReference] = useState("");
  const [note, setNote] = useState("");
  const requiresReference = method === "bank_transfer";

  function submit(event: FormEvent) {
    event.preventDefault();
    if (saving || note.trim().length < 3 || (requiresReference && !reference.trim())) return;
    void onRecord({ amount, method, reference: reference.trim() || null, note: note.trim() });
  }

  return <form className="estimate-convert" onSubmit={submit}>
    <h4>{t("estimate.recordDeposit")} · {formatCurrency(amount, language)}</h4>
    <label>{t("finance.method")}<select value={method} onChange={(event) => setMethod(event.target.value as ManualDepositMethod)}>
      <option value="cash">{t("finance.method.cash")}</option>
      <option value="bank_transfer">{t("finance.method.bank_transfer")}</option>
      <option value="card_pos">{t("finance.method.card_pos")}</option>
    </select></label>
    <label>{t(requiresReference ? "estimate.transferReference" : "finance.reference")}<input
      value={reference} maxLength={120} required={requiresReference} onChange={(event) => setReference(event.target.value)} /></label>
    <label>{t("estimate.depositReceiptNote")}<input value={note} minLength={3} maxLength={1000} required onChange={(event) => setNote(event.target.value)} /></label>
    {requiresReference && <small>{t("estimate.verifyTransfer")}</small>}
    <button className="secondary-button" disabled={saving || note.trim().length < 3 || (requiresReference && !reference.trim())}>
      {saving ? t("common.saving") : t("estimate.recordDeposit")}
    </button>
  </form>;
}

export function EstimatesPage({ canCollect, vehicles, orders, notify, reportError }: Props) {
  const { language, t } = useI18n();
  const navigate = useNavigate();
  const navigationKey = useLocation().key;
  const creation = useCreationPage();
  const [searchParams, setSearchParams] = useSearchParams();
  const trackedOrderId = searchParams.get("workOrder");
  const linkedEstimateId = searchParams.get("estimate");
  const detailPanel = useRef<HTMLElement>(null);
  const [estimates, setEstimates] = useState<Estimate[]>([]);
  const [parts, setParts] = useState<InventoryPart[]>([]);
  const [selectedId, setSelectedId] = useState("");
  const [showForm, setShowForm] = useState(false);
  const [saving, setSaving] = useState(false);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [sharedEstimate, setSharedEstimate] = useState<{ id: string; url: string } | null>(null);
  const [dueDate, setDueDate] = useState("");
  const [workOrderId, setWorkOrderId] = useState(trackedOrderId ?? "");
  const [lines, setLines] = useState<DraftLine[]>([emptyLine()]);
  const [discount, setDiscount] = useState("0");
  const [validUntil, setValidUntil] = useState(defaultValidUntil);
  const [notes, setNotes] = useState("");
  const [depositMode, setDepositMode] = useState<DepositMode>("percent");
  const [depositValue, setDepositValue] = useState("20");

  const load = useCallback(async () => {
    try {
      const [estimateData, partData] = await Promise.all([
        api.listEstimates(),
        api.listInventoryParts(),
      ]);
      setEstimates(estimateData);
      setParts(partData.filter((part) => part.active));
      const matching = estimateData.filter((item) => !trackedOrderId || item.work_order_id === trackedOrderId);
      const active = trackedOrderId
        ? matching.find((item) => ["sent", "approved", "converted"].includes(item.status))
        : undefined;
      setSelectedId((current) => matching.some((item) => item.id === current)
        ? current : (active ?? matching[0])?.id ?? "");
    } catch (error) {
      reportError(error instanceof Error ? error.message : t("estimate.loadError"));
    } finally {
      setLoading(false);
    }
  }, [reportError, t, trackedOrderId]);

  useEffect(() => { void load(); }, [load, linkedEstimateId, navigationKey]);
  useEffect(() => {
    const reloadOnFocus = () => { void load(); };
    window.addEventListener("focus", reloadOnFocus);
    return () => window.removeEventListener("focus", reloadOnFocus);
  }, [load]);

  async function refreshEstimates() {
    setRefreshing(true);
    try {
      await load();
    } finally {
      setRefreshing(false);
    }
  }

  const vehicleMap = useMemo(() => new Map(vehicles.map((vehicle) => [vehicle.id, vehicle])), [vehicles]);
  const orderMap = useMemo(() => new Map(orders.map((order) => [order.id, order])), [orders]);
  const visibleEstimates = useMemo(
    () => trackedOrderId ? estimates.filter((item) => item.work_order_id === trackedOrderId) : estimates,
    [estimates, trackedOrderId],
  );
  const estimateAction: "extra" | "refund" | undefined = creation.mode === "extra" || creation.mode === "refund" ? creation.mode : undefined;
  const depositEstimateId = creation.mode === "deposit" ? creation.recordId : null;
  const actionEstimateId = estimateAction ? creation.recordId : null;
  const convertingEstimateId = creation.mode === "convert" ? creation.recordId : null;
  const activeEstimateId = depositEstimateId ?? actionEstimateId ?? convertingEstimateId ?? linkedEstimateId ?? selectedId;
  const selected = visibleEstimates.find((item) => item.id === activeEstimateId) ?? null;
  const displayLinkedEstimate = !loading && Boolean(linkedEstimateId && selected?.id === linkedEstimateId) && !creation.mode;
  useEffect(() => {
    if (!displayLinkedEstimate) return;
    detailPanel.current?.focus({ preventScroll: true });
    detailPanel.current?.scrollIntoView({ block: "nearest" });
  }, [displayLinkedEstimate, linkedEstimateId, navigationKey]);
  const selectedOrder = selected ? orderMap.get(selected.work_order_id) : undefined;
  const canConvert = selected?.status === "approved" && ["not_required", "paid"].includes(selected.deposit_state)
    && !selected.extras.some((item) => item.status === "pending");
  const invoice = selected?.invoice_summary;
  const paymentStatus = invoice && estimatePaymentStatus(invoice);
  const invoicePaid = paymentStatus === "paid";
  const PaymentIcon = invoicePaid ? CheckCircle2 : paymentStatus === "cancelled" ? XCircle : Clock3;
  const nextPaymentStep = selected && invoice && invoice.status !== "cancelled" && (
    selected.extras.some((item) => item.status === "pending") ? "extra.paymentHold"
      : selectedOrder?.delivered_at ? "orders.delivered"
      : invoicePaid && selectedOrder ? selectedOrder.status === "completed" ? "estimate.readyToDeliver" : "estimate.finishRepair"
      : selected.balance_payment_available ? "estimate.balanceReady"
      : selectedOrder && selectedOrder.status !== "completed" ? "estimate.balanceAfterRepair" : null
  );
  const shareLink = sharedEstimate?.id === selected?.id ? sharedEstimate?.url ?? "" : "";
  const canOpenCustomerPage = selected && ["sent", "approved", "converted"].includes(selected.status);
  const convertedOrders = useMemo(
    () => new Set(estimates.filter((item) => item.status === "converted").map((item) => item.work_order_id)),
    [estimates],
  );
  const availableOrders = orders.filter((order) => order.status !== "cancelled" && !convertedOrders.has(order.id)
    && (!trackedOrderId || order.id === trackedOrderId));
  const metrics = useMemo(() => ({
    draft: visibleEstimates.filter((item) => item.status === "draft").length,
    sent: visibleEstimates.filter((item) => item.status === "sent").length,
    approved: visibleEstimates.filter((item) => item.status === "approved" || item.status === "converted").length,
    rejected: visibleEstimates.filter((item) => item.status === "rejected").length,
  }), [visibleEstimates]);
  const preview = useMemo(() => invoicePreview(lines, discount), [lines, discount]);

  function selectEstimate(id: string) {
    setSelectedId(id);
    if (linkedEstimateId) {
      const query = new URLSearchParams(searchParams);
      query.delete("estimate");
      setSearchParams(query, { replace: true });
    }
  }

  function updateLine(index: number, field: keyof DraftLine, value: string | null) {
    setLines((current) => current.map((line, lineIndex) => lineIndex === index ? { ...line, [field]: value } : line));
  }

  function selectPart(index: number, partId: string) {
    const part = parts.find((item) => item.id === partId);
    setLines((current) => current.map((line, lineIndex) => lineIndex === index ? {
      ...line,
      inventory_part_id: part?.id ?? null,
      description: part?.name ?? line.description,
      unit_price: part?.sale_price ?? line.unit_price,
    } : line));
  }

  function closeForm() {
    if (creation.mode === "estimate") creation.close();
    else setShowForm(false);
  }

  async function createEstimate(event: FormEvent) {
    event.preventDefault();
    setSaving(true);
    try {
      const created = await api.createEstimate(workOrderId, {
        line_items: lines,
        discount_amount: discount || "0",
        notes: notes.trim() || null,
        valid_until: validUntil,
        deposit_mode: depositMode,
        deposit_value: depositMode === "full" ? "0" : depositValue,
      });
      closeForm();
      setWorkOrderId(trackedOrderId ?? "");
      setLines([emptyLine()]);
      setDiscount("0");
      setValidUntil(defaultValidUntil());
      setNotes("");
      setDepositMode("percent");
      setDepositValue("20");
      selectEstimate(created.id);
      notify(t("estimate.created", { number: created.estimate_number }));
      await load();
    } catch (error) {
      reportError(error instanceof Error ? error.message : t("estimate.createError"));
    } finally {
      setSaving(false);
    }
  }

  async function sendEstimate(id: string, customerTab?: Window | null) {
    setSaving(true);
    try {
      const result = await api.sendEstimate(id);
      setSharedEstimate({ id: result.estimate.id, url: result.approval_url });
      setEstimates((current) => current.map((item) => item.id === result.estimate.id ? result.estimate : item));
      if (customerTab === null) {
        const url = new URL(result.approval_url);
        window.location.assign(hasMobilePanel() ? `${url.pathname}${url.search}${url.hash}` : url.href);
      } else if (customerTab && !customerTab.closed) {
        customerTab.location.replace(result.approval_url);
      }
      notify(t("estimate.sent"));
    } catch (error) {
      customerTab?.close();
      reportError(error instanceof Error ? error.message : t("estimate.sendError"));
    } finally {
      setSaving(false);
    }
  }

  function openCustomerPage() {
    if (!selected || saving) return;
    // Open during the click so browsers allow navigation after the request.
    const customerTab = hasMobilePanel() ? null : window.open("about:blank", "_blank");
    if (customerTab) customerTab.opener = null;
    void sendEstimate(selected.id, customerTab);
  }

  async function copyLink() {
    try {
      await navigator.clipboard.writeText(shareLink);
      notify(t("estimate.linkCopied"));
    } catch {
      reportError(t("estimate.copyError"));
    }
  }

  async function convertToInvoice() {
    if (!selected) return;
    setSaving(true);
    try {
      const invoice = await api.convertEstimateToInvoice(selected.id, dueDate || null);
      notify(t("estimate.converted"));
      await load();
      navigate(`/finance?invoice=${invoice.id}`, { replace: Boolean(convertingEstimateId) });
    } catch (error) {
      reportError(error instanceof Error ? error.message : t("estimate.convertError"));
    } finally {
      setSaving(false);
    }
  }

  async function recordDeposit(payload: ManualDepositPayload) {
    if (!selected) return;
    setSaving(true);
    try {
      const updated = await api.recordDeposit(selected.id, payload);
      setEstimates((current) => current.map((item) => item.id === updated.id ? updated : item));
      if (depositEstimateId) creation.close();
      notify(t("finance.paymentSaved"));
    } catch (error) {
      reportError(error instanceof Error ? error.message : t("finance.paymentError"));
    } finally {
      setSaving(false);
    }
  }

  const estimateForm = <section className="panel form-panel"><div className="panel-heading"><div><span className="section-kicker">{t("estimate.formKicker")}</span><h3>{t("estimate.formTitle")}</h3></div><ShieldCheck size={22} /></div>
      <form className="invoice-form" onSubmit={createEstimate}>
        <div className="estimate-form-top"><label>{t("estimate.workOrder")}<select required value={workOrderId} onChange={(event) => setWorkOrderId(event.target.value)}><option value="">{t("common.select")}</option>{availableOrders.map((order) => { const vehicle = vehicleMap.get(order.vehicle_id); return <option value={order.id} key={order.id}>{orderCode(order.id)} · {vehicle?.anonymous_code ?? "—"} · {order.customer_complaint}</option>; })}</select></label><label>{t("estimate.validUntil")}<input required type="date" min={new Date().toISOString().slice(0, 10)} value={validUntil} onChange={(event) => setValidUntil(event.target.value)} /></label></div>
        <div className="invoice-lines"><div className="invoice-line-head"><strong>{t("estimate.items")}</strong><button type="button" className="ghost-button" onClick={() => setLines((current) => [...current, emptyLine()])}><Plus size={15} /> {t("estimate.addItem")}</button></div>{lines.map((line, index) => <div className="invoice-line" key={index}>
          <label>{t("finance.itemType")}<select value={line.item_type} onChange={(event) => { const type = event.target.value as InvoiceItemType; setLines((current) => current.map((item, i) => i === index ? { ...item, item_type: type, inventory_part_id: type === "part" ? item.inventory_part_id : null } : item)); }}><option value="labor">{t("finance.labor")}</option><option value="part">{t("finance.part")}</option><option value="other">{t("finance.other")}</option></select></label>
          <label>{t("finance.description")}{line.item_type === "part" && <select className="stock-part-select" value={line.inventory_part_id ?? ""} onChange={(event) => selectPart(index, event.target.value)}><option value="">{t("finance.manualPart")}</option>{parts.map((part) => <option value={part.id} key={part.id}>{part.sku} · {part.name} · {part.available_quantity}</option>)}</select>}<input required minLength={2} value={line.description} onChange={(event) => updateLine(index, "description", event.target.value)} /></label>
          <label>{t("finance.quantity")}<input required type="number" min="0.01" step="0.01" value={line.quantity} onChange={(event) => updateLine(index, "quantity", event.target.value)} /></label>
          <label>{t("finance.unitPrice")}<input required type="number" min="0" step="0.01" value={line.unit_price} onChange={(event) => updateLine(index, "unit_price", event.target.value)} /></label>
          <label>{t("finance.taxRate")}<input required type="number" min="0" max="100" step="0.01" value={line.tax_rate} onChange={(event) => updateLine(index, "tax_rate", event.target.value)} /></label>
          <strong className="line-total">{formatCurrency(preview.lineTotals[index], language)}</strong><button type="button" className="line-delete" aria-label={t("finance.removeItem")} disabled={lines.length === 1} onClick={() => setLines((current) => current.filter((_, i) => i !== index))}><Trash2 size={16} /></button>
        </div>)}</div>
        <div className="invoice-bottom-grid">
          <label>{t("finance.discount")}<input type="number" min="0" step="0.01" value={discount} onChange={(event) => setDiscount(event.target.value)} /></label>
          <label className="span-2">{t("estimate.notes")}<textarea rows={2} value={notes} onChange={(event) => setNotes(event.target.value)} /></label>
          <div className="invoice-preview"><span>{t("finance.subtotal")}<strong>{formatCurrency(preview.subtotal, language)}</strong></span><VatBreakdown groups={preview.taxBreakdown} /><span className="preview-total">{t("finance.total")}<strong>{formatCurrency(preview.total, language)}</strong></span></div>
        </div>
        <div className="estimate-form-top">
          <label>{t("estimate.depositMode")}
            <select value={depositMode} onChange={(event) => {
              const mode = event.target.value as DepositMode;
              setDepositMode(mode);
              setDepositValue(mode === "percent" ? "20" : "");
            }}>
              <option value="percent">{t("estimate.depositPercent")}</option>
              <option value="fixed">{t("estimate.depositFixed")}</option>
              <option value="full">{t("estimate.depositFull")}</option>
            </select>
          </label>
          {depositMode !== "full" && <label>{t(depositMode === "percent" ? "estimate.depositPercent" : "estimate.depositFixed")}
            <input required type="number" value={depositValue} min="0.01" step="0.01" max={depositMode === "percent" ? "100" : undefined} onChange={(event) => setDepositValue(event.target.value)} />
          </label>}
        </div>
        <div className="form-actions"><button type="button" className="ghost-button" onClick={closeForm}>{t("common.cancel")}</button><button className="primary-button" disabled={saving}>{saving ? t("common.saving") : t("estimate.create")}</button></div>
      </form>
    </section>;

  function openEstimateAction(form: "extra" | "refund") {
    if (selected) creation.open(form, { record: selected.id });
  }

  function updateEstimate(updated: Estimate) {
    setEstimates((current) => current.map((item) => item.id === updated.id ? updated : item));
  }

  const actionPage = creation.separate
    ? { form: estimateAction, open: openEstimateAction, close: creation.close } : undefined;

  const convertForm = <div className="estimate-convert"><div className="quality-note"><CheckCircle2 size={17} /> {t("estimate.approvedHelp")}</div><label>{t("finance.dueDate")}<input type="date" value={dueDate} onChange={(event) => setDueDate(event.target.value)} /></label><button className="primary-button full-button" disabled={saving} onClick={() => void convertToInvoice()}><ReceiptText size={16} /> {t("estimate.convert")}</button></div>;

  if (convertingEstimateId) {
    return <CreationPage title={t("estimate.convert")} onBack={creation.close} busy={saving}>
      <section className="panel form-panel">
        {canConvert ? <><p>{selected.estimate_number}</p>{convertForm}</>
          : <p>{t(loading ? "estimate.loading" : "estimate.select")}</p>}
      </section>
    </CreationPage>;
  }

  if (estimateAction && actionEstimateId && (estimateAction !== "refund" || canCollect)) {
    return <CreationPage title={t(estimateAction === "extra" ? "extra.add" : "extra.cancelRefund")} onBack={creation.close}>
      <section className="panel form-panel">
        {selected && (estimateAction === "extra" ? selected.can_request_extra : selected.can_refund_deposit)
          ? <><p>{selected.estimate_number}</p><EstimateExtraControls estimate={selected} parts={parts} canRefund={canCollect}
            busy={saving} onChange={updateEstimate} actionPage={actionPage} /></>
          : <p>{t(loading ? "estimate.loading" : "estimate.select")}</p>}
      </section>
    </CreationPage>;
  }

  if (depositEstimateId && canCollect) {
    return <CreationPage title={t("estimate.recordDeposit")} onBack={creation.close} busy={saving}>
      <section className="panel form-panel">
        {selected?.deposit_state === "awaiting_payment"
          ? <><p>{selected.estimate_number}</p><DepositForm amount={selected.deposit_required} saving={saving} onRecord={recordDeposit} /></>
          : <p>{t(loading ? "estimate.loading" : "estimate.select")}</p>}
      </section>
    </CreationPage>;
  }

  if (creation.mode === "estimate") {
    return <CreationPage title={t("estimate.new")} onBack={closeForm} busy={saving}>{estimateForm}</CreationPage>;
  }

  return <div className="page-stack estimate-page">
    <section className="page-title-row"><div><span className="section-kicker">{t("estimate.kicker")}</span><h2>{t("estimate.title")}</h2><p>{t("estimate.subtitle")}</p></div><button className="primary-button" onClick={() => creation.separate ? creation.open("estimate") : setShowForm((value) => !value)}><Plus size={17} /> {t("estimate.new")}</button></section>

    {trackedOrderId && <div className="filtered-estimates">
      <strong>{t("tracking.orderFilter", { code: orderCode(trackedOrderId) })}</strong>
      <Link to="/estimates" className="ghost-button">{t("tracking.allEstimates")}</Link>
    </div>}

    <section className="metric-grid estimate-metrics">
      <div className="metric-card"><span className="metric-icon blue"><ReceiptText size={21} /></span><div><strong>{metrics.draft}</strong><span>{t("estimate.metricDraft")}</span></div></div>
      <div className="metric-card"><span className="metric-icon orange"><Send size={21} /></span><div><strong>{metrics.sent}</strong><span>{t("estimate.metricSent")}</span></div></div>
      <div className="metric-card"><span className="metric-icon green"><CheckCircle2 size={21} /></span><div><strong>{metrics.approved}</strong><span>{t("estimate.metricApproved")}</span></div></div>
      <div className="metric-card"><span className="metric-icon purple"><XCircle size={21} /></span><div><strong>{metrics.rejected}</strong><span>{t("estimate.metricRejected")}</span></div></div>
    </section>

    {showForm && estimateForm}

    <section className="estimate-layout"><div className="panel"><div className="list-toolbar"><div><span className="section-kicker">{t("estimate.records", { count: visibleEstimates.length })}</span><h3>{t("estimate.listTitle")}</h3></div>
      <button type="button" className="icon-button" aria-label={t("estimate.refresh")} title={t("estimate.refresh")} disabled={loading || refreshing || saving}
        onClick={() => void refreshEstimates()}><RefreshCw size={17} className={refreshing ? "spin" : undefined} aria-hidden="true" /></button>
    </div>{loading ? <div className="empty-state"><p>{t("estimate.loading")}</p></div> : <div className="estimate-list">{visibleEstimates.map((item) => {
      const order = orderMap.get(item.work_order_id);
      const vehicle = order ? vehicleMap.get(order.vehicle_id) : null;
      const itemInvoice = item.invoice_summary;
      const itemPayment = itemInvoice && estimatePaymentStatus(itemInvoice);
      return <button className={`estimate-row ${selected?.id === item.id ? "selected" : ""}`} key={item.id} onClick={() => selectEstimate(item.id)}>
        <span className="estimate-row-icon"><FileCheck2 size={18} /></span>
        <span className="estimate-row-copy"><strong>{item.estimate_number}</strong><small>{vehicle?.anonymous_code ?? orderCode(item.work_order_id)} · {formatDateOnly(item.valid_until, language)}</small></span>
        <span className="estimate-row-total">
          <strong>{formatCurrency(itemInvoice?.total_amount ?? item.revised_total, language, item.currency)}</strong>
          {itemPayment ? <span className={`estimate-row-payment payment-${itemPayment}`}>
            {itemPayment === "paid" ? <CheckCircle2 size={13} aria-hidden="true" /> : <span className="estimate-status-dot" aria-hidden="true" />}
            {t(`finance.status.${itemPayment}`)}
          </span> : <span className={`estimate-status estimate-status-${item.status}`}>{t(`estimate.status.${item.status}`)}</span>}
        </span>
      </button>;
    })}{visibleEstimates.length === 0 && <div className="empty-state tall-empty"><FileCheck2 size={32} /><p>{t("estimate.empty")}</p><small>{t("estimate.emptyHelp")}</small></div>}</div>}</div>

      <aside className="panel estimate-detail" ref={detailPanel} tabIndex={-1} aria-label={selected?.estimate_number}>
      {!selected ? <div className="empty-state tall-empty"><FileCheck2 size={32} /><p>{t(linkedEstimateId ? (loading ? "estimate.loading" : "estimate.notFound") : "estimate.select")}</p></div> : <Fragment key={selected.id}>
        <div className="detail-head">
          <div><span className="section-kicker">{selected.estimate_number}</span><h3>{formatCurrency(invoice?.total_amount ?? selected.revised_total, language, selected.currency)}</h3></div>
          {invoice ? <span className="estimate-invoice-label"><ReceiptText size={15} aria-hidden="true" />{t(`estimate.status.${selected.status}`)}</span>
            : <span className={`estimate-status estimate-status-${selected.status}`}>{t(`estimate.status.${selected.status}`)}</span>}
        </div>
        {selected.responded_at && <section className="estimate-response" aria-label={t("estimate.customerDecision")}>
          <strong>{t("estimate.customerDecision")}</strong>
          <p>{["approved", "rejected"].includes(selected.status) && <>{t(`estimate.status.${selected.status}`)} · </>}
            <time dateTime={selected.responded_at}>{formatDate(selected.responded_at, language, "Europe/Istanbul")}</time>
          </p>
          {selected.response_note && <p><strong>{t("estimate.customerNote")}</strong><br />{selected.response_note}</p>}
        </section>}
        {invoice && <section className={`estimate-payment-summary payment-${paymentStatus}`} aria-label={t("estimate.paymentTitle")}>
          <div className="estimate-payment-heading">
            <span className="estimate-payment-icon"><PaymentIcon size={20} aria-hidden="true" /></span>
            <div><small>{t("estimate.paymentTitle")}</small>
              <strong>{t(invoicePaid ? "estimate.paymentComplete" : `finance.status.${paymentStatus}`)}</strong>
            </div>
          </div>
          <dl className="estimate-payment-figures">
            <div><dt>{t("finance.paid")}</dt><dd>{formatCurrency(invoice.paid_amount, language, selected.currency)}</dd></div>
            <div><dt>{t("finance.balance")}</dt><dd>{formatCurrency(invoice.balance_due, language, selected.currency)}</dd></div>
          </dl>
          <div className="estimate-payment-footer">
            {nextPaymentStep && <p>{t(nextPaymentStep)}</p>}
            <div className="estimate-payment-links">
              <Link to={`/work-orders?order=${selected.work_order_id}`}>{t("queue.openOrder")}<ArrowUpRight size={14} aria-hidden="true" /></Link>
              <Link to={`/finance?invoice=${selected.converted_invoice_id}`}>{t("estimate.viewInvoice")}<ArrowUpRight size={14} aria-hidden="true" /></Link>
            </div>
          </div>
        </section>}
        <div className="estimate-validity"><span>{t("estimate.version")} <strong>v{selected.version}</strong></span><span>{t("estimate.validUntil")} <strong>{formatDateOnly(selected.valid_until, language)}</strong></span></div>
        <div className="invoice-detail-lines">{selected.line_items.map((item) => <div key={item.id}>
          <span><strong>{item.description}</strong><small>{t(`finance.${item.item_type}`)} · {item.quantity} × {formatCurrency(item.unit_price, language)} · {t("finance.vatAtRate", { rate: Number(item.tax_rate ?? selected.tax_rate) })}</small></span>
          <strong>{formatCurrency(item.line_total, language)}</strong>
        </div>)}</div>
        <div className="invoice-totals"><span>{t("finance.subtotal")}<strong>{formatCurrency(selected.subtotal, language)}</strong></span><span>{t("finance.discount")}<strong>-{formatCurrency(selected.discount_amount, language)}</strong></span><VatBreakdown groups={selected.tax_breakdown} /><span>{t("finance.tax")}<strong>{formatCurrency(selected.tax_amount, language)}</strong></span></div>
        {canOpenCustomerPage && <div className="estimate-customer-action">
          {shareLink ? <a className="primary-link full-button" href={shareLink} target="_blank" rel="noopener noreferrer">
            <ArrowUpRight size={17} /> {t("estimate.openCustomerPage")}
          </a> : <button className="primary-button full-button" type="button" disabled={saving} onClick={openCustomerPage}>
            <ArrowUpRight size={17} /> {t("estimate.openCustomerPage")}
          </button>}
          {!shareLink && <small>{t("estimate.openCustomerPageHelp")}</small>}
        </div>}
        <PdfDownloadButton pdfPath={(language) => api.financialPdfPath("estimates", selected.id, language)} fullWidth />
        {selected.notes && <div className="estimate-note">{selected.notes}</div>}
        {shareLink && <div className="share-link-box"><span><Link2 size={16} /> {t("estimate.oneTimeLink")}</span><input readOnly value={shareLink} /><button className="secondary-button" onClick={() => void copyLink()}><ClipboardCopy size={16} /> {t("estimate.copy")}</button><small>{t("estimate.linkSecurity")}</small></div>}
        {["draft", "sent", "rejected", "expired"].includes(selected.status) && <button className="primary-button full-button" disabled={saving} onClick={() => void sendEstimate(selected.id)}><Send size={16} /> {selected.status === "sent" ? t("estimate.renewLink") : t("estimate.sendApproval")}</button>}
        {Number(selected.deposit_required) > 0 && <section className="estimate-convert">
          <div className="quality-note">{t(`estimate.depositState.${selected.deposit_state}`)}</div>
          <div className="invoice-totals">
            <span>{t("estimate.depositRequired")}<strong>{formatCurrency(selected.deposit_required, language)}</strong></span>
            <span>{t("estimate.depositPaid")}<strong>{formatCurrency(selected.deposit_paid, language)}</strong></span>
            <span>{t("finance.balance")}<strong>{formatCurrency(selected.balance_due, language)}</strong></span>
          </div>
          {selected.deposit_payment && <small>
            {t(`finance.method.${selected.deposit_payment.method}`)} · {formatDate(selected.deposit_payment.received_at, language)}
            {selected.deposit_payment.reference ? ` · ${selected.deposit_payment.reference}` : ""}
          </small>}
          {selected.deposit_state === "awaiting_payment" && selected.deposit_due_at && <small>{t("estimate.depositDeadline", { date: formatDate(selected.deposit_due_at, language) })}</small>}
        </section>}
        {canCollect && selected.deposit_state === "awaiting_payment" && (creation.separate
          ? <button className="secondary-button full-button" disabled={saving}
            onClick={() => creation.open("deposit", { record: selected.id })}>{t("estimate.recordDeposit")}</button>
          : <DepositForm amount={selected.deposit_required} saving={saving} onRecord={recordDeposit} />)}
        {["approved", "converted"].includes(selected.status) && <button className="secondary-button full-button" disabled={saving} onClick={() => void sendEstimate(selected.id)}><Link2 size={16} /> {t("estimate.renewCustomerLink")}</button>}
        {canConvert && (creation.separate
          ? <button className="primary-button full-button" disabled={saving} onClick={() => creation.open("convert", { record: selected.id })}>
            <ReceiptText size={16} /> {t("estimate.convert")}
          </button> : convertForm)}
        {selected.revised_total !== selected.total_amount && <div className="invoice-totals">
          <VatBreakdown groups={selected.revised_tax_breakdown} />
          <span>{t("extra.revisedTotal")}<strong>{formatCurrency(selected.revised_total, language)}</strong></span>
        </div>}
        <EstimateExtraControls estimate={selected} parts={parts} canRefund={canCollect} busy={saving}
          onChange={updateEstimate} actionPage={actionPage} />
      </Fragment>}</aside></section>
  </div>;
}
