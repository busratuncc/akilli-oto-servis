import { Bookmark, Pencil, Star, Trash2, X } from "lucide-react";
import { useEffect, useId, useRef, useState, type FormEvent } from "react";

import { ApiError } from "../api";
import { customerApi, type CustomerNoticeFilters, type CustomerNoticeSavedFilter } from "../customerPortal";
import { useI18n } from "../i18n";

const undoDismissDurationSeconds = 5;
const millisecondsPerSecond = 1000;
const undoDismissDurationMs = undoDismissDurationSeconds * millisecondsPerSecond;

export function CustomerNoticeSavedFilters({
  historyOpen, appliedPresetId, dismissedPresetId, filters, canSave, onApply, onApplyDefault, onClearFilters, onDismissApplied,
  onDismissalExpired,
}: {
  historyOpen: boolean;
  appliedPresetId?: string;
  dismissedPresetId?: string;
  filters: CustomerNoticeFilters;
  canSave: boolean;
  onApply: (filters: CustomerNoticeFilters, presetId?: string) => void;
  onApplyDefault: (filters: CustomerNoticeFilters, presetId: string) => void;
  onClearFilters: () => void;
  onDismissApplied: (id: string) => void;
  onDismissalExpired: (id: string) => void;
}) {
  const { t } = useI18n();
  const nameId = useId();
  const deletePromptId = useId();
  const summary = useRef<HTMLElement>(null);
  const cancelDelete = useRef<HTMLButtonElement>(null);
  const undoDismiss = useRef<HTMLButtonElement>(null);
  const undoFeedback = useRef<HTMLDivElement>(null);
  const undoStatus = useRef<HTMLSpanElement>(null);
  const [saved, setSaved] = useState<CustomerNoticeSavedFilter[]>();
  const [name, setName] = useState("");
  const [editing, setEditing] = useState<{ id: string; previousFilters: CustomerNoticeFilters; previousPresetId?: string }>();
  const [saving, setSaving] = useState(false);
  const [changingDefault, setChangingDefault] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState<CustomerNoticeSavedFilter>();
  const [deleting, setDeleting] = useState(false);
  const [loadAttempt, setLoadAttempt] = useState(0);
  const [loadError, setLoadError] = useState(false);
  const [saveError, setSaveError] = useState("");
  const [message, setMessage] = useState<{ key: string; name: string }>();
  const [undoSecondsLeft, setUndoSecondsLeft] = useState(undoDismissDurationSeconds);
  const [undoPaused, setUndoPaused] = useState(false);
  const handledOpening = useRef(false);
  const busy = saving || changingDefault || Boolean(confirmDelete);
  const appliedPreset = saved?.find((item) => item.id === appliedPresetId);
  const dismissedPreset = saved?.find((item) => item.id === dismissedPresetId);

  useEffect(() => {
    const controller = new AbortController();
    void customerApi.savedNoticeFilters(controller.signal).then((filters) => {
      if (!controller.signal.aborted) setSaved(filters);
    }).catch(() => {
      if (!controller.signal.aborted) setLoadError(true);
    });
    return () => controller.abort();
  }, [loadAttempt]);

  useEffect(() => {
    if (confirmDelete) cancelDelete.current?.focus();
  }, [confirmDelete]);

  useEffect(() => {
    const feedback = undoFeedback.current;
    const undoButton = undoDismiss.current;
    const status = undoStatus.current;
    if (!dismissedPresetId || !feedback || !undoButton || !status) return;
    status.focus({ preventScroll: true });
    const presetId = dismissedPresetId;
    let deadline = performance.now() + undoDismissDurationMs;
    let pausedRemaining: number | undefined;
    let mouseOverFeedback = window.matchMedia("(hover: hover)").matches && feedback.matches(":hover");
    let keyboardOnUndo = false;
    let timeout = window.setTimeout(tick, millisecondsPerSecond);

    function tick() {
      const remaining = deadline - performance.now();
      if (remaining <= 0) {
        if (undoFeedback.current?.contains(document.activeElement)) summary.current?.focus({ preventScroll: true });
        onDismissalExpired(presetId);
        return;
      }
      const seconds = Math.ceil(remaining / millisecondsPerSecond);
      setUndoSecondsLeft(seconds);
      timeout = window.setTimeout(tick, Math.ceil(remaining - (seconds - 1) * millisecondsPerSecond));
    }

    function pause() {
      if (pausedRemaining !== undefined) return;
      window.clearTimeout(timeout);
      const remaining = deadline - performance.now();
      if (remaining <= 0) {
        tick();
        return;
      }
      pausedRemaining = remaining;
      setUndoSecondsLeft(Math.ceil(remaining / millisecondsPerSecond));
      setUndoPaused(true);
    }

    function resume() {
      if (pausedRemaining === undefined) return;
      deadline = performance.now() + pausedRemaining;
      pausedRemaining = undefined;
      setUndoPaused(false);
      tick();
    }

    function updatePause() {
      if (mouseOverFeedback || keyboardOnUndo) pause();
      else resume();
    }

    function updateHover(event: PointerEvent) {
      if (event.pointerType !== "mouse") return;
      mouseOverFeedback = event.type === "pointerenter";
      updatePause();
    }

    function updateUndoFocus(event: FocusEvent) {
      keyboardOnUndo = event.type === "focus" && undoButton?.matches(":focus-visible") === true;
      updatePause();
    }

    feedback.addEventListener("pointerenter", updateHover);
    feedback.addEventListener("pointerleave", updateHover);
    undoButton.addEventListener("focus", updateUndoFocus);
    undoButton.addEventListener("blur", updateUndoFocus);
    updatePause();
    return () => {
      window.clearTimeout(timeout);
      feedback.removeEventListener("pointerenter", updateHover);
      feedback.removeEventListener("pointerleave", updateHover);
      undoButton.removeEventListener("focus", updateUndoFocus);
      undoButton.removeEventListener("blur", updateUndoFocus);
    };
  }, [dismissedPresetId, onDismissalExpired]);

  useEffect(() => {
    if (!historyOpen) {
      handledOpening.current = false;
      return;
    }
    if (!saved || handledOpening.current) return;
    handledOpening.current = true;
    const defaultFilter = saved.find((item) => item.is_default);
    if (defaultFilter && !editing) onApplyDefault(defaultFilter.filters, defaultFilter.id);
  }, [historyOpen, saved, editing, onApplyDefault]);

  async function changeDefault(item: CustomerNoticeSavedFilter) {
    const isDefault = !item.is_default;
    setChangingDefault(true);
    setMessage(undefined);
    setSaveError("");
    try {
      await customerApi.setDefaultNoticeFilter(item.id, isDefault);
      setSaved((current) => current?.map((filter) => filter.id === item.id
        ? { ...filter, is_default: isDefault }
        : isDefault && filter.is_default ? { ...filter, is_default: false } : filter));
      setMessage({ key: isDefault ? "customer.noticeDefaultSet" : "customer.noticeDefaultRemoved", name: item.name });
    } catch (problem) {
      setSaveError(problem instanceof ApiError && problem.status === 401
        ? "customer.sessionExpired" : "customer.noticeDefaultFailed");
    } finally {
      setChangingDefault(false);
    }
  }

  async function remove(item: CustomerNoticeSavedFilter) {
    if (deleting) return;
    setDeleting(true);
    setSaveError("");
    try {
      await customerApi.deleteNoticeFilter(item.id).catch((problem: unknown) => {
        if (!(problem instanceof ApiError && problem.status === 404)) throw problem;
      });
      setSaved((current) => current?.filter((filter) => filter.id !== item.id));
      if (item.is_default) onClearFilters();
      setConfirmDelete(undefined);
      setMessage({ key: "customer.noticeFilterDeleted", name: item.name });
      summary.current?.focus();
    } catch (problem) {
      setSaveError(problem instanceof ApiError && problem.status === 401
        ? "customer.sessionExpired" : "customer.noticeFilterDeleteFailed");
    } finally {
      setDeleting(false);
    }
  }

  function edit(item: CustomerNoticeSavedFilter) {
    setEditing({ id: item.id, previousFilters: filters, previousPresetId: appliedPresetId });
    setName(item.name);
    setSaveError("");
    setMessage(undefined);
    onApply(item.filters, item.id);
  }

  function cancelEdit() {
    if (!editing) return;
    onApply(editing.previousFilters, editing.previousPresetId);
    setEditing(undefined);
    setName("");
    setSaveError("");
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const trimmedName = name.trim();
    if (!saved || !canSave || !trimmedName || busy) return;
    setSaving(true);
    setSaveError("");
    setMessage(undefined);
    try {
      const result = editing
        ? await customerApi.updateNoticeFilter(editing.id, trimmedName, filters)
        : await customerApi.saveNoticeFilter(trimmedName, filters);
      setSaved((current) => editing
        ? current?.map((item) => item.id === result.id ? result : item)
        : [result, ...(current ?? [])]);
      setName("");
      setEditing(undefined);
      setMessage({ key: editing ? "customer.noticeFilterUpdated" : "customer.noticeFilterSaved", name: result.name });
    } catch (problem) {
      setSaveError(problem instanceof ApiError && problem.status === 409 ? "customer.noticeFilterNameTaken" :
        problem instanceof ApiError && problem.status === 401 ? "customer.sessionExpired" : "customer.noticeFilterSaveFailed");
    } finally {
      setSaving(false);
    }
  }

  const savedFilters = <details className="customer-notice-presets">
    <summary ref={summary}><Bookmark size={15} aria-hidden="true" />{t("customer.savedNoticeFilters")}</summary>
    {saved?.length ? <div className="customer-notice-preset-list" role="group" aria-label={t("customer.applyNoticeFilters")}>
      {saved.map((item) => <div key={item.id} className="customer-notice-preset-row">
        <button type="button" className="ghost-button customer-notice-action" disabled={busy || Boolean(editing)}
          onClick={() => { onApply(item.filters, item.id); setMessage(undefined); setSaveError(""); }}>
          {item.name}
        </button>
        <button type="button" className="ghost-button customer-notice-action" disabled={busy || Boolean(editing)}
          aria-label={t("customer.editNamedNoticeFilter", { name: item.name })} onClick={() => edit(item)}>
          <Pencil size={14} aria-hidden="true" />
        </button>
        <button type="button" className="ghost-button customer-notice-action" disabled={busy || Boolean(editing)}
          aria-label={t("customer.setNamedNoticeDefault", { name: item.name })} aria-pressed={item.is_default}
          title={t(item.is_default ? "customer.removeNoticeDefault" : "customer.setNoticeDefault")}
          onClick={() => void changeDefault(item)}>
          <Star size={14} fill={item.is_default ? "currentColor" : "none"} aria-hidden="true" />
        </button>
        <button type="button" className="ghost-button customer-notice-action" disabled={busy || Boolean(editing)}
          aria-label={t("customer.deleteNamedNoticeFilter", { name: item.name })} title={t("customer.deleteNoticeFilter")}
          onClick={() => { setConfirmDelete(item); setMessage(undefined); setSaveError(""); }}>
          <Trash2 size={14} aria-hidden="true" />
        </button>
      </div>)}
    </div> : <p role={loadError ? "alert" : "status"}>{t(loadError ? "customer.noticeFiltersLoadFailed" :
      saved ? "customer.noSavedNoticeFilters" : "common.loading")}</p>}
    {loadError && <button type="button" className="ghost-button customer-notice-action"
      onClick={() => { setLoadError(false); setLoadAttempt((attempt) => attempt + 1); }}>
      {t("customer.retryNoticeFilters")}
    </button>}
    {confirmDelete && <div className="customer-notice-delete-confirm" role="group" aria-labelledby={deletePromptId}>
      <p id={deletePromptId}>{t(confirmDelete.is_default ? "customer.confirmDeleteDefaultNoticeFilter" :
        "customer.confirmDeleteNoticeFilter", { name: confirmDelete.name })}</p>
      <div className="customer-notice-preset-list">
        <button ref={cancelDelete} type="button" className="ghost-button customer-notice-action" disabled={deleting}
          onClick={() => { setConfirmDelete(undefined); setSaveError(""); summary.current?.focus(); }}>
          {t("common.cancel")}
        </button>
        <button type="button" className="primary-button customer-notice-action" disabled={deleting}
          onClick={() => void remove(confirmDelete)}>{t("customer.deleteNoticeFilter")}</button>
      </div>
    </div>}
    {saved && (canSave || editing) && <form onSubmit={(event) => void save(event)}>
      {editing && <p className="customer-notice-edit-help">{t("customer.editNoticeFilterHelp")}</p>}
      <div className="customer-notice-field">
        <label htmlFor={nameId}>{t("customer.noticeFilterName")}</label>
        <input id={nameId} value={name} maxLength={80} disabled={saving || Boolean(confirmDelete)}
          onChange={(event) => { setName(event.target.value); setSaveError(""); setMessage(undefined); }} />
      </div>
      <div className="customer-notice-preset-list">
        <button type="submit" className="ghost-button customer-notice-action" disabled={busy || !canSave || !name.trim()}>
          {t(saving ? "common.saving" : editing ? "customer.updateNoticeFilter" : "customer.saveNoticeFilter")}
        </button>
        {editing && <button type="button" className="ghost-button customer-notice-action" disabled={saving} onClick={cancelEdit}>
          {t("common.cancel")}
        </button>}
      </div>
    </form>}
    {saveError && <p className="inline-warning" role="alert">{t(saveError)}</p>}
    {message && <p role="status">{t(message.key, { name: message.name })}</p>}
  </details>;

  return <>
    <div className={appliedPreset ? "customer-notice-applied-filter" : undefined}>
      {appliedPreset && <Bookmark size={15} aria-hidden="true" />}
      <span role="status">{appliedPreset && t("customer.appliedNoticeFilter", { name: appliedPreset.name })}</span>
      {appliedPreset && <button type="button" className="icon-button customer-notice-clear-applied" disabled={busy}
        aria-label={t("customer.clearAppliedNoticeFilter")} title={t("customer.clearAppliedNoticeFilter")}
        onClick={() => {
          setUndoSecondsLeft(undoDismissDurationSeconds);
          setUndoPaused(false);
          onDismissApplied(appliedPreset.id);
        }}>
        <X size={15} aria-hidden="true" />
      </button>}
    </div>
    <div ref={undoFeedback} className={dismissedPreset ? "customer-notice-filter-feedback" : undefined}>
      <span ref={undoStatus} role="status" tabIndex={-1}>
        {dismissedPreset && t("customer.noticeFilterDismissed", { name: dismissedPreset.name })}
      </span>
      {dismissedPreset && <div className="customer-notice-undo-actions">
        <button ref={undoDismiss} type="button" className="ghost-button customer-notice-action" disabled={busy}
          onClick={() => { onApply(dismissedPreset.filters, dismissedPreset.id); summary.current?.focus({ preventScroll: true }); }}>
          {t("customer.undoNoticeFilterDismiss")}
        </button>
        <span role="timer" aria-label={t("customer.noticeFilterUndoTimeLeft")}>
          {t("customer.noticeFilterUndoSeconds", { seconds: undoSecondsLeft })}
        </span>
      </div>}
      {dismissedPreset && <div className="customer-notice-undo-track" aria-hidden="true">
        <div className="customer-notice-undo-fill" style={{
          animationDuration: `${undoDismissDurationMs}ms`,
          animationPlayState: undoPaused ? "paused" : "running",
          transform: `scaleX(${undoSecondsLeft / undoDismissDurationSeconds})`,
        }} />
      </div>}
    </div>
    {savedFilters}
  </>;
}
