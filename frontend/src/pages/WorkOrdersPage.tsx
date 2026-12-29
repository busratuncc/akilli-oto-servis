import { FormEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  CalendarDays,
  CheckCircle2,
  ChevronRight,
  ClipboardList,
  ClipboardCheck,
  Download,
  Plus,
  Search,
  ShieldCheck,
  UserRoundCog,
  Wrench,
} from "lucide-react";
import { Link, useSearchParams } from "react-router-dom";

import { api, ApiError } from "../api";
import { canOpenPage } from "../access";
import { CustomerProgressEditor } from "../components/CustomerProgress";
import { DeliveryEstimateInput } from "../components/DeliveryEstimateInput";
import { RepeatFaultPanel, RepeatFaultPreview } from "../components/RepeatFaultPanel";
import { RepairWarrantyEditor } from "../components/RepairWarranty";
import { StatusBadge } from "../components/StatusBadge";
import { parseDtcInput, WorkOrderComparison } from "../components/WorkOrderComparison";
import { WorkOrderPhotos } from "../components/WorkOrderPhotos";
import { WorkOrderProfit } from "../components/WorkOrderProfit";
import { WorkOrderReviewPanel } from "../components/WorkOrderReviewPanel";
import { WorkOrderReservedParts } from "../components/WorkOrderReservedParts";
import { CreationPage, useCreationPage } from "../components/CreationPage";
import { WorkOrderPartOrders } from "../components/WorkOrderPartOrders";
import { WorkOrderPartNotificationHistory } from "../components/WorkOrderPartNotificationHistory";
import { WorkOrderCustomerPhoneEditor } from "../components/WorkOrderCustomerPhoneEditor";
import { WorkOrderCustomerEmailEditor } from "../components/WorkOrderCustomerEmailEditor";
import { WorkOrderCustomerNotifications } from "../components/WorkOrderCustomerNotifications";
import { normalizeCustomerPhone } from "../customerPhone";
import { parseDeliveryMinutes } from "../deliverySuggestion";
import { useI18n } from "../i18n";
import type { Technician, Vehicle, WorkOrder, WorkOrderReviewFields, WorkOrderStatus, WorkshopRole } from "../types";
import { formatDate, formatNumber, orderCode, WORK_ORDER_STATUSES } from "../utils";
import { createWorkOrderDraft, emptyWorkOrderForm, readWorkOrderDraft, type LocalWorkOrderDraft, type WorkOrderForm } from "../workOrderDraft";

export type IntakeDraft = {
  customer_complaint?: string;
  symptoms?: string;
  actions?: string;
  dtc_code?: string;
  voice_transcript?: string;
  mileage?: string;
  comparison: WorkOrderReviewFields;
};

type Props = {
  draftKey: string;
  role: WorkshopRole;
  vehicles: Vehicle[];
  orders: WorkOrder[];
  initialDraft: IntakeDraft | null;
  onDraftConsumed: () => void;
  onChanged: () => Promise<void>;
  notify: (message: string) => void;
  reportError: (message: string) => void;
};

