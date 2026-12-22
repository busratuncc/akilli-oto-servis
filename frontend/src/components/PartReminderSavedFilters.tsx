import { useEffect, useId, useRef, useState, type FormEvent, type ReactNode } from "react";
import { Pencil, Trash2 } from "lucide-react";

import { api, ApiError } from "../api";
import { useI18n } from "../i18n";
import type { PartReminderHistoryFilters, PartReminderReportUnits, PartReminderSavedCriteria, PartReminderSavedFilter } from "../types";

export type SavedFilterEditor = {
  name: string;
  busy: boolean;
  cancel: () => void;
  save: (name: string, filters: PartReminderHistoryFilters, units: PartReminderReportUnits) => void;
};

export function PartReminderSavedFilters({ filters, units, canSave, busy, apply, renderEditor }: {
  filters: PartReminderHistoryFilters;
  units: PartReminderReportUnits;
  canSave: boolean;
  busy: boolean;
  apply: (criteria: PartReminderSavedCriteria) => void;
  renderEditor: (filter: PartReminderSavedFilter, editor: SavedFilterEditor) => ReactNode;
}) {
  const { t } = useI18n();
  const headingId = useId();
  const heading = useRef<HTMLHeadingElement>(null);
  const [saved, setSaved] = useState<PartReminderSavedFilter[]>([]);
  const [name, setName] = useState("");
  const [editing, setEditing] = useState<PartReminderSavedFilter | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadFailed, setLoadFailed] = useState(false);
  const [loadVersion, setLoadVersion] = useState(0);
  const [updating, setUpdating] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    void api.partReminderSavedFilters(signal)
      .then((rows) => { if (!signal.aborted) setSaved(rows); })
      .catch(() => { if (!signal.aborted) setLoadFailed(true); })
      .finally(() => { if (!signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [loadVersion]);

  function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (canSave) void save(name, filters, units);
  }

  function closeEditor() {
    setEditing(null);
    setError("");
    heading.current?.focus();
  }

  async function save(
    name: string, criteria: PartReminderHistoryFilters, reportUnits: PartReminderReportUnits, id?: string,
  ) {
    if (!name.trim() || busy || updating || loading || loadFailed) return;
    setUpdating(true);
    setError("");
    try {
      const filter = await api.savePartReminderFilter(name.trim(), criteria, reportUnits, id);
      if (id) {
        setSaved((current) => current.map((item) => item.id === filter.id ? filter : item));
        closeEditor();
        apply(filter.filters);
      } else {
        setSaved((current) => [...current, filter]);
        setName("");
      }
    } catch (err) {
      setError(err instanceof ApiError && err.status === 409 ? "queue.reminderFilterNameTaken" : "queue.reminderSaveFilterError");
    } finally {
      setUpdating(false);
    }
  }

  async function remove(id: string) {
    setUpdating(true);
    setError("");
    try {
      await api.deletePartReminderSavedFilter(id);
      heading.current?.focus();
      setSaved((current) => current.filter((filter) => filter.id !== id));
    } catch {
      setError("queue.reminderDeleteFilterError");
    } finally {
      setUpdating(false);
    }
  }

  return <section className="queue-reminder-saved-filters" aria-labelledby={headingId} aria-busy={loading || updating}>
    <h4 id={headingId} ref={heading} tabIndex={-1}>{t("queue.reminderSavedFilters")}</h4>
    {loading && <p role="status">{t("common.loading")}</p>}
    {loadFailed && <>
      <p className="inline-warning" role="alert">{t("queue.reminderSavedFiltersLoadError")}</p>
      <button type="button" className="ghost-button" onClick={() => {
        setLoading(true);
        setLoadFailed(false);
        setLoadVersion((current) => current + 1);
      }}>{t("common.refresh")}</button>
    </>}
    {saved.length > 0 && <ul>
      {saved.map((filter) => <li key={filter.id}>
        <button type="button" className="ghost-button" disabled={busy || updating || !!editing}
          onClick={() => { setError(""); apply(filter.filters); }}>{filter.name}</button>
        <button type="button" className="ghost-button" disabled={busy || updating || !!editing}
          aria-label={t("queue.reminderEditSavedFilter", { name: filter.name })}
          onClick={() => { setError(""); setEditing(filter); }}><Pencil size={15} aria-hidden="true" /></button>
        <button type="button" className="ghost-button" disabled={busy || updating || !!editing}
          aria-label={t("queue.reminderDeleteSavedFilter", { name: filter.name })}
          onClick={() => void remove(filter.id)}><Trash2 size={15} aria-hidden="true" /></button>
      </li>)}
    </ul>}
    {editing && renderEditor(editing, {
      name: editing.name,
      busy: busy || updating,
      cancel: closeEditor,
      save: (name, criteria, reportUnits) => void save(name, criteria, reportUnits, editing.id),
    })}
    {!editing && canSave && !loading && !loadFailed && <form className="queue-reminder-save-form" onSubmit={create}>
      <label>{t("queue.reminderSavedFilterName")}
        <input value={name} onChange={(event) => setName(event.target.value)} maxLength={80}
          autoComplete="off" required disabled={busy || updating} />
      </label>
      <button type="submit" className="secondary-button" disabled={!name.trim() || busy || updating}>
        {t("queue.reminderSaveFilter")}
      </button>
    </form>}
    {!canSave && !loading && !loadFailed && saved.length === 0 && <p>{t("queue.reminderSaveFilterHint")}</p>}
    {error && <p className="inline-warning" role="alert">{t(error)}</p>}
  </section>;
}
