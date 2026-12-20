import { FormEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  BellRing,
  CalendarDays,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Clock3,
  Pencil,
  Plus,
  ShieldCheck,
  UserCog,
} from "lucide-react";

import { api, appointmentConflictSlots } from "../api";
import { hasMobilePanel, sendToMobilePanel } from "../mobilePanel";
import { CreationPage, useCreationPage } from "../components/CreationPage";
import { AppointmentSlotSuggestions } from "../components/AppointmentSlotSuggestions";
import { useI18n } from "../i18n";
import type {
  Appointment,
  AppointmentSlot,
  AppointmentStatus,
  MaintenanceReminder,
  ReminderStatus,
  ScheduleSummary,
  Technician,
  Vehicle,
  WorkOrder,
} from "../types";
import { formatDateOnly, localDateTimeInputValue, orderCode } from "../utils";
import { AppointmentScheduleDialog } from "./AppointmentScheduleDialog";

type Props = {
  vehicles: Vehicle[];
  orders: WorkOrder[];
  notify: (message: string) => void;
  reportError: (message: string) => void;
};

const appointmentStatuses: AppointmentStatus[] = [
  "scheduled", "confirmed", "checked_in", "in_service", "completed", "cancelled", "no_show",
];

function pad(value: number) {
  return String(value).padStart(2, "0");
}

function initialTimes() {
  const start = new Date();
  start.setMinutes(0, 0, 0);
  start.setHours(start.getHours() + 1);
  const end = new Date(start.getTime() + 60 * 60 * 1000);
  return { start: localDateTimeInputValue(start), end: localDateTimeInputValue(end) };
}

function mondayOf(date: Date) {
  const result = new Date(date);
  result.setHours(0, 0, 0, 0);
  const day = result.getDay() || 7;
  result.setDate(result.getDate() - day + 1);
  return result;
}