export function WorkOrdersPage({
  draftKey,
  role,
  vehicles,
  orders,
  initialDraft,
  onDraftConsumed,
  onChanged,
  notify,
  reportError,
}: Props) {
  const { language, t } = useI18n();
  const [searchParams, setSearchParams] = useSearchParams();
  const requestedOrderId = searchParams.get("order");
  const creation = useCreationPage();
  const technical = role !== "advisor";
  const intake = role !== "mechanic";
  const permittedStatuses = WORK_ORDER_STATUSES.filter((value) =>
    (technical || !["repairing", "waiting_parts", "completed"].includes(value)) && (intake || value !== "cancelled")
  );
  const [localDraft, setLocalDraft] = useState(() => {
    try {
      return { draft: readWorkOrderDraft(draftKey), storageError: false };
    } catch {
      return { draft: null, storageError: true };
    }
  });
  const { draft, storageError } = localDraft;
  const draftRef = useRef(draft);
  const sendingRef = useRef(false);
  const form = draft?.form ?? emptyWorkOrderForm;
  const customerPhone = intake ? normalizeCustomerPhone(form.customer_phone) : null;
  const invalidCustomerPhone = intake && Boolean(form.customer_phone.trim()) && customerPhone === null;
  const sourceDraft = draft?.comparison;
  const [online, setOnline] = useState(() => navigator.onLine);
  const [sendInterrupted, setSendInterrupted] = useState(false);
  const [obdSelection, setObdSelection] = useState<{ vehicleId: string; code: string } | null>(null);
  const [obdResult, setObdResult] = useState<{ orders: WorkOrder[]; error: boolean } | null>(null);
  const [showForm, setShowForm] = useState(Boolean(draft) || (orders.length === 0 && !requestedOrderId));
  const [query, setQuery] = useState("");
  const [statusFilter, setStatusFilter] = useState<WorkOrderStatus | "all">("all");
  const [selectedId, setSelectedId] = useState<string | null>(orders[0]?.id ?? null);
  const [saving, setSaving] = useState(false);
  const [updatingId, setUpdatingId] = useState<string | null>(null);
  const [technicians, setTechnicians] = useState<Technician[]>([]);
  const [laborDraft, setLaborDraft] = useState({ estimated: "", actual: "" });

  const persistDraft = useCallback((next: LocalWorkOrderDraft | null, previousId?: string) => {
    try {
      if (next) localStorage.setItem(draftKey, JSON.stringify(next));
      else if (readWorkOrderDraft(draftKey)?.id === previousId) localStorage.removeItem(draftKey);
      draftRef.current = next;
      setLocalDraft({ draft: next, storageError: false });
      return true;
    } catch {
      draftRef.current = next;
      setLocalDraft({ draft: next, storageError: true });
      return false;
    }
  }, [draftKey]);

  useEffect(() => {
    const update = () => setOnline(navigator.onLine);
    window.addEventListener("online", update);
    window.addEventListener("offline", update);
    return () => {
      window.removeEventListener("online", update);
      window.removeEventListener("offline", update);
    };
  }, []);

  useEffect(() => {
    api.listTechnicians()
      .then(setTechnicians)
      .catch((error) => reportError(error instanceof Error ? error.message : t("technicians.loadError")));
  }, [reportError, t]);

  useEffect(() => {
    if (!initialDraft) return;
    if (draftRef.current) {
      reportError(t("orders.localDraftExists"));
    } else {
      const { comparison, ...values } = initialDraft;
      persistDraft(createWorkOrderDraft({ ...emptyWorkOrderForm, ...values }, comparison));
    }
    setShowForm(true);
    onDraftConsumed();
  }, [initialDraft, onDraftConsumed, persistDraft, reportError, t]);

  const vehicleMap = useMemo(() => new Map(vehicles.map((vehicle) => [vehicle.id, vehicle])), [vehicles]);
  const activeVehicles = vehicles.filter((vehicle) => !vehicle.archived_at);
  const planVehicleId = activeVehicles.some((vehicle) => vehicle.id === form.vehicle_id) ? form.vehicle_id : "";
  const canPlanDelivery = intake && form.status !== "completed" && form.status !== "cancelled";
  const plannedMinutes = canPlanDelivery ? parseDeliveryMinutes(form.planned_delivery_minutes) : null;
  const invalidPlannedMinutes = canPlanDelivery && Boolean(form.planned_delivery_minutes) && plannedMinutes === null;
  const selectedOrder = requestedOrderId
    ? orders.find((order) => order.id === requestedOrderId) ?? null
    : orders.find((order) => order.id === selectedId) ?? orders[0] ?? null;
  const historySelection = obdSelection?.vehicleId === selectedOrder?.vehicle_id ? obdSelection : null;
  const historyCode = historySelection?.code;
  const historyVehicleId = historySelection?.vehicleId;

  useEffect(() => {
    if (!historyVehicleId || !historyCode) return;
    let active = true;
    void api.getVehicleObdHistory(historyVehicleId, historyCode)
      .then((data) => { if (active) setObdResult({ orders: data, error: false }); })
      .catch(() => { if (active) setObdResult({ orders: [], error: true }); });
    return () => { active = false; };
  }, [historyVehicleId, historyCode, orders]);

  useEffect(() => {
    setLaborDraft({
      estimated: selectedOrder?.estimated_labor_hours ?? "",
      actual: selectedOrder?.actual_labor_hours ?? "",
    });
  }, [selectedOrder?.id, selectedOrder?.estimated_labor_hours, selectedOrder?.actual_labor_hours]);

  const technicianMap = useMemo(
    () => new Map(technicians.map((technician) => [technician.id, technician])),
    [technicians],
  );

  const filteredOrders = useMemo(() => {
    const normalized = query.trim().toLocaleLowerCase("tr-TR");
    return orders.filter((order) => {
      if (statusFilter !== "all" && order.status !== statusFilter) return false;
      if (!normalized) return true;
      const vehicle = vehicleMap.get(order.vehicle_id);
      return [
        orderCode(order.id),
        order.customer_complaint,
        order.diagnosis,
        vehicle?.anonymous_code,
        vehicle?.brand,
        vehicle?.model,
        ...order.dtc_codes.map((item) => item.code),
      ].filter(Boolean).some((value) => value!.toLocaleLowerCase("tr-TR").includes(normalized));
    });
  }, [orders, query, statusFilter, vehicleMap]);

  function selectOrder(id: string) {
    setSelectedId(id);
    if (requestedOrderId) setSearchParams({}, { replace: true });
  }

  function setForm(next: WorkOrderForm) {
    const current = draftRef.current;
    if (current?.submission) return;
    persistDraft(current ? { ...current, form: next } : createWorkOrderDraft(next));
  }

  function discardDraft() {
    const current = draftRef.current;
    if (!current || current.submission || !window.confirm(t("orders.confirmDiscardDraft"))) return;
    persistDraft(null, current.id);
    setShowForm(false);
  }

  async function sendDraft(current: LocalWorkOrderDraft) {
    if (sendingRef.current || !current.submission || !navigator.onLine) return;
    if (!persistDraft(current)) return;
    sendingRef.current = true;
    setSaving(true);
    setSendInterrupted(false);
    try {
      const created = await api.createWorkOrder(current.submission, AbortSignal.timeout(45_000));
      persistDraft(null, current.id);
      setShowForm(false);
      selectOrder(created.id);
      notify(t("orders.created", { code: orderCode(created.id) }));
      await onChanged();
    } catch (error) {
      if (error instanceof ApiError && [400, 403, 404, 422].includes(error.status)) {
        persistDraft({ ...current, submission: null });
        reportError(error.message);
      } else if (error instanceof ApiError && error.status === 409) {
        reportError(error.message);
        setSendInterrupted(true);
      } else {
        setSendInterrupted(true);
      }
    } finally {
      sendingRef.current = false;
      setSaving(false);
    }
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (sendingRef.current || draftRef.current?.submission) return;
    if (invalidCustomerPhone || invalidPlannedMinutes) return;
    const codes = parseDtcInput(form.dtc_code);
    const invalidCode = codes.find((code) => !/^[PBCU][0-3][0-9A-F]{3}$/.test(code));
    if (invalidCode) {
      reportError(t("orders.reviewInvalidCode", { code: invalidCode }));
      return;
    }
    const current = draftRef.current ?? createWorkOrderDraft(form);
    if (!navigator.onLine) {
      if (persistDraft(current)) setShowForm(false);
      return;
    }
    const pending = {
      ...current,
      submission: {
        client_request_id: current.id,
        vehicle_id: form.vehicle_id,
        customer_complaint: form.customer_complaint,
        ...(customerPhone && { customer_phone: customerPhone }),
        ...(intake && form.customer_email.trim() && { customer_email: form.customer_email.trim() }),
        mileage: form.mileage === "" ? null : Number(form.mileage),
        symptoms: form.symptoms || null,
        ...(technical && { diagnosis: form.diagnosis || null, actions: form.actions || null,
          result: form.result || null, approved_by_mechanic: form.approved_by_mechanic }),
        status: form.status,
        voice_transcript: form.voice_transcript || null,
        dtc_codes: codes.map((code) => ({ code })),
        ...(intake && { technician_id: form.technician_id || null }),
        estimated_labor_hours: form.estimated_labor_hours || null,
        ...(plannedMinutes !== null && { planned_delivery_minutes: plannedMinutes }),
      },
    };
    await sendDraft(pending);
  }

  async function updateOrder(id: string, payload: Record<string, unknown>, message: string) {
    setUpdatingId(id);
    try {
      await api.updateWorkOrder(id, payload);
      notify(message);
      await onChanged();
    } catch (error) {
      reportError(error instanceof Error ? error.message : t("orders.updateError"));
    } finally {
      setUpdatingId(null);
    }
  }

  if (creation.mode === "part-order" && creation.recordId) {
    const order = orders.find((item) => item.id === creation.recordId);
    return order ? <WorkOrderPartOrders key={order.id} orderId={order.id} canManage={intake}
      canCreate={intake && !order.delivered_at && !["completed", "cancelled"].includes(order.status)} onClose={creation.close} />
      : <CreationPage title={t("procurement.add")} onBack={creation.close}><p>{t("common.loading")}</p></CreationPage>;
  }

  return (
    <div className="page-stack">
      <section className="page-title-row">
        <div><span className="section-kicker">{t("orders.kicker")}</span><h2>{t("orders.title")}</h2><p>{t("orders.subtitle")}</p></div>
        <div className="order-heading-actions">
          {role === "owner" && <a className="ghost-button" href={api.workOrderReviewsCsvUrl}><Download size={17} /> {t("orders.reviewExport")}</a>}
          <button className="primary-button" disabled={saving} onClick={() => setShowForm((value) => !value)}><Plus size={18} /> {t(draft && !showForm ? "orders.resumeLocalDraft" : "orders.new")}</button>
        </div>
      </section>

      {showForm && (
        <section className="panel form-panel" aria-label={t("orders.create")}>
          <div className="panel-heading"><div><span className="section-kicker">{t("orders.intake")}</span><h3>{t("orders.create")}</h3></div></div>
          {storageError && <p className="inline-warning" role="alert">{t("orders.localDraftStorageError")}</p>}
          {draft && !storageError && <p className="panel-copy" role="status">{t(online ? "orders.localDraftSaved" : "orders.localDraftOffline")}</p>}
          {draft?.submission ? (
            <div className="local-order-draft">
              <p>{draft.form.customer_complaint}</p>
              <p className="panel-copy" role="status">{t(sendInterrupted ? "orders.localDraftInterrupted" : "orders.localDraftPending")}</p>
              <div className="form-actions">
                <button type="button" className="ghost-button" disabled={saving} onClick={() => setShowForm(false)}>{t("orders.closeLocalDraft")}</button>
                <button type="button" className="primary-button" disabled={!online || saving} onClick={() => void sendDraft(draft)}>
                  {t(saving ? "common.saving" : "orders.sendLocalDraft")}
                </button>
              </div>
            </div>
          ) : activeVehicles.length === 0 ? (
            <div className="inline-warning">{t("orders.needVehicle")}</div>
          ) : (
            <form className="form-grid order-form" onSubmit={submit}>
              <label>{t("orders.vehicle")}<select aria-label={t("orders.vehicle")} required value={activeVehicles.some((vehicle) => vehicle.id === form.vehicle_id) ? form.vehicle_id : ""} onChange={(event) => {
                const vehicleId = event.target.value;
                const changed = Boolean(form.vehicle_id && form.vehicle_id !== vehicleId);
                setForm({ ...form, vehicle_id: vehicleId, customer_phone: changed ? "" : form.customer_phone, customer_email: changed ? "" : form.customer_email });
              }}><option value="">{t("orders.selectVehicle")}</option>{activeVehicles.map((vehicle) => <option value={vehicle.id} key={vehicle.id}>{vehicle.anonymous_code} · {vehicle.brand} {vehicle.model}</option>)}</select></label>
              <label>{t("orders.initialStatus")}<select value={form.status} onChange={(event) => setForm({ ...form, status: event.target.value as WorkOrderStatus })}>{permittedStatuses.filter((status) => status !== "cancelled").map((status) => <option value={status} key={status}>{t(`status.${status}`)}</option>)}</select></label>
              {intake && <label>{t("orders.technician")}<select value={form.technician_id} onChange={(event) => setForm({ ...form, technician_id: event.target.value })}><option value="">{t("orders.noTechnician")}</option>{technicians.filter((item) => item.active).map((item) => <option value={item.id} key={item.id}>{item.full_name}{item.specialty ? ` · ${item.specialty}` : ""}</option>)}</select></label>}
              <label>{t("orders.estimatedHours")}<input type="number" min="0" max="10000" step="0.25" value={form.estimated_labor_hours} onChange={(event) => setForm({ ...form, estimated_labor_hours: event.target.value })} placeholder="2.5" /></label>
              <label>{t("orders.mileage")}<input type="number" min="0" max="5000000" value={form.mileage} onChange={(event) => setForm({ ...form, mileage: event.target.value })} /></label>
              {intake && <label>{t("orders.customerPhoneOptional")}
                <input type="tel" inputMode="tel" maxLength={40} placeholder="+90 5XX XXX XX XX" value={form.customer_phone}
                  aria-invalid={invalidCustomerPhone} onChange={(event) => setForm({ ...form, customer_phone: event.target.value })} />
                <small className={invalidCustomerPhone ? "field-error" : "field-help"}>
                  {t(invalidCustomerPhone ? "orders.customerPhoneInvalid" : "orders.customerPhoneHelp")}
                </small>
              </label>}
              {intake && <label>{t("orders.customerEmailOptional")}
                <input type="email" aria-label={t("orders.customerEmailOptional")} autoComplete="off" maxLength={254} value={form.customer_email}
                  onChange={(event) => setForm({ ...form, customer_email: event.target.value })} />
                <small className="field-help">{t("orders.customerEmailHelp")}</small>
              </label>}
              <label className="span-2">{t("orders.complaint")}<textarea required minLength={3} rows={3} value={form.customer_complaint} onChange={(event) => setForm({ ...form, customer_complaint: event.target.value })} placeholder={t("orders.complaintPlaceholder")} /></label>
              <label>{t("orders.symptoms")}<textarea rows={3} value={form.symptoms} onChange={(event) => setForm({ ...form, symptoms: event.target.value })} placeholder={t("orders.symptomsPlaceholder")} /></label>
              <label>{t("orders.dtc")}<input value={form.dtc_code} onChange={(event) => setForm({ ...form, dtc_code: event.target.value.toUpperCase() })} placeholder="P0299, P0401" /></label>
              <RepeatFaultPreview vehicleId={planVehicleId}
                dtcInput={form.dtc_code} mileage={form.mileage === "" ? null : Number(form.mileage)} />
              {canPlanDelivery && <DeliveryEstimateInput vehicleId={planVehicleId} complaint={form.customer_complaint}
                symptoms={form.symptoms} obd={form.dtc_code} online={online} value={form.planned_delivery_minutes}
                onChange={(value) => setForm({ ...form, planned_delivery_minutes: value })} />}
              {technical && <label>{t("orders.diagnosis")}<textarea rows={3} value={form.diagnosis} onChange={(event) => setForm({ ...form, diagnosis: event.target.value })} placeholder={t("orders.diagnosisPlaceholder")} /></label>}
              {technical && <label>{t("orders.actions")}<textarea rows={3} value={form.actions} onChange={(event) => setForm({ ...form, actions: event.target.value })} /></label>}
              {technical && <label className="span-2">{t("orders.result")}<textarea rows={2} value={form.result} onChange={(event) => setForm({ ...form, result: event.target.value })} /></label>}
              {sourceDraft && <div className="span-2"><WorkOrderComparison draft={sourceDraft} current={{
                mileage: form.mileage === "" ? null : Number(form.mileage),
                dtc_codes: parseDtcInput(form.dtc_code),
                symptoms: form.symptoms.trim() || null,
                diagnosis: form.diagnosis.trim() || null,
                actions: form.actions.trim() || null,
                result: form.result.trim() || null,
              }} /></div>}
              {technical && <label className="check-label span-2"><input type="checkbox" checked={form.approved_by_mechanic} onChange={(event) => setForm({ ...form, approved_by_mechanic: event.target.checked })} /><span><strong>{t("orders.approved")}</strong><small>{t("orders.approvedHelp")}</small></span></label>}
              <div className="form-actions span-2">
                {draft && <button type="button" className="ghost-button" onClick={discardDraft}>{t("orders.discardLocalDraft")}</button>}
                <button type="button" className="ghost-button" onClick={() => setShowForm(false)}>{t("orders.closeLocalDraft")}</button>
                <button type={online ? "submit" : "button"} className="primary-button"
                  disabled={saving || (online && (invalidCustomerPhone || invalidPlannedMinutes))}
                  onClick={online ? undefined : () => { if (draftRef.current && persistDraft(draftRef.current)) setShowForm(false); }}>
                  {t(online ? (draft ? "orders.sendLocalDraft" : "orders.submit") : "orders.queueLocalDraft")}
                </button>
              </div>
            </form>
          )}
        </section>
      )}

      <section className="orders-layout">
        <article className="panel order-list-panel">
          <div className="list-toolbar stacked-toolbar">
            <div><span className="section-kicker">{t("orders.records", { count: orders.length })}</span><h3>{t("orders.serviceOrders")}</h3></div>
            <div className="filter-row">
              <label className="search-input"><Search size={17} /><input value={query} onChange={(event) => setQuery(event.target.value)} placeholder={t("orders.search")} /></label>
              <select value={statusFilter} onChange={(event) => setStatusFilter(event.target.value as WorkOrderStatus | "all")}><option value="all">{t("orders.allStatuses")}</option>{WORK_ORDER_STATUSES.map((status) => <option value={status} key={status}>{t(`status.${status}`)}</option>)}</select>
            </div>
          </div>
          <div className="order-list">
            {filteredOrders.map((order) => {
              const vehicle = vehicleMap.get(order.vehicle_id);
              return (
                <button className={`order-row ${selectedOrder?.id === order.id ? "selected" : ""}`} key={order.id} onClick={() => selectOrder(order.id)}>
                  <span className="order-row-icon"><Wrench size={18} /></span>
                  <span className="order-row-copy"><strong>{vehicle ? `${vehicle.brand} ${vehicle.model}` : t("common.unknownVehicle")}</strong><small>{orderCode(order.id)} · {order.customer_complaint}</small>{order.technician_id && <small><UserRoundCog size={12} /> {technicianMap.get(order.technician_id)?.full_name}</small>}</span>
                  <StatusBadge status={order.status} />
                  <ChevronRight size={17} />
                </button>
              );
            })}
            {filteredOrders.length === 0 && <div className="empty-state"><ClipboardList size={30} /><p>{t("orders.noMatch")}</p></div>}
          </div>
        </article>

        <aside className="panel order-detail">
          {selectedOrder ? (() => {
            const vehicle = vehicleMap.get(selectedOrder.vehicle_id);
            return (
              <>
                <div className="detail-head"><div><span className="section-kicker">{orderCode(selectedOrder.id)}</span><h3>{vehicle ? `${vehicle.brand} ${vehicle.model}` : t("orders.vehicleRecord")}</h3></div><StatusBadge status={selectedOrder.status} /></div>
                <div className="detail-meta"><span><CalendarDays size={15} /> {formatDate(selectedOrder.created_at, language)}</span><span><ShieldCheck size={15} /> {selectedOrder.approved_by_mechanic ? t("orders.mechanicApproved") : t("orders.awaitingApproval")}</span></div>
                <div className="detail-block"><span>{t("orders.complaint")}</span><p>{selectedOrder.customer_complaint}</p></div>
                {intake && <WorkOrderCustomerPhoneEditor key={selectedOrder.id} orderId={selectedOrder.id} />}
                {intake && <WorkOrderCustomerEmailEditor key={`customer-email:${selectedOrder.id}`} orderId={selectedOrder.id} />}
                {intake && selectedOrder.delivery_delay_reason && <WorkOrderCustomerNotifications
                  key={`notifications:${selectedOrder.id}:${selectedOrder.delivery_plan_revision}`}
                  orderId={selectedOrder.id} planRevision={selectedOrder.delivery_plan_revision} />}
                {selectedOrder.mileage != null && <div className="detail-block"><span>{t("orders.mileage")}</span><p>{formatNumber(selectedOrder.mileage, language)} km</p></div>}
                {selectedOrder.symptoms && <div className="detail-block"><span>{t("orders.symptomsShort")}</span><p>{selectedOrder.symptoms}</p></div>}
                {selectedOrder.diagnosis && <div className="detail-block"><span>{t("orders.diagnosis")}</span><p>{selectedOrder.diagnosis}</p></div>}
                {selectedOrder.actions && <div className="detail-block"><span>{t("orders.actions")}</span><p>{selectedOrder.actions}</p></div>}
                {selectedOrder.result && <div className="detail-block"><span>{t("orders.resultShort")}</span><p>{selectedOrder.result}</p></div>}
                <div className="detail-block">
                  <span>{t("orders.dtc")}</span>
                  <div className="dtc-list">{selectedOrder.dtc_codes.map((item) => <button type="button" className="dtc-chip dtc-history-trigger" aria-expanded={historyCode === item.code} aria-controls="obd-history" title={item.description ?? undefined} key={item.id} onClick={() => {
                    setObdResult(null);
                    setObdSelection(historyCode === item.code ? null : { vehicleId: selectedOrder.vehicle_id, code: item.code });
                  }}>{item.code}</button>)}{selectedOrder.dtc_codes.length === 0 && <span className="muted-text">{t("orders.noDtc")}</span>}</div>
                </div>
                <div id="obd-history">
                  {historyCode && <section className="obd-history-panel" aria-label={t("orders.obdHistory", { code: historyCode })}>
                    <h4>{t("orders.obdHistory", { code: historyCode })}</h4>
                    <p className="muted-text">{vehicle ? `${vehicle.anonymous_code} · ${vehicle.brand} ${vehicle.model}` : ""}</p>
                    {!obdResult && <p role="status">{t("common.loading")}</p>}
                    {obdResult?.error && <p role="alert">{t("orders.obdHistoryError")}</p>}
                    {obdResult && !obdResult.error && (obdResult.orders.length === 0
                      ? <p>{t("orders.obdHistoryEmpty")}</p>
                      : <ul>{obdResult.orders.map((entry) => (
                        <li key={entry.id}>
                          <button className="ghost-button" type="button" onClick={() => selectOrder(entry.id)}>{orderCode(entry.id)}</button>
                          <small>{formatDate(entry.created_at, language)} · {t(`status.${entry.status}`)}</small>
                          <p>{entry.customer_complaint}</p>
                          {entry.diagnosis && <p><strong>{t("orders.diagnosis")}</strong> · {entry.diagnosis}</p>}
                          {entry.actions && <p><strong>{t("orders.actions")}</strong> · {entry.actions}</p>}
                          {entry.result && <p><strong>{t("orders.resultShort")}</strong> · {entry.result}</p>}
                        </li>
                      ))}</ul>)}
                  </section>}
                </div>
                <WorkOrderReservedParts key={`reservations:${selectedOrder.id}:${selectedOrder.updated_at}`}
                  orderId={selectedOrder.id} canOpenStock={canOpenPage(role, "/inventory")} />
                {role === "owner" && <WorkOrderProfit key={selectedOrder.id} orderId={selectedOrder.id} notify={notify} />}
                <WorkOrderPartOrders key={`part-orders:${selectedOrder.id}:${role}`} orderId={selectedOrder.id}
                  canManage={intake} canCreate={intake && !selectedOrder.delivered_at && !["completed", "cancelled"].includes(selectedOrder.status)}
                  onReceipt={onChanged}
                  onOpen={creation.separate ? () => creation.open("part-order", { record: selectedOrder.id }) : undefined} />
                <WorkOrderPartNotificationHistory key={`${selectedOrder.id}:${selectedOrder.updated_at}`} orderId={selectedOrder.id} />
                <RepeatFaultPanel key={`repeat-fault:${selectedOrder.id}:${selectedOrder.updated_at}`} order={selectedOrder} orders={orders} readOnly={!technical} />
                {selectedOrder.status === "completed" && <RepairWarrantyEditor
                  key={selectedOrder.id} orderId={selectedOrder.id} canManage={intake} />}
                <WorkOrderPhotos key={`${selectedOrder.id}:${role}`} orderId={selectedOrder.id} role={role} />
                <WorkOrderReviewPanel readOnly={!technical} key={`review:${selectedOrder.id}:${selectedOrder.updated_at}`} order={selectedOrder} onSaved={async () => {
                  notify(t("orders.reviewSaved"));
                  await onChanged();
                }} />
                <label className="detail-control">{t("orders.technician")}<select disabled={!intake || updatingId === selectedOrder.id} value={selectedOrder.technician_id ?? ""} onChange={(event) => void updateOrder(selectedOrder.id, { technician_id: event.target.value || null }, t("orders.assignmentUpdated"))}><option value="">{t("orders.noTechnician")}</option>{technicians.filter((item) => item.active || item.id === selectedOrder.technician_id).map((item) => <option value={item.id} key={item.id}>{item.full_name}{item.specialty ? ` · ${item.specialty}` : ""}</option>)}</select></label>
                <div className="labor-controls">
                  <label>{t("orders.estimatedHours")}<input type="number" min="0" max="10000" step="0.25" value={laborDraft.estimated} onChange={(event) => setLaborDraft({ ...laborDraft, estimated: event.target.value })} /></label>
                  <label>{t("orders.actualHours")}<input disabled={!technical} type="number" min="0" max="10000" step="0.25" value={laborDraft.actual} onChange={(event) => setLaborDraft({ ...laborDraft, actual: event.target.value })} /></label>
                  <button className="ghost-button" disabled={updatingId === selectedOrder.id} onClick={() => void updateOrder(selectedOrder.id, { estimated_labor_hours: laborDraft.estimated || null, ...(technical && { actual_labor_hours: laborDraft.actual || null }) }, t("orders.laborSaved"))}>{t("orders.saveLabor")}</button>
                </div>
                <label className="detail-control">{t("orders.status")}<select disabled={updatingId === selectedOrder.id || Boolean(selectedOrder.delivered_at) || !permittedStatuses.includes(selectedOrder.status)} value={selectedOrder.status} onChange={(event) => void updateOrder(selectedOrder.id, { status: event.target.value }, t("orders.statusUpdated"))}>{WORK_ORDER_STATUSES.filter((status) => status === selectedOrder.status || permittedStatuses.includes(status)).map((status) => <option value={status} key={status}>{t(`status.${status}`)}</option>)}</select></label>
                {selectedOrder.delivered_at && <div className="quality-note">
                  <CheckCircle2 size={17} /> {t("orders.delivered")} · {formatDate(selectedOrder.delivered_at, language, "Europe/Istanbul")}
                  {selectedOrder.delivered_by_name && ` · ${selectedOrder.delivered_by_name}`}
                </div>}
                {selectedOrder.status === "completed" && intake && <Link className="secondary-button full-button"
                  to={`/work-orders/${selectedOrder.id}/handover`}>{t("handover.open")}</Link>}
                {intake && <CustomerProgressEditor key={selectedOrder.id} order={selectedOrder} onReload={onChanged} onSaved={async () => {
                  await onChanged();
                  notify(t("tracking.saved"));
                }} />}
                <Link className="ghost-button full-button" to={`/inspections?workOrder=${selectedOrder.id}`}><ClipboardCheck size={17} /> {t("orders.openInspection")}</Link>
                {technical && !selectedOrder.approved_by_mechanic && <button className="secondary-button full-button" disabled={updatingId === selectedOrder.id} onClick={() => void updateOrder(selectedOrder.id, { approved_by_mechanic: true }, t("orders.approvalSet"))}><CheckCircle2 size={17} /> {t("orders.approve")}</button>}
              </>
            );
          })() : <div className="empty-state"><ClipboardList size={30} /><p>{t("orders.selectDetail")}</p></div>}
        </aside>
      </section>
    </div>
  );
}
