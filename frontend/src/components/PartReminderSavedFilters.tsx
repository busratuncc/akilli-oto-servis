import { useEffect, useId, useLayoutEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { Copy, Pencil, Star, Trash2, Users } from "lucide-react";

import { api, ApiError } from "../api";
import { useI18n } from "../i18n";
import type { Notify, PartReminderHistoryFilters, PartReminderReportUnits, PartReminderSavedCriteria, PartReminderSavedFilter } from "../types";
import { PartReminderFilterComparisonDialog, type DescribeReminderFilters, type SavedComparisonChanges } from "./PartReminderFilterComparisonDialog";

export type SavedFilterEditor = {
  name: string;
  mode: "edit" | "copy";
  busy: boolean;
  cancel: () => void;
  save: (name: string, filters: PartReminderHistoryFilters, units: PartReminderReportUnits) => void;
};

export function PartReminderSavedFilters({ filters, units, canSave, busy, apply, describe, onDefaultChange, renderEditor, notify }: {
  filters: PartReminderHistoryFilters;
  units: PartReminderReportUnits;
  canSave: boolean;
  busy: boolean;
  apply: (criteria: PartReminderSavedCriteria) => void;
  describe: DescribeReminderFilters;
  onDefaultChange: (defaultFilter: PartReminderSavedFilter | null) => void;
  renderEditor: (filter: PartReminderSavedFilter, editor: SavedFilterEditor) => ReactNode;
  notify: Notify;
}) {
  const { t } = useI18n();
  const headingId = useId();
  const sharedHeadingId = useId();
  const heading = useRef<HTMLHeadingElement>(null);
  const filterButtons = useRef(new Map<string, HTMLButtonElement>());
  const comparisonFocusId = useRef<string | null>(null);
  const [saved, setSaved] = useState<PartReminderSavedFilter[]>([]);
  const [name, setName] = useState("");
  const [editing, setEditing] = useState<PartReminderSavedFilter | null>(null);
  const [comparingId, setComparingId] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadFailed, setLoadFailed] = useState(false);
  const [loadVersion, setLoadVersion] = useState(0);
  const [updating, setUpdating] = useState(false);
  const [error, setError] = useState("");
  const own = saved.filter((filter) => filter.is_owned);
  const shared = saved.filter((filter) => !filter.is_owned);
  const hasSources = own.some((filter) => filter.source);
  const actionsDisabled = busy || loading || loadFailed || updating || !!editing;

  useLayoutEffect(() => {
    const filterId = comparisonFocusId.current;
    if (comparingId || !filterId) return;
    comparisonFocusId.current = null;
    const button = filterButtons.current.get(filterId);
    if (!button || button.disabled) {
      heading.current?.focus();
      return;
    }
    button.focus({ preventScroll: true });
    const bounds = button.getBoundingClientRect();
    const headerBottom = button.closest(".workspace")?.querySelector(".topbar")?.getBoundingClientRect().bottom ?? 0;
    if (bounds.top < Math.max(0, headerBottom) || bounds.bottom > window.innerHeight ||
      bounds.left < 0 || bounds.right > document.documentElement.clientWidth) {
      button.scrollIntoView({ block: "center", inline: "nearest", behavior: "instant" });
    }
    const highlight = "0 0 0 4px color-mix(in srgb, var(--blue) 55%, transparent)";
    const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    button.animate([
      { boxShadow: highlight },
      { boxShadow: highlight, offset: 0.75 },
      { boxShadow: "0 0 0 4px transparent" },
    ], { duration: 1800, easing: reducedMotion ? "steps(1, end)" : "ease-out" });
  }, [comparingId]);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    void api.partReminderSavedFilters(signal)
      .then((rows) => {
        if (signal.aborted) return;
        setSaved(rows);
        onDefaultChange(rows.find((filter) => filter.is_default) ?? null);
      })
      .catch(() => {
        if (signal.aborted) return;
        setLoadFailed(true);
        onDefaultChange(null);
      })
      .finally(() => { if (!signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [loadVersion, onDefaultChange]);

  useEffect(() => {
    if (!hasSources || loading || loadFailed || editing || updating) return;
    const controller = new AbortController();
    const { signal } = controller;
    let checking = false;
    const check = () => {
      if (document.hidden || checking) return;
      checking = true;
      void api.partReminderSavedFilters(signal).then((rows) => {
        if (signal.aborted) return;
        const sources = new Map(rows.map((row) => [row.id, row.source]));
        setSaved((current) => current.map((row) =>
          row.source && sources.has(row.id) ? { ...row, source: sources.get(row.id) } : row));
      }).catch(() => {}).finally(() => { checking = false; });
    };
    const timer = window.setInterval(check, 30_000);
    document.addEventListener("visibilitychange", check);
    return () => {
      controller.abort();
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", check);
    };
  }, [hasSources, loading, loadFailed, editing, updating]);

  function reloadSavedFilters() {
    setLoading(true);
    setLoadFailed(false);
    setLoadVersion((current) => current + 1);
  }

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
    name: string, criteria: PartReminderHistoryFilters, reportUnits: PartReminderReportUnits,
    source?: PartReminderSavedFilter,
  ) {
    if (!name.trim() || busy || updating || loading || loadFailed) return;
    setUpdating(true);
    setError("");
    const reference = source && !source.is_owned ? { id: source.id, revision: source.revision } : undefined;
    try {
      const id = source?.is_owned ? source.id : undefined;
      const filter = await api.savePartReminderFilter(name.trim(), criteria, reportUnits, id, reference);
      if (id) {
        setSaved((current) => current.map((item) => item.id === filter.id ? filter : item));
        if (filter.is_default) onDefaultChange(filter);
      } else {
        setSaved((current) => [...current, filter]);
      }
      if (source) {
        closeEditor();
        apply(filter.filters);
      } else {
        setName("");
      }
    } catch (err) {
      if (reference && err instanceof ApiError &&
        (err.status === 404 || (err.detail && typeof err.detail === "object" &&
          "code" in err.detail && err.detail.code === "reminder_filter_source_changed"))) {
        closeEditor();
        reloadSavedFilters();
        setError("queue.reminderSourceChanged");
      } else {
        setError(err instanceof ApiError && err.status === 409 ? "queue.reminderFilterNameTaken" : "queue.reminderSaveFilterError");
      }
    } finally {
      setUpdating(false);
    }
  }

  async function remove(filter: PartReminderSavedFilter) {
    setUpdating(true);
    setError("");
    try {
      await api.deletePartReminderSavedFilter(filter.id);
      heading.current?.focus();
      setSaved((current) => current.filter((item) => item.id !== filter.id));
      if (filter.is_default) onDefaultChange(null);
    } catch {
      setError("queue.reminderDeleteFilterError");
    } finally {
      setUpdating(false);
    }
  }

  async function toggleDefault(filter: PartReminderSavedFilter) {
    const isDefault = !filter.is_default;
    setUpdating(true);
    setError("");
    try {
      await api.setPartReminderDefaultFilter(filter.id, isDefault);
      setSaved((current) => current.map((item) => ({
        ...item, is_default: item.id === filter.id ? isDefault : !isDefault && item.is_default,
      })));
      onDefaultChange(isDefault ? { ...filter, is_default: true } : null);
    } catch {
      setError("queue.reminderDefaultFilterError");
    } finally {
      setUpdating(false);
    }
  }

  async function toggleSharing(filter: PartReminderSavedFilter) {
    const isShared = !filter.is_shared;
    setUpdating(true);
    setError("");
    try {
      await api.setPartReminderFilterSharing(filter.id, isShared);
      setSaved((current) => current.map((item) => item.id === filter.id ? { ...item, is_shared: isShared } : item));
    } catch {
      setError("queue.reminderShareFilterError");
    } finally {
      setUpdating(false);
    }
  }

  function closeComparison(discarded: boolean) {
    setComparingId(null);
    if (discarded) notify(t("queue.reminderChangesNotSaved"), "info");
  }

  function finishSourceRefresh(updated: PartReminderSavedFilter, savedChanges?: SavedComparisonChanges) {
    setComparingId(null);
    setError("");
    setSaved((current) => current.map((item) => item.id === updated.id ? updated : item));
    if (updated.is_default) onDefaultChange(updated);
    apply(updated.filters);
    if (savedChanges) {
      notify(t("queue.reminderFilterUpdated"), "success", [
        {
          label: t("queue.reminderFilterUpdatedCount", { count: savedChanges.updated.length }),
          items: savedChanges.updated,
          emptyMessage: t("queue.reminderFilterNoneUpdated"),
        },
        {
          label: t("queue.reminderFilterRemovedCount", { count: savedChanges.removed.length }),
          items: savedChanges.removed,
          emptyMessage: t("queue.reminderFilterNoneRemoved"),
        },
      ]);
    }
  }

  function openComparison(filterId: string) {
    comparisonFocusId.current = filterId;
    setComparingId(filterId);
  }

  return <section className="queue-reminder-saved-filters" aria-labelledby={headingId} aria-busy={loading || updating}>
    <div className="queue-reminder-result-heading">
      <h4 id={headingId} ref={heading} tabIndex={-1}>{t("queue.reminderSavedFilters")}</h4>
      {hasSources && !loadFailed && <button type="button" className="ghost-button" disabled={actionsDisabled}
        onClick={() => { setError(""); reloadSavedFilters(); }}>{t("queue.reminderCheckSources")}</button>}
    </div>
    {loading && <p role="status">{t("common.loading")}</p>}
    {loadFailed && <>
      <p className="inline-warning" role="alert">{t("queue.reminderSavedFiltersLoadError")}</p>
      <button type="button" className="ghost-button" onClick={reloadSavedFilters}>{t("common.refresh")}</button>
    </>}
    {own.length > 0 && <ul>
      {own.map((filter) => <li key={filter.id} className={filter.source ? "queue-reminder-copy" : undefined}>
        <div className="queue-reminder-filter-buttons">
          <button ref={(button) => {
            if (button) filterButtons.current.set(filter.id, button);
            else filterButtons.current.delete(filter.id);
          }} type="button" className="ghost-button" disabled={actionsDisabled}
            onClick={() => { setError(""); apply(filter.filters); }}>
            <span>{filter.name}</span>
            {filter.is_default && <span className="queue-reminder-default-label" aria-hidden="true">
              {t("queue.reminderDefaultFilter")}
            </span>}
          </button>
          <button type="button" className="ghost-button queue-reminder-default-toggle" disabled={actionsDisabled}
            aria-label={t("queue.reminderUseDefaultFilter", { name: filter.name })} aria-pressed={Boolean(filter.is_default)}
            title={t(filter.is_default ? "queue.reminderUnsetDefaultFilter" : "queue.reminderSetDefaultFilter")}
            onClick={() => void toggleDefault(filter)}><Star size={15} aria-hidden="true" /></button>
          <button type="button" className="ghost-button queue-reminder-share-toggle" disabled={actionsDisabled}
            aria-label={t("queue.reminderShareSavedFilter", { name: filter.name })} aria-pressed={filter.is_shared}
            title={t(filter.is_shared ? "queue.reminderUnshareFilter" : "queue.reminderShareFilter")}
            onClick={() => void toggleSharing(filter)}>
            <Users size={15} aria-hidden="true" />
            <span aria-hidden="true">{t(filter.is_shared ? "queue.reminderFilterShared" : "queue.reminderShareFilter")}</span>
          </button>
          <button type="button" className="ghost-button" disabled={actionsDisabled}
            aria-label={t("queue.reminderEditSavedFilter", { name: filter.name })}
            onClick={() => { setError(""); setEditing(filter); }}><Pencil size={15} aria-hidden="true" /></button>
          <button type="button" className="ghost-button" disabled={actionsDisabled}
            aria-label={t("queue.reminderDeleteSavedFilter", { name: filter.name })}
            onClick={() => void remove(filter)}><Trash2 size={15} aria-hidden="true" /></button>
        </div>
        {filter.source && <div className="queue-reminder-source">
          <small>{t("queue.reminderFilterSource", { name: filter.source.name })}</small>
          {filter.source.status === "unavailable" && <small>{t("queue.reminderSourceUnavailable")}</small>}
          {filter.source.status === "updated" && <>
            <small className="queue-reminder-source-update">{t("queue.reminderSourceUpdated")}</small>
            <button type="button" className="ghost-button" disabled={actionsDisabled}
              onClick={() => openComparison(filter.id)}>{t("queue.reminderRefreshFromSource")}</button>
          </>}
        </div>}
      </li>)}
    </ul>}
    {shared.length > 0 && <section className="queue-reminder-shared-filters" aria-labelledby={sharedHeadingId}>
      <h5 id={sharedHeadingId}>{t("queue.reminderSharedFilters")}</h5>
      <ul>
        {shared.map((filter) => <li key={filter.id}>
          <button type="button" className="ghost-button" disabled={actionsDisabled}
            aria-label={t(filter.shared_by ? "queue.reminderApplySharedBy" : "queue.reminderApplySharedFilter", {
              name: filter.name, person: filter.shared_by ?? "",
            })}
            onClick={() => { setError(""); apply(filter.filters); }}>
            <span>{filter.name}</span>
            {filter.shared_by && <small>{filter.shared_by}</small>}
          </button>
          <button type="button" className="ghost-button" disabled={actionsDisabled}
            aria-label={t("queue.reminderCopySharedNamed", { name: filter.name })}
            onClick={() => { setError(""); setEditing(filter); }}>
            <Copy size={15} aria-hidden="true" /> {t("queue.reminderCopyShared")}
          </button>
        </li>)}
      </ul>
    </section>}
    {editing && renderEditor(editing, {
      name: editing.name,
      mode: editing.is_owned ? "edit" : "copy",
      busy: busy || updating,
      cancel: closeEditor,
      save: (name, criteria, reportUnits) => void save(name, criteria, reportUnits, editing),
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
    {comparingId && <PartReminderFilterComparisonDialog filterId={comparingId} describe={describe}
      onClose={closeComparison} onSaved={finishSourceRefresh}
      onUnavailable={reloadSavedFilters} />}
  </section>;
}