function dateKey(date: Date) {
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

function calendarDays(start: Date, count: number) {
  return Array.from({ length: count }, (_, index) =>
    new Date(start.getFullYear(), start.getMonth(), start.getDate() + index),
  );
}

export function AppointmentsPage({ vehicles, orders, notify, reportError }: Props) {
  const { language, t } = useI18n();
  const creation = useCreationPage();
  const locale = language === "tr" ? "tr-TR" : "en-US";
  const times = useMemo(initialTimes, []);
  const [appointments, setAppointments] = useState<Appointment[]>([]);
  const [reminders, setReminders] = useState<MaintenanceReminder[]>([]);
  const [summary, setSummary] = useState<ScheduleSummary | null>(null);
  const [technicians, setTechnicians] = useState<Technician[]>([]);
  const [calendarView, setCalendarView] = useState<"week" | "month">("week");
  const [calendarDate, setCalendarDate] = useState(() => new Date());
  const [editingAppointment, setEditingAppointment] = useState<Appointment | null>(null);
  const selectedDayRef = useRef<HTMLDivElement>(null);
  const focusSelectedDay = useRef(false);
  const [showAppointmentForm, setShowAppointmentForm] = useState(false);
  const appointmentFormRef = useRef<HTMLFormElement>(null);
  const [linkedReminder, setLinkedReminder] = useState<MaintenanceReminder | null>(null);
  const [preparedReminder, setPreparedReminder] = useState<string | null>(null);
  const creatingAppointment = creation.mode === "appointment";
  const creatingReminder = creation.mode === "reminder";
  const [conflictSlots, setConflictSlots] = useState<AppointmentSlot[] | null>(null);
  const [completingReminder, setCompletingReminder] = useState<MaintenanceReminder | null>(null);
  const [completion, setCompletion] = useState({ mileage: "", nextDate: "", nextMileage: "", addNext: false });
  const [showReminderForm, setShowReminderForm] = useState(false);
  const [saving, setSaving] = useState(false);
  const [loading, setLoading] = useState(true);
  const reminderForAppointment = creatingAppointment && !loading && creation.sourceReminderId
    ? reminders.find((item) => item.id === creation.sourceReminderId) ?? null : null;
  const sourceReminder = creation.separate ? reminderForAppointment : linkedReminder;
  const [appointmentForm, setAppointmentForm] = useState({
    vehicle_id: "",
    work_order_id: "",
    service_type: "",
    customer_complaint: "",
    scheduled_start: times.start,
    scheduled_end: times.end,
    technician_id: "",
    notes: "",
  });
  const [reminderForm, setReminderForm] = useState({
    vehicle_id: "",
    title: "",
    due_date: "",
    due_mileage: "",
    notes: "",
  });

  const fillReminderAppointment = useCallback((reminder: MaintenanceReminder) => {
    const start = new Date(initialTimes().start);
    if (reminder.due_date && reminder.due_date > dateKey(start)) {
      const target = new Date(`${reminder.due_date}T09:00`);
      start.setTime(target.getTime());
    }
    setAppointmentForm({
      vehicle_id: reminder.vehicle_id, work_order_id: "", service_type: reminder.title.slice(0, 120),
      customer_complaint: reminder.title.length >= 3 ? reminder.title : t("schedule.maintenanceTitle"),
      scheduled_start: localDateTimeInputValue(start),
      scheduled_end: localDateTimeInputValue(new Date(start.getTime() + 3_600_000)),
      technician_id: "", notes: reminder.notes ?? "",
    });
  }, [t]);

  useEffect(() => {
    if (reminderForAppointment) {
      fillReminderAppointment(reminderForAppointment);
      setPreparedReminder(reminderForAppointment.id);
    } else setPreparedReminder(null);
  }, [reminderForAppointment, fillReminderAppointment]);

  const loadSchedule = useCallback(async () => {
    try {
      const [appointmentData, reminderData, summaryData, technicianData] = await Promise.all([
        api.listAppointments(),
        api.listMaintenanceReminders(),
        api.scheduleSummary(),
        api.listTechnicians(),
      ]);
      setAppointments(appointmentData);
      setReminders(reminderData);
      setSummary(summaryData);
      setTechnicians(technicianData);
    } catch (error) {
      reportError(error instanceof Error ? error.message : t("schedule.loadError"));
    } finally {
      setLoading(false);
    }
  }, [reportError, t]);

  useEffect(() => { void loadSchedule(); }, [loadSchedule]);
  useEffect(() => {
    if (showAppointmentForm && sourceReminder) appointmentFormRef.current?.scrollIntoView({ block: "start" });
  }, [showAppointmentForm, sourceReminder]);

  const activeVehicles = useMemo(() => vehicles.filter((vehicle) => !vehicle.archived_at), [vehicles]);
  useEffect(() => {
    const firstVehicle = activeVehicles[0]?.id ?? "";
    setAppointmentForm((current) => activeVehicles.some((vehicle) => vehicle.id === current.vehicle_id)
      ? current : { ...current, vehicle_id: firstVehicle, work_order_id: "" });
    setReminderForm((current) => activeVehicles.some((vehicle) => vehicle.id === current.vehicle_id)
      ? current : { ...current, vehicle_id: firstVehicle });
  }, [activeVehicles]);

  const vehicleMap = useMemo(
    () => new Map(vehicles.map((vehicle) => [vehicle.id, vehicle])),
    [vehicles],
  );
  const monthView = calendarView === "month";
  const selectedDateKey = dateKey(calendarDate);
  const todayKey = dateKey(new Date());
  const month = calendarDate.getMonth();
  const year = calendarDate.getFullYear();
  const weekDays = calendarDays(mondayOf(calendarDate), 7);
  const monthDays = useMemo(() => {
    const first = new Date(year, month, 1);
    const last = new Date(year, month + 1, 0);
    const leadingDays = (first.getDay() + 6) % 7;
    const gridLength = Math.ceil((leadingDays + last.getDate()) / 7) * 7;
    return calendarDays(mondayOf(first), gridLength);
  }, [year, month]);

  useEffect(() => {
    if (calendarView === "week" && focusSelectedDay.current) {
      focusSelectedDay.current = false;
      selectedDayRef.current?.focus({ preventScroll: true });
      selectedDayRef.current?.scrollIntoView({ block: "nearest", inline: "nearest" });
    }
  }, [calendarView, calendarDate]);
  const groupedAppointments = useMemo(() => {
    const groups = new Map<string, Appointment[]>();
    appointments.forEach((appointment) => {
      const key = dateKey(new Date(appointment.scheduled_start));
      const current = groups.get(key) ?? [];
      current.push(appointment);
      groups.set(key, current);
    });
    groups.forEach((items) => items.sort((a, b) => a.scheduled_start.localeCompare(b.scheduled_start)));
    return groups;
  }, [appointments]);
  const sortedReminders = useMemo(() => {
    const order = { overdue: 0, due_soon: 1, upcoming: 2, completed: 3, dismissed: 4 };
    return [...reminders].sort((a, b) => order[a.due_state] - order[b.due_state]);
  }, [reminders]);
  const replannableReminderIds = new Set(appointments
    .filter((appointment) => appointment.status === "cancelled" || appointment.status === "no_show")
    .map((appointment) => appointment.maintenance_reminder_id));

  function vehicleLabel(vehicleId: string) {
    const vehicle = vehicleMap.get(vehicleId);
    return vehicle ? `${vehicle.anonymous_code} · ${vehicle.brand} ${vehicle.model}` : t("common.unknownVehicle");
  }

  async function createAppointment(event: FormEvent) {
    event.preventDefault();
    const start = new Date(appointmentForm.scheduled_start);
    const end = new Date(appointmentForm.scheduled_end);
    const duration = end.getTime() - start.getTime();
    if (!(duration > 0 && duration <= 86_400_000)) {
      reportError(t("schedule.invalidInterval"));
      return;
    }
    setConflictSlots(null);
    setSaving(true);
    try {
      const created = await api.createAppointment({
        vehicle_id: appointmentForm.vehicle_id,
        work_order_id: appointmentForm.work_order_id || null,
        maintenance_reminder_id: sourceReminder?.id,
        service_type: appointmentForm.service_type.trim(),
        customer_complaint: appointmentForm.customer_complaint.trim(),
        scheduled_start: start.toISOString(),
        scheduled_end: end.toISOString(),
        technician_id: appointmentForm.technician_id || null,
        notes: appointmentForm.notes.trim() || null,
      });
      const resetTimes = initialTimes();
      setAppointmentForm((current) => ({
        ...current,
        work_order_id: "",
        service_type: "",
        customer_complaint: "",
        scheduled_start: resetTimes.start,
        scheduled_end: resetTimes.end,
        technician_id: "",
        notes: "",
      }));
      closeAppointmentForm();
      openWeek(new Date(created.scheduled_start));
      notify(t("schedule.appointmentCreated"));
      await loadSchedule();
    } catch (error) {
      const slots = appointmentConflictSlots(error);
      if (slots !== null) {
        setConflictSlots(slots);
      } else {
        reportError(error instanceof Error ? error.message : t("schedule.saveError"));
      }
    } finally {
      setSaving(false);
    }
  }

  async function updateAppointmentStatus(id: string, status: AppointmentStatus) {
    const reminder = reminders.find((item) => item.status === "pending" && item.appointment?.id === id);
    if (status === "completed" && reminder) {
      beginCompletion(reminder);
      return;
    }
    try {
      await api.updateAppointment(id, { status });
      notify(t("schedule.appointmentUpdated"));
      await loadSchedule();
    } catch (error) {
      reportError(error instanceof Error ? error.message : t("schedule.saveError"));
    }
  }

  function openAppointmentForm() {
    setConflictSlots(null);
    if (creation.separate) {
      setAppointmentForm((current) => ({ ...current, service_type: "", customer_complaint: "", notes: "" }));
      creation.open("appointment");
    } else if (sourceReminder) {
      setAppointmentForm((current) => ({ ...current, service_type: "", customer_complaint: "", notes: "" }));
      setLinkedReminder(null);
      setShowAppointmentForm(true);
    } else setShowAppointmentForm((value) => !value);
  }

  function closeAppointmentForm() {
    setConflictSlots(null);
    if (creatingAppointment) creation.close();
    else {
      setShowAppointmentForm(false);
      setLinkedReminder(null);
    }
  }

  function planReminder(reminder: MaintenanceReminder) {
    setConflictSlots(null);
    if (creation.separate) creation.open("appointment", { sourceReminder: reminder.id });
    else {
      setLinkedReminder(reminder);
      fillReminderAppointment(reminder);
      setShowAppointmentForm(true);
    }
  }

  function updateAppointmentSchedule(changes: Partial<Pick<typeof appointmentForm, "scheduled_start" | "scheduled_end" | "technician_id">>) {
    setConflictSlots(null);
    setAppointmentForm((current) => ({ ...current, ...changes }));
  }

  function beginCompletion(reminder: MaintenanceReminder) {
    setCompletingReminder(reminder);
    setCompletion({ mileage: reminder.current_mileage?.toString() ?? "", nextDate: "", nextMileage: "", addNext: false });
    requestAnimationFrame(() => document.getElementById("reminder-completion")?.scrollIntoView({ block: "center" }));
  }

  function suggestNextService() {
    const date = new Date();
    date.setDate(date.getDate() + 180);
    setCompletion((current) => ({
      ...current, addNext: true, nextDate: dateKey(date),
      nextMileage: current.mileage !== "" && Math.max(Number(current.mileage), completingReminder?.current_mileage ?? 0) + 10000 <= 5000000
        ? String(Math.max(Number(current.mileage), completingReminder?.current_mileage ?? 0) + 10000) : "",
    }));
  }

  async function completeReminder(event: FormEvent) {
    event.preventDefault();
    if (!completingReminder) return;
    setSaving(true);
    try {
      await api.updateMaintenanceReminder(completingReminder.id, {
        status: "completed",
        completed_mileage: completion.mileage === "" ? null : Number(completion.mileage),
        ...(completion.addNext && { next_service: {
          due_date: completion.nextDate || null,
          due_mileage: completion.nextMileage === "" ? null : Number(completion.nextMileage),
        } }),
      });
      setCompletingReminder(null);
      notify(t("schedule.reminderCompleted"));
      await loadSchedule();
    } catch (error) {
      reportError(error instanceof Error ? error.message : t("schedule.saveError"));
    } finally {
      setSaving(false);
    }
  }

  function finishRescheduling(updated: Appointment) {
    setAppointments((items) => items.map((item) => item.id === updated.id ? updated : item));
    setEditingAppointment(null);
    openWeek(new Date(updated.scheduled_start));
    notify(t("schedule.appointmentRescheduled"));
    void loadSchedule();
  }

  async function createReminder(event: FormEvent) {
    event.preventDefault();
    if (!reminderForm.due_date && !reminderForm.due_mileage) {
      reportError(t("schedule.reminderTargetRequired"));
      return;
    }
    setSaving(true);
    try {
      await api.createMaintenanceReminder({
        vehicle_id: reminderForm.vehicle_id,
        title: reminderForm.title.trim(),
        due_date: reminderForm.due_date || null,
        due_mileage: reminderForm.due_mileage ? Number(reminderForm.due_mileage) : null,
        notes: reminderForm.notes.trim() || null,
      });
      setReminderForm((current) => ({ ...current, title: "", due_date: "", due_mileage: "", notes: "" }));
      if (creatingReminder) creation.close();
      else setShowReminderForm(false);
      notify(t("schedule.reminderCreated"));
      await loadSchedule();
    } catch (error) {
      reportError(error instanceof Error ? error.message : t("schedule.saveError"));
    } finally {
      setSaving(false);
    }
  }

  async function updateReminderStatus(id: string, status: ReminderStatus) {
    try {
      await api.updateMaintenanceReminder(id, { status });
      notify(t(status === "completed" ? "schedule.reminderCompleted" : "schedule.reminderDismissed"));
      await loadSchedule();
    } catch (error) {
      reportError(error instanceof Error ? error.message : t("schedule.saveError"));
    }
  }

  function moveCalendar(direction: -1 | 1) {
    setCalendarDate((current) => monthView
      ? new Date(current.getFullYear(), current.getMonth() + direction, 1)
      : new Date(current.getFullYear(), current.getMonth(), current.getDate() + direction * 7));
  }

  function openWeek(day: Date) {
    focusSelectedDay.current = true;
    setCalendarDate(day);
    setCalendarView("week");
  }

  function viewReminderAppointment(appointment: Appointment) {
    setCalendarDate(new Date(appointment.scheduled_start));
    setCalendarView("week");
    setEditingAppointment(appointment);
  }

  if (loading) return <div className="loading-card">{t("schedule.loading")}</div>;

  const appointmentFields = <form ref={appointmentFormRef} className="panel form-panel reminder-linked-form" onSubmit={createAppointment}>
        <div className="panel-heading"><div><span className="section-kicker">{t("schedule.appointmentFormKicker")}</span><h3>{t("schedule.appointmentFormTitle")}</h3></div><ShieldCheck size={22} /></div>
        <div className="privacy-note"><ShieldCheck size={17} /><span>{t("schedule.privacyNote")}</span></div>
        {sourceReminder && <p className="panel-copy">{t("schedule.fromReminder", { title: sourceReminder.title })}</p>}
        <div className="form-grid schedule-form-grid">
          <label>{t("schedule.vehicle")}<select required disabled={Boolean(sourceReminder)} value={appointmentForm.vehicle_id} onChange={(event) => setAppointmentForm({ ...appointmentForm, vehicle_id: event.target.value, work_order_id: "" })}><option value="">{t("common.select")}</option>{activeVehicles.map((vehicle) => <option key={vehicle.id} value={vehicle.id}>{vehicleLabel(vehicle.id)}</option>)}</select></label>
          {!sourceReminder && <label>{t("schedule.linkWorkOrder")}
            <select value={appointmentForm.work_order_id} disabled={!appointmentForm.vehicle_id} onChange={(event) => setAppointmentForm({ ...appointmentForm, work_order_id: event.target.value })}>
              <option value="">{t("schedule.noWorkOrder")}</option>
              {orders.filter((order) => order.vehicle_id === appointmentForm.vehicle_id && order.status !== "cancelled" && !order.delivered_at).map((order) => (
                <option key={order.id} value={order.id}>{orderCode(order.id)} · {order.customer_complaint}</option>
              ))}
            </select>
          </label>}
          <label>{t("schedule.serviceType")}<input required minLength={2} value={appointmentForm.service_type} onChange={(event) => setAppointmentForm({ ...appointmentForm, service_type: event.target.value })} placeholder={t("schedule.servicePlaceholder")} /></label>
          <label>{t("schedule.technician")}<select disabled={saving} value={appointmentForm.technician_id} onChange={(event) => updateAppointmentSchedule({ technician_id: event.target.value })}><option value="">{t("schedule.noTechnician")}</option>{technicians.filter((item) => item.active).map((item) => <option key={item.id} value={item.id}>{item.full_name}{item.specialty ? ` · ${item.specialty}` : ""}</option>)}</select></label>
          <label>{t("schedule.start")}<input type="datetime-local" required disabled={saving} value={appointmentForm.scheduled_start} onChange={(event) => updateAppointmentSchedule({ scheduled_start: event.target.value })} /></label>
          <label>{t("schedule.end")}<input type="datetime-local" required disabled={saving} min={appointmentForm.scheduled_start} value={appointmentForm.scheduled_end} onChange={(event) => updateAppointmentSchedule({ scheduled_end: event.target.value })} /></label>
          <label className="span-2">{t("schedule.complaint")}<textarea required minLength={3} rows={3} value={appointmentForm.customer_complaint} onChange={(event) => setAppointmentForm({ ...appointmentForm, customer_complaint: event.target.value })} placeholder={t("schedule.complaintPlaceholder")} /></label>
          <label>{t("schedule.notes")}<textarea rows={3} value={appointmentForm.notes} onChange={(event) => setAppointmentForm({ ...appointmentForm, notes: event.target.value })} /></label>
          {conflictSlots && <div className="appointment-create-suggestions">
            <AppointmentSlotSuggestions slots={conflictSlots} disabled={saving} onSelect={(slot) => updateAppointmentSchedule({
              scheduled_start: localDateTimeInputValue(new Date(slot.scheduled_start)),
              scheduled_end: localDateTimeInputValue(new Date(slot.scheduled_end)),
            })} />
          </div>}
          <div className="form-actions span-2"><button type="button" className="ghost-button" disabled={saving} onClick={closeAppointmentForm}>{t("common.cancel")}</button><button className="primary-button" disabled={saving}>{saving ? t("common.saving") : t("schedule.createAppointment")}</button></div>
        </div>
      </form>;
  const reminderFields = <form className="reminder-form" onSubmit={createReminder}>
          <label>{t("schedule.vehicle")}<select required value={reminderForm.vehicle_id} onChange={(event) => setReminderForm({ ...reminderForm, vehicle_id: event.target.value })}><option value="">{t("common.select")}</option>{activeVehicles.map((vehicle) => <option key={vehicle.id} value={vehicle.id}>{vehicleLabel(vehicle.id)}</option>)}</select></label>
          <label>{t("schedule.reminderTitle")}<input required minLength={2} value={reminderForm.title} onChange={(event) => setReminderForm({ ...reminderForm, title: event.target.value })} placeholder={t("schedule.reminderPlaceholder")} /></label>
          <label>{t("schedule.dueDate")}<input type="date" value={reminderForm.due_date} onChange={(event) => setReminderForm({ ...reminderForm, due_date: event.target.value })} /></label>
          <label>{t("schedule.dueMileage")}<input type="number" min="0" value={reminderForm.due_mileage} onChange={(event) => setReminderForm({ ...reminderForm, due_mileage: event.target.value })} placeholder="50000" /></label>
          <label>{t("schedule.notes")}<input value={reminderForm.notes} onChange={(event) => setReminderForm({ ...reminderForm, notes: event.target.value })} /></label>
          <button className="primary-button" disabled={saving}>{saving ? t("common.saving") : t("schedule.createReminder")}</button>
        </form>;

  if (creatingAppointment) {
    return <CreationPage title={t("schedule.newAppointment")} onBack={closeAppointmentForm} busy={saving}>
      {creation.sourceReminderId && !sourceReminder
        ? <div className="inline-warning">{t("schedule.loadError")}</div>
        : !sourceReminder || preparedReminder === sourceReminder.id ? appointmentFields : null}
    </CreationPage>;
  }
  if (creatingReminder) {
    return <CreationPage title={t("schedule.newReminder")} onBack={creation.close} busy={saving}>
      <section className="panel form-panel reminder-panel">{reminderFields}</section>
    </CreationPage>;
  }

  return (
    <div className="page-stack schedule-page">
      <div className="page-title-row">
        <div><span className="section-kicker">{t("schedule.kicker")}</span><h2>{t("schedule.title")}</h2><p>{t("schedule.subtitle")}</p></div>
        <button className="primary-button" disabled={activeVehicles.length === 0 || saving} onClick={openAppointmentForm}><Plus size={17} /> {t("schedule.newAppointment")}</button>
      </div>

      {activeVehicles.length === 0 && <div className="inline-warning"><AlertTriangle size={17} /> {t("schedule.vehicleRequired")}</div>}

      <div className="metric-grid schedule-metrics">
        <div className="metric-card"><span className="metric-icon orange"><CalendarDays size={21} /></span><div><strong>{summary?.today_appointments ?? 0}</strong><span>{t("schedule.today")}</span></div></div>
        <div className="metric-card"><span className="metric-icon blue"><Clock3 size={21} /></span><div><strong>{summary?.upcoming_appointments ?? 0}</strong><span>{t("schedule.nextSevenDays")}</span></div></div>
        <div className="metric-card"><span className="metric-icon green"><UserCog size={21} /></span><div><strong>{summary?.active_appointments ?? 0}</strong><span>{t("schedule.activeAppointments")}</span></div></div>
        <div className="metric-card"><span className="metric-icon purple"><BellRing size={21} /></span><div><strong>{summary?.overdue_reminders ?? 0}</strong><span>{t("schedule.overdueMaintenance")}</span></div></div>
      </div>

      {showAppointmentForm && appointmentFields}

      <section className="panel calendar-panel">
        <div className="panel-heading calendar-toolbar">
          <div className="calendar-title">
            <span className="calendar-title-icon" aria-hidden="true"><CalendarDays size={23} /></span>
            <h3 aria-live="polite">{monthView
              ? calendarDate.toLocaleDateString(locale, { month: "long", year: "numeric" })
              : `${weekDays[0].toLocaleDateString(locale, { day: "numeric", month: "long" })} — ${weekDays[6].toLocaleDateString(locale, { day: "numeric", month: "long", year: "numeric" })}`}</h3>
          </div>
          <div className="calendar-controls">
            <div className="calendar-view-switch" role="group" aria-label={t("schedule.calendarView")}>
              <button type="button" aria-pressed={!monthView} onClick={() => setCalendarView("week")}>{t("schedule.weekView")}</button>
              <button type="button" aria-pressed={monthView} onClick={() => setCalendarView("month")}>{t("schedule.monthView")}</button>
            </div>
            <div className="calendar-actions">
              <button type="button" className="icon-button" title={t(monthView ? "schedule.previousMonth" : "schedule.previousWeek")} onClick={() => moveCalendar(-1)}><ChevronLeft size={18} /></button>
              <button type="button" className="ghost-button" onClick={() => setCalendarDate(new Date())}>{t(monthView ? "schedule.thisMonth" : "schedule.thisWeek")}</button>
              <button type="button" className="icon-button" title={t(monthView ? "schedule.nextMonth" : "schedule.nextWeek")} onClick={() => moveCalendar(1)}><ChevronRight size={18} /></button>
            </div>
          </div>
        </div>
        {monthView ? <div className="schedule-month">
          {monthDays.slice(0, 7).map((day) => (
            <div className="calendar-month-weekday" key={dateKey(day)}>{day.toLocaleDateString(locale, { weekday: "short" })}</div>
          ))}
          {monthDays.map((day) => {
            const key = dateKey(day);
            const count = groupedAppointments.get(key)?.length ?? 0;
            const formattedCount = count.toLocaleString(locale);
            const countLabel = t(count === 1 ? "schedule.appointmentCountSingle" : "schedule.appointmentCount", { count: formattedCount });
            const today = key === todayKey;
            const label = t("schedule.openWeekForDay", {
              date: day.toLocaleDateString(locale, { dateStyle: "full" }),
              appointments: countLabel,
            });
            return <button
              type="button"
              className={`calendar-month-day${day.getMonth() === month ? "" : " outside-month"}${count > 0 ? " has-appointments" : ""}${today ? " today" : ""}`}
              key={key}
              aria-label={label}
              aria-current={today ? "date" : undefined}
              onClick={() => openWeek(day)}
            >
              <strong className="calendar-month-date">{day.getDate()}</strong>
              {count > 0 && <span className="calendar-month-count" aria-hidden="true">
                <span className="calendar-count-compact">{formattedCount}</span>
                <span className="calendar-count-full">{countLabel}</span>
              </span>}
            </button>;
          })}
        </div> : <div className="schedule-week"><div className="schedule-calendar">
          {weekDays.map((day) => {
            const key = dateKey(day);
            const items = groupedAppointments.get(key) ?? [];
            const today = key === todayKey;
            const selected = key === selectedDateKey;
            return <div
              className={`calendar-day${today ? " today" : ""}`}
              key={key}
              role="group"
              aria-label={day.toLocaleDateString(locale, { dateStyle: "full" })}
              aria-current={today ? "date" : undefined}
              ref={selected ? selectedDayRef : undefined}
              tabIndex={selected ? -1 : undefined}
            >
              <div className="calendar-day-head"><span>{day.toLocaleDateString(locale, { weekday: "short" })}</span><strong>{day.getDate()}</strong><small>{items.length}</small></div>
              <div className="calendar-day-body">{items.length === 0 ? <span className="day-empty">{t("schedule.noAppointment")}</span> : items.map((item) => <article className={`appointment-card appointment-${item.status}`} key={item.id}>
                <div className="appointment-time"><Clock3 size={13} /> {new Date(item.scheduled_start).toLocaleTimeString(locale, { hour: "2-digit", minute: "2-digit" })}–{new Date(item.scheduled_end).toLocaleTimeString(locale, { hour: "2-digit", minute: "2-digit" })}</div>
                <button type="button" className="appointment-edit-link" aria-label={t("schedule.editAppointment", { service: item.service_type })} onClick={() => setEditingAppointment(item)}>
                  <strong>{item.service_type}</strong><Pencil size={13} aria-hidden="true" />
                </button>
                <span>{vehicleLabel(item.vehicle_id)}</span>
                {item.assigned_technician && <small><UserCog size={12} /> {item.assigned_technician}</small>}
                {hasMobilePanel() && (item.work_order_id || !["completed", "cancelled", "no_show"].includes(item.status)) &&
                  <button type="button" className="ghost-button" onClick={() => {
                    sendToMobilePanel({ kind: "appointment-intake", appointmentId: item.id });
                  }}>{language === "tr" ? (item.work_order_id ? "İş emrini aç" : "Aracı kabul et")
                    : (item.work_order_id ? "Open work order" : "Check in vehicle")}</button>}
                <select aria-label={t("schedule.status")} value={item.status} onChange={(event) => void updateAppointmentStatus(item.id, event.target.value as AppointmentStatus)}>{appointmentStatuses.map((status) => <option key={status} value={status}>{t(`schedule.status.${status}`)}</option>)}</select>
              </article>)}</div>
            </div>;
          })}
        </div></div>}
      </section>

      {editingAppointment && <AppointmentScheduleDialog
        appointment={editingAppointment}
        vehicleLabel={vehicleLabel(editingAppointment.vehicle_id)}
        technicians={technicians}
        onClose={() => setEditingAppointment(null)}
        onSaved={finishRescheduling}
        onStale={() => { void loadSchedule(); }}
      />}

      <section className="panel reminder-panel">
        <div className="panel-heading"><div><span className="section-kicker">{t("schedule.maintenanceKicker")}</span><h3>{t("schedule.maintenanceTitle")}</h3><p className="panel-copy">{t("schedule.maintenanceHelp")}</p></div><button className="secondary-button" disabled={activeVehicles.length === 0} onClick={() => creation.separate ? creation.open("reminder") : setShowReminderForm((value) => !value)}><Plus size={16} /> {t("schedule.newReminder")}</button></div>
        {showReminderForm && reminderFields}
        <div className="reminder-list">{sortedReminders.length === 0 ? <div className="empty-state"><BellRing size={30} /><p>{t("schedule.noReminders")}</p><small>{t("schedule.noRemindersHelp")}</small></div> : sortedReminders.map((reminder) => <article className={`reminder-row reminder-${reminder.due_state}`} key={reminder.id}>
          <span className="reminder-icon">{reminder.due_state === "overdue" ? <AlertTriangle size={19} /> : reminder.due_state === "completed" ? <CheckCircle2 size={19} /> : <BellRing size={19} />}</span>
          <div className="reminder-main">
            <div className="reminder-title"><strong>{reminder.title}</strong><span className={`due-state due-${reminder.due_state}`}>{t(`schedule.dueState.${reminder.due_state}`)}</span></div>
            <span>{vehicleLabel(reminder.vehicle_id)}</span>
            <dl className="reminder-targets">
              {reminder.due_date && <div>
                <dt>{t("schedule.dueDate")}</dt>
                <dd><time dateTime={reminder.due_date}>{formatDateOnly(reminder.due_date, language)}</time></dd>
              </div>}
              <div>
                <dt>{t("schedule.dueMileage")}</dt>
                <dd>{reminder.due_mileage === null ? t("schedule.targetMileageUnset") : `${reminder.due_mileage.toLocaleString(locale)} km`}</dd>
              </div>
              <div>
                <dt>{t("schedule.currentMileage")}</dt>
                <dd>{reminder.current_mileage === null ? t("schedule.currentMileageUnknown") : `${reminder.current_mileage.toLocaleString(locale)} km`}</dd>
              </div>
            </dl>
            {reminder.overdue_reason && <p className="reminder-overdue-reason">{t(`schedule.overdueReason.${reminder.overdue_reason}`)}</p>}
            {reminder.appointment && <p className="panel-copy">{t(reminder.appointment.status === "completed" ? "schedule.linkedAppointmentDone" : "schedule.linkedAppointment")}</p>}
            {reminder.completed_mileage != null && <p className="panel-copy">{t("schedule.completedAtMileage", { mileage: reminder.completed_mileage.toLocaleString(locale) })}</p>}
          </div>
          {reminder.status === "pending" && <div className="reminder-actions">
            {reminder.appointment ? <button className="ghost-button" onClick={() => {
              if (reminder.appointment) viewReminderAppointment(reminder.appointment);
            }}>{t("schedule.viewAppointment")}</button>
              : activeVehicles.some((vehicle) => vehicle.id === reminder.vehicle_id) && <button className="ghost-button" disabled={saving} onClick={() => planReminder(reminder)}>
                {t(replannableReminderIds.has(reminder.id) ? "schedule.replanReminder" : "schedule.createAppointment")}
              </button>}
            <button className="secondary-button" onClick={() => beginCompletion(reminder)}><CheckCircle2 size={15} /> {t("schedule.complete")}</button>
            {!reminder.appointment && <button className="ghost-button" onClick={() => void updateReminderStatus(reminder.id, "dismissed")}>{t("schedule.dismiss")}</button>}
          </div>}
          {completingReminder?.id === reminder.id && <form id="reminder-completion" className="reminder-completion" onSubmit={completeReminder}>
            <label>{t("schedule.completionMileage")}<input type="number" min="0" max="5000000" value={completion.mileage} onChange={(event) => setCompletion({ ...completion, mileage: event.target.value })} /></label>
            {!completion.addNext && activeVehicles.some((vehicle) => vehicle.id === reminder.vehicle_id) && <button className="ghost-button" type="button" onClick={suggestNextService}>{t("schedule.suggestNext")}</button>}
            {completion.addNext && <div className="reminder-next-fields">
              <p className="panel-copy">{t("schedule.nextServiceHelp")}</p>
              <label>{t("schedule.dueDate")}<input type="date" value={completion.nextDate} required={!completion.nextMileage} onChange={(event) => setCompletion({ ...completion, nextDate: event.target.value })} /></label>
              <label>{t("schedule.dueMileage")}<input type="number" min="0" max="5000000" value={completion.nextMileage} onChange={(event) => setCompletion({ ...completion, nextMileage: event.target.value })} /></label>
              <button className="ghost-button" type="button" onClick={() => setCompletion({ ...completion, addNext: false })}>{t("schedule.skipNext")}</button>
            </div>}
            <div className="reminder-actions"><button className="ghost-button" type="button" disabled={saving} onClick={() => setCompletingReminder(null)}>{t("common.cancel")}</button><button className="primary-button" disabled={saving}>{t("schedule.saveMaintenance")}</button></div>
          </form>}
        </article>)}</div>
      </section>
    </div>
  );
}
