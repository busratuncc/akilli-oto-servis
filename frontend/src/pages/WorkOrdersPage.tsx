import { FormEvent, useEffect, useMemo, useState } from "react";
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

import { api } from "../api";
import { canOpenPage } from "../access";
import { CustomerProgressEditor } from "../components/CustomerProgress";
import { RepeatFaultPanel, RepeatFaultPreview } from "../components/RepeatFaultPanel";
import { StatusBadge } from "../components/StatusBadge";
import { parseDtcInput, WorkOrderComparison } from "../components/WorkOrderComparison";
import { WorkOrderPhotos } from "../components/WorkOrderPhotos";
import { WorkOrderReviewPanel } from "../components/WorkOrderReviewPanel";
import { WorkOrderReservedParts } from "../components/WorkOrderReservedParts";
import { WorkOrderPartOrders } from "../components/WorkOrderPartOrders";
import { useI18n } from "../i18n";
import type { Technician, Vehicle, WorkOrder, WorkOrderReviewFields, WorkOrderStatus, WorkshopRole } from "../types";
import { formatDate, formatNumber, orderCode, WORK_ORDER_STATUSES } from "../utils";

export type IntakeDraft = {
  customer_complaint?: string;
  symptoms?: string;
  actions?: string;
  dtc_code?: string;
  voice_transcript?: string;
  mileage?: string;
  comparison: WorkOrderReviewFields;
};

const emptyOrder = {
  vehicle_id: "",
  customer_complaint: "",
  symptoms: "",
  diagnosis: "",
  actions: "",
  result: "",
  dtc_code: "",
  voice_transcript: "",
  mileage: "",
  status: "inspection" as WorkOrderStatus,
  approved_by_mechanic: false,
  technician_id: "",
  estimated_labor_hours: "",
};

