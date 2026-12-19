import { type FormEvent, useEffect, useState } from "react";
import { Link } from "react-router-dom";

import { CreationPage } from "./CreationPage";
import { api } from "../api";
import { useI18n } from "../i18n";
import type { InventoryPart, PartOrder } from "../types";
import { formatDate, formatDateOnly, formatNumber } from "../utils";

const emptyOrder = { part_id: "", supplier: "", expected_on: "", quantity: "1" };

export function WorkOrderPartOrders({ orderId, canManage, canCreate, onOpen, onClose }: {
  orderId: string;
  canManage: boolean;
  canCreate: boolean;
  onOpen?: () => void;
  onClose?: () => void;
}) {
  const { language, t } = useI18n();
  const [items, setItems] = useState<PartOrder[] | null>(null);
  const [parts, setParts] = useState<InventoryPart[]>([]);
  const [form, setForm] = useState(emptyOrder);
  const [showForm, setShowForm] = useState(false);
  const separate = Boolean(onClose);
  const [loadingParts, setLoadingParts] = useState(separate);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    void api.listPartOrders(orderId, controller.signal).then((data) => {
      if (!controller.signal.aborted) setItems(data);
    }).catch(() => {
      if (!controller.signal.aborted) setError(t("procurement.loadError"));
    });
    return () => controller.abort();
  }, [orderId, t]);

  useEffect(() => {
    if (!separate || !canCreate) return;
    let active = true;
    void api.listInventoryParts().then((data) => {
      if (active) setParts(data.filter((part) => part.active));
    }).catch(() => {
      if (active) setError(t("procurement.loadError"));
    }).finally(() => {
      if (active) setLoadingParts(false);
    });
    return () => { active = false; };
  }, [separate, canCreate, t]);

  function closeForm() {
    if (onClose) onClose();
    else setShowForm(false);
  }

  async function openForm() {
    setSaving(true);
    setError("");
    try {
      setParts((await api.listInventoryParts()).filter((part) => part.active));
      setShowForm(true);
    } catch {
      setError(t("procurement.loadError"));
    } finally {
      setSaving(false);
    }
  }

  async function create(event: FormEvent) {
    event.preventDefault();
    setSaving(true);
    setError("");
    try {
      const item = await api.createPartOrder(orderId, form);
      setItems((current) => [item, ...(current ?? [])]);
      setForm(emptyOrder);
      closeForm();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : t("procurement.saveError"));
    } finally {
      setSaving(false);
    }
  }

  async function update(item: PartOrder, status: "received" | "cancelled") {
    setSaving(true);
    setError("");
    try {
      const updated = await api.updatePartOrder(orderId, item.id, status);
      setItems((current) => current?.map((row) => row.id === item.id ? updated : row) ?? [updated]);
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : t("procurement.saveError"));
    } finally {
      setSaving(false);
    }
  }

  const orderForm = <form className="procurement-form" onSubmit={create}>
      <label><span id="procurement-part-label">{t("procurement.part")}</span><select aria-labelledby="procurement-part-label" required value={form.part_id} onChange={(event) => setForm({ ...form, part_id: event.target.value })}>
        <option value="">{t("common.select")}</option>
        {parts.map((part) => <option key={part.id} value={part.id}>{part.sku} · {part.name}</option>)}
      </select></label>
      <label>{t("procurement.supplier")}<input required minLength={2} maxLength={120} value={form.supplier} onChange={(event) => setForm({ ...form, supplier: event.target.value })} /></label>
      <label>{t("inventory.quantity")}<input required type="number" min="0.01" step="0.01" max="9999999999.99" value={form.quantity} onChange={(event) => setForm({ ...form, quantity: event.target.value })} /></label>
      <label>{t("procurement.expected")}<input required type="date" value={form.expected_on} onChange={(event) => setForm({ ...form, expected_on: event.target.value })} /></label>
      <div className="procurement-actions">
        <button type="button" className="ghost-button" disabled={saving} onClick={closeForm}>{t("common.cancel")}</button>
        <button className="primary-button" disabled={saving}>{t("procurement.save")}</button>
      </div>
    </form>;

  if (onClose) return <CreationPage title={t("procurement.add")} onBack={onClose} busy={saving}>
    <section className="panel form-panel">
      {!canCreate ? <p>{t("team.forbidden")}</p> : loadingParts ? <p>{t("common.loading")}</p> : orderForm}
      {error && <p className="card-form-error" role="alert">{error}</p>}
    </section>
  </CreationPage>;

  return <section className="work-order-part-orders" aria-labelledby="work-order-part-orders-title">
    <div className="procurement-heading"><h4 id="work-order-part-orders-title">{t("procurement.title")}</h4>
      {canCreate && !showForm && <button className="ghost-button" type="button" disabled={saving || items === null} onClick={onOpen ?? (() => void openForm())}>{t("procurement.add")}</button>}
    </div>
    {showForm && orderForm}
    {error && <p className="card-form-error" role="alert">{error}</p>}
    {items?.length === 0 && <p>{t("procurement.empty")}</p>}
    {items && items.length > 0 && <ul>{items.map((item) => <li key={item.id}>
      <div><strong>{canManage ? <Link to={`/inventory?part=${item.part_id}`}>{item.part_name}</Link> : item.part_name}</strong>
        <small>{item.sku} · {formatNumber(Number(item.quantity), language)} {t(`inventory.unit.${item.unit}`)} · {item.supplier}</small>
      </div>
      <div><strong>{t(`procurement.status.${item.status}`)}</strong>
        {item.status === "ordered" && <small>{t("procurement.expected")} · {formatDateOnly(item.expected_on, language)}</small>}
        {item.received_at && <small>{formatDate(item.received_at, language)}</small>}
      </div>
      {canManage && item.status === "ordered" && <div className="procurement-actions">
        <button type="button" className="secondary-button" disabled={saving} onClick={() => void update(item, "received")}>{t("procurement.receive")}</button>
        <button type="button" className="ghost-button" disabled={saving} onClick={() => void update(item, "cancelled")}>{t("procurement.cancel")}</button>
      </div>}
    </li>)}</ul>}
  </section>;
}
