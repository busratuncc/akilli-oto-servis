import { FormEvent, useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  BriefcaseBusiness,
  Clock3,
  Gauge,
  Phone,
  Plus,
  Save,
  UserCheck,
  UserRoundCog,
  UsersRound,
} from "lucide-react";

import { CreationPage, useCreationPage } from "../components/CreationPage";
import { api } from "../api";
import { useI18n } from "../i18n";
import type { AuthUser, TeamMember, Technician, TechnicianSummary } from "../types";
import { formatNumber } from "../utils";

type Props = {
  readOnly: boolean;
  user: AuthUser;
  notify: (message: string) => void;
  reportError: (message: string) => void;
};

const emptyForm = {
  full_name: "",
  specialty: "",
  phone: "",
  weekly_capacity_hours: "40",
  color: "#3468D4",
};

export function TechniciansPage({ readOnly, user, notify, reportError }: Props) {
  const { language, t } = useI18n();
  const creation = useCreationPage();
  const [technicians, setTechnicians] = useState<Technician[]>([]);
  const [summary, setSummary] = useState<TechnicianSummary | null>(null);
  const [form, setForm] = useState(emptyForm);
  const [capacityDrafts, setCapacityDrafts] = useState<Record<string, string>>({});
  const [showForm, setShowForm] = useState(false);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [updatingId, setUpdatingId] = useState<string | null>(null);
  const [members, setMembers] = useState<TeamMember[] | null>(null);

  const load = useCallback(async () => {
    try {
      const [technicianData, summaryData] = await Promise.all([
        api.listTechnicians(),
        api.technicianSummary(),
      ]);
      setTechnicians(technicianData);
      setSummary(summaryData);
      setCapacityDrafts(Object.fromEntries(
        technicianData.map((item) => [item.id, String(Number(item.weekly_capacity_hours))]),
      ));
    } catch (error) {
      reportError(error instanceof Error ? error.message : t("technicians.loadError"));
    } finally {
      setLoading(false);
    }
  }, [reportError, t]);

  useEffect(() => { void load(); }, [load]);

  useEffect(() => {
    if (readOnly) return;
    let active = true;
    void api.teamMembers().then((rows) => {
      if (active) setMembers(rows.filter((member) => member.role === "mechanic"));
    }).catch(() => {
      if (active) reportError(t("partsReady.accountsError"));
    });
    return () => { active = false; };
  }, [readOnly, reportError, t]);

  const unassignedWork = useMemo(
    () => (summary?.unassigned_active_appointments ?? 0) + (summary?.unassigned_active_work_orders ?? 0),
    [summary],
  );

  function closeForm() {
    if (creation.mode === "technician") creation.close();
    else setShowForm(false);
  }

  async function createTechnician(event: FormEvent) {
    event.preventDefault();
    setSaving(true);
    try {
      await api.createTechnician({
        full_name: form.full_name.trim(),
        specialty: form.specialty.trim() || null,
        phone: form.phone.trim() || null,
        weekly_capacity_hours: form.weekly_capacity_hours,
        color: form.color,
      });
      setForm(emptyForm);
      closeForm();
      notify(t("technicians.created"));
      await load();
    } catch (error) {
      reportError(error instanceof Error ? error.message : t("technicians.createError"));
    } finally {
      setSaving(false);
    }
  }

  async function updateTechnician(id: string, payload: Parameters<typeof api.updateTechnician>[1], message: string) {
    setUpdatingId(id);
    try {
      await api.updateTechnician(id, payload);
      notify(message);
      await load();
    } catch (error) {
      reportError(error instanceof Error ? error.message : t("technicians.updateError"));
    } finally {
      setUpdatingId(null);
    }
  }

  if (loading) return <div className="loading-card">{t("technicians.loading")}</div>;

  const technicianForm = <form className="panel form-panel technician-form" onSubmit={createTechnician}>
        <div className="panel-heading"><div><span className="section-kicker">{t("technicians.newRecord")}</span><h3>{t("technicians.createTitle")}</h3></div><UserRoundCog size={23} /></div>
        <div className="form-grid">
          <label>{t("technicians.fullName")}<input required minLength={2} value={form.full_name} onChange={(event) => setForm({ ...form, full_name: event.target.value })} placeholder={t("technicians.namePlaceholder")} /></label>
          <label>{t("technicians.specialty")}<input value={form.specialty} onChange={(event) => setForm({ ...form, specialty: event.target.value })} placeholder={t("technicians.specialtyPlaceholder")} /></label>
          <label>{t("technicians.phone")}<input inputMode="tel" value={form.phone} onChange={(event) => setForm({ ...form, phone: event.target.value })} placeholder="+90 555 000 00 00" /></label>
          <label>{t("technicians.weeklyCapacity")}<input required type="number" min="1" max="168" step="0.5" value={form.weekly_capacity_hours} onChange={(event) => setForm({ ...form, weekly_capacity_hours: event.target.value })} /></label>
          <label>{t("technicians.color")}<input className="technician-color" type="color" value={form.color} onChange={(event) => setForm({ ...form, color: event.target.value })} /></label>
          <div className="form-actions span-2"><button type="button" className="ghost-button" onClick={closeForm}>{t("common.cancel")}</button><button className="primary-button" disabled={saving}>{saving ? t("common.saving") : t("technicians.save")}</button></div>
        </div>
      </form>;

  if (creation.mode === "technician" && !readOnly) {
    return <CreationPage title={t("technicians.add")} onBack={closeForm} busy={saving}>{technicianForm}</CreationPage>;
  }

  return (
    <div className="page-stack technicians-page">
      <div className="page-title-row">
        <div><span className="section-kicker">{t("technicians.kicker")}</span><h2>{t("technicians.title")}</h2><p>{t("technicians.subtitle")}</p></div>
        {!readOnly && <button className="primary-button" onClick={() => creation.separate ? creation.open("technician") : setShowForm((value) => !value)}><Plus size={18} /> {t("technicians.add")}</button>}
      </div>

      <section className="metric-grid technician-metrics">
        <div className="metric-card"><span className="metric-icon blue"><UsersRound size={21} /></span><div><strong>{summary?.active_technicians ?? 0}</strong><span>{t("technicians.active")}</span></div></div>
        <div className="metric-card"><span className="metric-icon green"><UserCheck size={21} /></span><div><strong>{summary?.available_technicians ?? 0}</strong><span>{t("technicians.available")}</span></div></div>
        <div className="metric-card"><span className="metric-icon purple"><Clock3 size={21} /></span><div><strong>{formatNumber(Number(summary?.scheduled_hours_next_7_days ?? 0), language)}</strong><span>{t("technicians.scheduledHours")}</span></div></div>
        <div className="metric-card"><span className="metric-icon orange"><AlertTriangle size={21} /></span><div><strong>{unassignedWork}</strong><span>{t("technicians.unassignedWork")}</span></div></div>
      </section>

      {showForm && technicianForm}

      <section className="technician-grid">
        {technicians.map((item) => {
          const utilization = item.utilization_percent ?? 0;
          return <article className={`panel technician-card ${item.active ? "" : "inactive"}`} key={item.id}>
            <div className="technician-head">
              <span className="technician-avatar" style={{ backgroundColor: item.color }}>{item.full_name.split(/\s+/).slice(0, 2).map((part) => part[0]).join("").toLocaleUpperCase("tr-TR")}</span>
              <div><strong>{item.full_name}</strong><span>{item.specialty || t("technicians.noSpecialty")}</span></div>
              <span className={`workload-pill workload-${item.workload_state}`}>{t(`technicians.workload.${item.workload_state}`)}</span>
            </div>
            {item.phone && <span className="technician-phone"><Phone size={14} /> {item.phone}</span>}
            <div className="technician-load">
              <div><span>{t("technicians.sevenDayLoad")}</span><strong>{item.utilization_percent == null ? "—" : `%${formatNumber(item.utilization_percent, language)}`}</strong></div>
              <div className="technician-progress"><i style={{ width: `${Math.min(100, utilization)}%` }} /></div>
              <small>{t("technicians.hoursOfCapacity", { hours: formatNumber(Number(item.scheduled_hours_next_7_days), language), capacity: formatNumber(Number(item.weekly_capacity_hours), language) })}</small>
            </div>
            <div className="technician-stats"><span><BriefcaseBusiness size={16} /><strong>{item.active_work_orders}</strong>{t("technicians.activeOrders")}</span><span><Gauge size={16} /><strong>{formatNumber(Number(item.weekly_capacity_hours), language)}</strong>{t("technicians.hoursPerWeek")}</span></div>
            {!readOnly && <div className="technician-actions">
              <label>{t("technicians.capacityShort")}<input type="number" min="1" max="168" step="0.5" value={capacityDrafts[item.id] ?? ""} onChange={(event) => setCapacityDrafts({ ...capacityDrafts, [item.id]: event.target.value })} /></label>
              <button className="icon-button" title={t("technicians.saveCapacity")} disabled={updatingId === item.id || !capacityDrafts[item.id]} onClick={() => void updateTechnician(item.id, { weekly_capacity_hours: capacityDrafts[item.id] }, t("technicians.capacitySaved"))}><Save size={16} /></button>
              <button className={item.active ? "ghost-button" : "secondary-button"} disabled={updatingId === item.id} onClick={() => void updateTechnician(item.id, { active: !item.active }, t(item.active ? "technicians.deactivated" : "technicians.activated"))}>{t(item.active ? "technicians.deactivate" : "technicians.activate")}</button>
            </div>}
            {!readOnly && members && <label className="technician-notification-account">
              {t("partsReady.account")}
              <select aria-label={`${t("partsReady.account")} · ${item.full_name}`}
                value={item.notification_user_id ?? ""} disabled={updatingId !== null}
                onChange={(event) => void updateTechnician(item.id, { notification_user_id: event.target.value || null }, t("partsReady.accountSaved"))}>
                <option value="">{t("partsReady.noAccount")}</option>
                {item.notification_user_id && item.notification_user_id !== user.id
                  && !members.some((member) => member.id === item.notification_user_id)
                  && <option value={item.notification_user_id}>{t("partsReady.inactiveAccount")}</option>}
                {[{ id: user.id, full_name: user.full_name, email: user.email }, ...members].map((member) => <option key={member.id}
                  value={member.id} disabled={technicians.some((other) => other.id !== item.id && other.notification_user_id === member.id)}>
                  {member.full_name} · {member.email}
                </option>)}
              </select>
            </label>}
          </article>;
        })}
        {technicians.length === 0 && <div className="panel empty-state technician-empty"><UsersRound size={34} /><p>{t("technicians.empty")}</p><small>{t("technicians.emptyHelp")}</small></div>}
      </section>
    </div>
  );
}