type Props = {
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
  const technical = role !== "advisor";
  const intake = role !== "mechanic";
  const permittedStatuses = WORK_ORDER_STATUSES.filter((value) =>
    (technical || !["repairing", "waiting_parts", "completed"].includes(value)) && (intake || value !== "cancelled")
  );
  const [form, setForm] = useState(emptyOrder);
  const [sourceDraft, setSourceDraft] = useState<WorkOrderReviewFields | null>(null);
  const [obdSelection, setObdSelection] = useState<{ vehicleId: string; code: string } | null>(null);
  const [obdResult, setObdResult] = useState<{ orders: WorkOrder[]; error: boolean } | null>(null);
  const [showForm, setShowForm] = useState(orders.length === 0 && !requestedOrderId);
  const [query, setQuery] = useState("");
  const [statusFilter, setStatusFilter] = useState<WorkOrderStatus | "all">("all");
  const [selectedId, setSelectedId] = useState<string | null>(orders[0]?.id ?? null);
  const [saving, setSaving] = useState(false);
  const [updatingId, setUpdatingId] = useState<string | null>(null);
  const [technicians, setTechnicians] = useState<Technician[]>([]);
  const [laborDraft, setLaborDraft] = useState({ estimated: "", actual: "" });

  useEffect(() => {
    api.listTechnicians()
      .then(setTechnicians)
      .catch((error) => reportError(error instanceof Error ? error.message : t("technicians.loadError")));
  }, [reportError, t]);

  useEffect(() => {
    if (!initialDraft) return;
    const { comparison, ...values } = initialDraft;
    setForm({ ...emptyOrder, ...values });
    setSourceDraft(comparison);
    setShowForm(true);
    onDraftConsumed();
  }, [initialDraft, onDraftConsumed]);

  const vehicleMap = useMemo(() => new Map(vehicles.map((vehicle) => [vehicle.id, vehicle])), [vehicles]);
  const activeVehicles = vehicles.filter((vehicle) => !vehicle.archived_at);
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

  async function submit(event: FormEvent) {
    event.preventDefault();
    const codes = parseDtcInput(form.dtc_code);
    const invalidCode = codes.find((code) => !/^[PBCU][0-3][0-9A-F]{3}$/.test(code));
    if (invalidCode) {
      reportError(t("orders.reviewInvalidCode", { code: invalidCode }));
      return;
    }
    setSaving(true);
    try {
      const created = await api.createWorkOrder({
        vehicle_id: form.vehicle_id,
        customer_complaint: form.customer_complaint,
        mileage: form.mileage === "" ? null : Number(form.mileage),
        symptoms: form.symptoms || null,
        ...(technical && { diagnosis: form.diagnosis || null, actions: form.actions || null,
          result: form.result || null, approved_by_mechanic: form.approved_by_mechanic }),
        status: form.status,
        voice_transcript: form.voice_transcript || null,
        dtc_codes: codes.map((code) => ({ code })),
        ...(intake && { technician_id: form.technician_id || null }),
        estimated_labor_hours: form.estimated_labor_hours || null,
      });
      setForm(emptyOrder);
      setSourceDraft(null);
      setShowForm(false);
      selectOrder(created.id);
      notify(t("orders.created", { code: orderCode(created.id) }));
      await onChanged();
    } catch (error) {
      reportError(error instanceof Error ? error.message : t("orders.createError"));
    } finally {
      setSaving(false);
    }
  }

  async function deliver(id: string) {
    setUpdatingId(id);
    try {
      await api.deliverWorkOrder(id);
      notify(t("orders.delivered"));
      await onChanged();
    } catch (error) {
      reportError(error instanceof Error ? error.message : t("orders.deliveryError"));
    } finally {
      setUpdatingId(null);
    }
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

  return (
    <div className="page-stack">
      <section className="page-title-row">
        <div><span className="section-kicker">{t("orders.kicker")}</span><h2>{t("orders.title")}</h2><p>{t("orders.subtitle")}</p></div>
        <div className="order-heading-actions">
          {role === "owner" && <a className="ghost-button" href={api.workOrderReviewsCsvUrl}><Download size={17} /> {t("orders.reviewExport")}</a>}
          <button className="primary-button" onClick={() => setShowForm((value) => !value)}><Plus size={18} /> {t("orders.new")}</button>
        </div>
      </section>

      {showForm && (
        <section className="panel form-panel">
          <div className="panel-heading"><div><span className="section-kicker">{t("orders.intake")}</span><h3>{t("orders.create")}</h3></div></div>
          {activeVehicles.length === 0 ? (
            <div className="inline-warning">{t("orders.needVehicle")}</div>
          ) : (
            <form className="form-grid order-form" onSubmit={submit}>
              <label>{t("orders.vehicle")}<select required value={activeVehicles.some((vehicle) => vehicle.id === form.vehicle_id) ? form.vehicle_id : ""} onChange={(event) => setForm({ ...form, vehicle_id: event.target.value })}><option value="">{t("orders.selectVehicle")}</option>{activeVehicles.map((vehicle) => <option value={vehicle.id} key={vehicle.id}>{vehicle.anonymous_code} · {vehicle.brand} {vehicle.model}</option>)}</select></label>
              <label>{t("orders.initialStatus")}<select value={form.status} onChange={(event) => setForm({ ...form, status: event.target.value as WorkOrderStatus })}>{permittedStatuses.filter((status) => status !== "cancelled").map((status) => <option value={status} key={status}>{t(`status.${status}`)}</option>)}</select></label>
              {intake && <label>{t("orders.technician")}<select value={form.technician_id} onChange={(event) => setForm({ ...form, technician_id: event.target.value })}><option value="">{t("orders.noTechnician")}</option>{technicians.filter((item) => item.active).map((item) => <option value={item.id} key={item.id}>{item.full_name}{item.specialty ? ` · ${item.specialty}` : ""}</option>)}</select></label>}
              <label>{t("orders.estimatedHours")}<input type="number" min="0" max="10000" step="0.25" value={form.estimated_labor_hours} onChange={(event) => setForm({ ...form, estimated_labor_hours: event.target.value })} placeholder="2.5" /></label>
              <label>{t("orders.mileage")}<input type="number" min="0" max="5000000" value={form.mileage} onChange={(event) => setForm({ ...form, mileage: event.target.value })} /></label>
              <label className="span-2">{t("orders.complaint")}<textarea required minLength={3} rows={3} value={form.customer_complaint} onChange={(event) => setForm({ ...form, customer_complaint: event.target.value })} placeholder={t("orders.complaintPlaceholder")} /></label>
              <label>{t("orders.symptoms")}<textarea rows={3} value={form.symptoms} onChange={(event) => setForm({ ...form, symptoms: event.target.value })} placeholder={t("orders.symptomsPlaceholder")} /></label>
              <label>{t("orders.dtc")}<input value={form.dtc_code} onChange={(event) => setForm({ ...form, dtc_code: event.target.value.toUpperCase() })} placeholder="P0299, P0401" /></label>
              <RepeatFaultPreview vehicleId={activeVehicles.some((vehicle) => vehicle.id === form.vehicle_id) ? form.vehicle_id : ""}
                dtcInput={form.dtc_code} mileage={form.mileage === "" ? null : Number(form.mileage)} />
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
              <div className="form-actions span-2"><button type="button" className="ghost-button" onClick={() => { setForm(emptyOrder); setSourceDraft(null); setShowForm(false); }}>{t("common.cancel")}</button><button className="primary-button" disabled={saving}>{saving ? t("common.saving") : t("orders.submit")}</button></div>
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
                <WorkOrderPartOrders key={`part-orders:${selectedOrder.id}:${role}`} orderId={selectedOrder.id}
                  canManage={intake} canCreate={intake && !selectedOrder.delivered_at && !["completed", "cancelled"].includes(selectedOrder.status)} />
                <RepeatFaultPanel key={`repeat-fault:${selectedOrder.id}:${selectedOrder.updated_at}`} order={selectedOrder} orders={orders} readOnly={!technical} />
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
                {selectedOrder.status === "completed" && (selectedOrder.delivered_at
                  ? <div className="quality-note"><CheckCircle2 size={17} /> {t("orders.delivered")} · {formatDate(selectedOrder.delivered_at, language)}</div>
                  : intake && <div className="estimate-convert">
                      <small>{t("orders.deliveryHelp")}</small>
                      <button className="primary-button full-button" disabled={updatingId === selectedOrder.id} onClick={() => void deliver(selectedOrder.id)}>{t("orders.deliver")}</button>
                    </div>)}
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
