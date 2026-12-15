import { type FormEvent, useEffect, useRef, useState } from "react";
import { CalendarClock, History, X } from "lucide-react";

import { api, ApiError, appointmentConflictSlots } from "../api";
import { AppointmentSlotSuggestions } from "../components/AppointmentSlotSuggestions";
import { useI18n } from "../i18n";
import type { Appointment, AppointmentScheduleChange, AppointmentSlot, Technician } from "../types";
import { formatAppointmentSlot, formatDate, localDateTimeInputValue } from "../utils";

type Props = {
  appointment: Appointment;
  vehicleLabel: string;
  technicians: Technician[];
  onClose: () => void;
  onSaved: (appointment: Appointment) => void;
  onStale: () => void;
};

export function AppointmentScheduleDialog({ appointment, vehicleLabel, technicians, onClose, onSaved, onStale }: Props) {
  const { language, t } = useI18n();
  const dialogRef = useRef<HTMLDialogElement>(null);
  const saveButtonRef = useRef<HTMLButtonElement>(null);
  const originalStart = localDateTimeInputValue(new Date(appointment.scheduled_start));
  const originalEnd = localDateTimeInputValue(new Date(appointment.scheduled_end));
  const originalTechnician = appointment.technician_id ?? (appointment.assigned_technician ? "legacy" : "");
  const [start, setStart] = useState(originalStart);
  const [end, setEnd] = useState(originalEnd);
  const [technician, setTechnician] = useState(originalTechnician);
  const [history, setHistory] = useState<AppointmentScheduleChange[] | null>(null);
  const [historyFailed, setHistoryFailed] = useState(false);
  const [conflictSlots, setConflictSlots] = useState<AppointmentSlot[] | null>(null);
  const [error, setError] = useState("");
  const [stale, setStale] = useState(false);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    const dialog = dialogRef.current;
    dialog?.showModal();
    return () => { dialog?.close(); };
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void api.listAppointmentHistory(appointment.id, controller.signal).then((changes) => {
      if (!controller.signal.aborted) setHistory(changes);
    }).catch(() => {
      if (!controller.signal.aborted) setHistoryFailed(true);
    });
    return () => controller.abort();
  }, [appointment.id]);

  const changed = start !== originalStart || end !== originalEnd || technician !== originalTechnician;
  const activeTechnicians = technicians.filter((person) => person.active);
  const showPreviousTechnician = originalTechnician && !activeTechnicians.some((person) => person.id === originalTechnician);

  function clearFeedback() {
    setConflictSlots(null);
    setError("");
  }

  function changeStart(value: string) {
    const duration = new Date(end).getTime() - new Date(start).getTime();
    if (value && duration > 0) setEnd(localDateTimeInputValue(new Date(new Date(value).getTime() + duration)));
    setStart(value);
    clearFeedback();
  }

  function useSlot(slot: AppointmentSlot) {
    setStart(localDateTimeInputValue(new Date(slot.scheduled_start)));
    setEnd(localDateTimeInputValue(new Date(slot.scheduled_end)));
    clearFeedback();
    saveButtonRef.current?.focus();
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const nextStart = new Date(start === originalStart ? appointment.scheduled_start : start);
    const nextEnd = new Date(end === originalEnd ? appointment.scheduled_end : end);
    const duration = nextEnd.getTime() - nextStart.getTime();
    if (!(duration > 0 && duration <= 86_400_000)) {
      setError(t("schedule.invalidInterval"));
      return;
    }
    clearFeedback();
    setSaving(true);
    try {
      const updated = await api.updateAppointment(appointment.id, {
        expected_updated_at: appointment.updated_at,
        ...(start !== originalStart && { scheduled_start: nextStart.toISOString() }),
        ...(end !== originalEnd && { scheduled_end: nextEnd.toISOString() }),
        ...(technician !== originalTechnician && { technician_id: technician || null }),
      });
      onSaved(updated);
    } catch (failure) {
      const detail = failure instanceof ApiError ? failure.detail : null;
      const slots = appointmentConflictSlots(failure);
      if (slots !== null) {
        setConflictSlots(slots);
      } else if (typeof detail === "object" && detail !== null && "code" in detail && detail.code === "appointment_changed") {
        setStale(true);
        setError(t("schedule.appointmentChangedElsewhere"));
        onStale();
      } else {
        setError(failure instanceof Error ? failure.message : t("schedule.saveError"));
      }
    } finally {
      setSaving(false);
    }
  }

  return <dialog ref={dialogRef} className="appointment-dialog" aria-labelledby="appointment-dialog-title" onCancel={(event) => {
    event.preventDefault();
    if (!saving) onClose();
  }}>
    <header className="appointment-dialog-header">
      <span className="appointment-dialog-icon" aria-hidden="true"><CalendarClock size={22} /></span>
      <div>
        <h3 id="appointment-dialog-title">{t("schedule.reschedule")}</h3>
        <p>{appointment.service_type} · {vehicleLabel}</p>
      </div>
      <button type="button" className="icon-button" title={t("schedule.closeEditor")} onClick={onClose} disabled={saving}><X size={18} /></button>
    </header>

    <form className="appointment-dialog-form" onSubmit={save}>
      <div className="appointment-dialog-fields">
        <label>{t("schedule.start")}<input type="datetime-local" required value={start} disabled={saving || stale} onChange={(event) => changeStart(event.target.value)} /></label>
        <label>{t("schedule.end")}<input type="datetime-local" required min={start || undefined} value={end} disabled={saving || stale} onChange={(event) => { setEnd(event.target.value); clearFeedback(); }} /></label>
        <label className="appointment-dialog-technician"><span id="appointment-dialog-technician">{t("schedule.assignedTechnician")}</span><select aria-labelledby="appointment-dialog-technician" value={technician} disabled={saving || stale} onChange={(event) => { setTechnician(event.target.value); clearFeedback(); }}>
          <option value="">{t("schedule.unassigned")}</option>
          {showPreviousTechnician && <option value={originalTechnician}>{appointment.assigned_technician}</option>}
          {activeTechnicians.map((person) => <option key={person.id} value={person.id}>{person.full_name}</option>)}
        </select></label>
      </div>
      {error && <p className="card-form-error" role="alert">{error}</p>}
      {conflictSlots && <AppointmentSlotSuggestions slots={conflictSlots} onSelect={useSlot} />}
      <div className="appointment-dialog-actions">
        <button type="button" className="ghost-button" onClick={onClose} disabled={saving}>{t(stale ? "schedule.dismiss" : "common.cancel")}</button>
        <button ref={saveButtonRef} className="primary-button" disabled={!changed || saving || stale}>{t(saving ? "common.saving" : "schedule.saveSchedule")}</button>
      </div>
    </form>

    <section className="appointment-history" aria-labelledby="appointment-history-title">
      <h4 id="appointment-history-title"><History size={17} aria-hidden="true" /> {t("schedule.changeHistory")}</h4>
      {historyFailed ? <p role="alert">{t("schedule.historyLoadError")}</p>
        : history === null ? <p role="status">{t("schedule.historyLoading")}</p>
        : history.length === 0 ? <p>{t("schedule.historyEmpty")}</p>
        : <ol className="appointment-history-list">{history.map((entry) => <li key={entry.id}>
          <div className="appointment-history-meta">
            <strong>{entry.actor_name || t("schedule.changeActorUnknown")}</strong>
            <time dateTime={entry.changed_at}>{formatDate(entry.changed_at, language)}</time>
          </div>
          <dl className="appointment-history-slots">
            <div><dt>{t("schedule.previousSchedule")}</dt><dd>{formatAppointmentSlot(entry.previous, language)}</dd><dd>{entry.previous.assigned_technician || t("schedule.unassigned")}</dd></div>
            <div><dt>{t("schedule.currentSchedule")}</dt><dd>{formatAppointmentSlot(entry.current, language)}</dd><dd>{entry.current.assigned_technician || t("schedule.unassigned")}</dd></div>
          </dl>
        </li>)}</ol>}
    </section>
  </dialog>;
}
