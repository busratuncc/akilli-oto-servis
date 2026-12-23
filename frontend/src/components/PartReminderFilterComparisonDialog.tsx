import { useEffect, useId, useLayoutEffect, useRef, useState, type KeyboardEvent } from "react";

import { api, ApiError } from "../api";
import { useI18n } from "../i18n";
import type { NoticeDetailItem, PartReminderFilterComparison, PartReminderHistoryFilters, PartReminderSavedCriteria, PartReminderSavedFilter } from "../types";

type FilterField = keyof PartReminderHistoryFilters;
type ComparisonView = "all" | "different" | "unselected" | "selected" | "updated" | "removed";
const emptyViewMessages: Record<ComparisonView, string> = {
  all: "queue.reminderComparisonNoDifferences",
  different: "queue.reminderComparisonNoDifferences",
  unselected: "queue.reminderComparisonNoUnselected",
  selected: "queue.reminderComparisonNoSelection",
  updated: "queue.reminderComparisonNoUpdates",
  removed: "queue.reminderComparisonNoRemovals",
};
export type DescribeReminderFilters = (criteria: PartReminderSavedCriteria) => [FilterField, string, string][];
export type SavedComparisonChanges = { updated: NoticeDetailItem[]; removed: NoticeDetailItem[] };

export function PartReminderFilterComparisonDialog({ filterId, describe, onClose, onSaved, onUnavailable }: {
  filterId: string;
  describe: DescribeReminderFilters;
  onClose: (discarded: boolean) => void;
  onSaved: (filter: PartReminderSavedFilter, savedChanges?: SavedComparisonChanges) => void;
  onUnavailable: () => void;
}) {
  const { t } = useI18n();
  const dialogRef = useRef<HTMLDialogElement>(null);
  const allViewButton = useRef<HTMLButtonElement>(null);
  const selectedViewButton = useRef<HTMLButtonElement>(null);
  const unselectedViewButton = useRef<HTMLButtonElement>(null);
  const updatedViewButton = useRef<HTMLButtonElement>(null);
  const removedViewButton = useRef<HTMLButtonElement>(null);
  const returnToComparisonButton = useRef<HTMLButtonElement>(null);
  const discardBody = useRef<HTMLDivElement>(null);
  const cancelButton = useRef<HTMLButtonElement>(null);
  const focusBeforeDiscard = useRef<HTMLElement | null>(null);
  const titleId = useId();
  const discardTitleId = useId();
  const discardDescriptionId = useId();
  const discardListId = useId();
  const [comparison, setComparison] = useState<PartReminderFilterComparison | null>(null);
  const [loadVersion, setLoadVersion] = useState(0);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [stale, setStale] = useState(false);
  const [confirmingDiscard, setConfirmingDiscard] = useState(false);
  const [discardView, setDiscardView] = useState<"all" | "updated" | "removed">("all");
  const [selected, setSelected] = useState<Set<FilterField>>(() => new Set());
  const [clearHistory, setClearHistory] = useState<{ applied: FilterField[][]; undone: FilterField[][] }>({
    applied: [],
    undone: [],
  });
  const [view, setView] = useState<ComparisonView>("all");
  const unavailable = error === "queue.reminderSourceUnavailable";
  const isMac = navigator.platform.startsWith("Mac");
  const shortcutKey = isMac ? "Cmd" : "Ctrl";
  const ariaModifier = isMac ? "Meta" : "Control";
  const saveKey = `${shortcutKey}+Enter`;
  const saveAriaShortcut = `${ariaModifier}+Enter`;

  useEffect(() => {
    const dialog = dialogRef.current;
    dialog?.showModal();
    return () => dialog?.close();
  }, []);

  useLayoutEffect(() => {
    if (confirmingDiscard) {
      returnToComparisonButton.current?.focus();
    } else {
      const previous = focusBeforeDiscard.current;
      focusBeforeDiscard.current = null;
      if (previous) {
        previous.focus();
        if (document.activeElement !== previous) cancelButton.current?.focus();
      }
    }
  }, [confirmingDiscard]);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    void api.previewPartReminderFilterSource(filterId, signal).then((result) => {
      if (!signal.aborted) setComparison(result);
    }).catch((failure) => {
      if (!signal.aborted) setError(failure instanceof ApiError && failure.status === 404
        ? "queue.reminderSourceUnavailable" : "queue.reminderComparisonLoadError");
    });
    return () => controller.abort();
  }, [filterId, loadVersion]);

  function reload() {
    setComparison(null);
    setStale(false);
    setSelected(new Set());
    setClearHistory({ applied: [], undone: [] });
    setError("");
    setLoadVersion((version) => version + 1);
  }

  function close() {
    if (unavailable) onUnavailable();
    onClose(confirmingDiscard);
  }

  function requestClose(trigger?: HTMLElement) {
    if (saving) return;
    if (selected.size === 0) {
      close();
      return;
    }
    const activeElement = trigger ?? document.activeElement;
    focusBeforeDiscard.current = activeElement instanceof HTMLElement && dialogRef.current?.contains(activeElement)
      ? activeElement : cancelButton.current;
    setDiscardView("all");
    setConfirmingDiscard(true);
  }

  function handleEscape() {
    if (confirmingDiscard) {
      if (!saving) setConfirmingDiscard(false);
    } else {
      requestClose();
    }
  }

  async function confirm() {
    if (!comparison || !canConfirm) return;
    setSaving(true);
    setError("");
    try {
      const updated = await api.refreshPartReminderSavedFilter(filterId, comparison, [...selected]);
      dialogRef.current?.close();
      const savedChanges: SavedComparisonChanges | undefined = confirmingDiscard ? { updated: [], removed: [] } : undefined;
      if (savedChanges && updated.revision !== comparison.personal.revision) {
        const savedValues = new Map(describe(updated.filters).map(([field, , value]) => [field, value]));
        for (const { field, label, before, previewChange } of differences) {
          const item = { id: field, label: t(label), before };
          if (previewChange === "removed") savedChanges.removed.push(item);
          if (previewChange === "updated") {
            const after = savedValues.get(field) || (field === "sort" ? defaultSort : notSet);
            savedChanges.updated.push({ ...item, after });
          }
        }
      }
      onSaved(updated, savedChanges);
    } catch (failure) {
      if (failure instanceof ApiError && failure.status === 409) {
        setStale(true);
        setError("queue.reminderComparisonStale");
      } else {
        setError(failure instanceof ApiError && failure.status === 404 ? "queue.reminderSourceUnavailable"
          : failure instanceof ApiError && failure.status === 422 ? "queue.reminderComparisonInvalidSelection"
          : "queue.reminderSourceRefreshError");
      }
    } finally {
      setSaving(false);
    }
  }

  const rows = comparison ? describe(comparison.personal.filters) : [];
  const sourceValues = new Map(comparison ? describe(comparison.source.filters).map(([field, , value]) => [field, value]) : []);
  const notSet = t("queue.reminderComparisonNotSet");
  const defaultSort = t("queue.reminderSortNewest");
  const differences = rows.map(([field, label, before]) => {
    const after = sourceValues.get(field) ?? "";
    const different = before !== after || comparison?.personal.filters[field] !== comparison?.source.filters[field];
    const removesCondition = !after && field !== "sort";
    const previewChange: keyof SavedComparisonChanges | undefined = selected.has(field)
      ? (removesCondition ? "removed" : "updated") : undefined;
    const fallback = field === "sort" ? defaultSort : notSet;
    return { field, label, before: before || fallback, after: after || fallback, different, previewChange, hasValue: Boolean(before || after) };
  }).filter(({ field, hasValue }) => hasValue || field === "sort");
  const changedFields = differences.filter(({ different }) => different).map(({ field }) => field);
  const unselectedCount = changedFields.filter((field) => !selected.has(field)).length;
  const removalCount = differences.filter(({ previewChange }) => previewChange === "removed").length;
  const updateCount = selected.size - removalCount;
  const hasDifferences = changedFields.length > 0;
  const visibleRows = differences.filter(({ field, different, previewChange }) => {
    switch (view) {
      case "different": return different;
      case "unselected": return different && !selected.has(field);
      case "selected": return selected.has(field);
      case "updated":
      case "removed": return previewChange === view;
      case "all": return true;
    }
  });
  const resultViewButton = view === "updated" ? updatedViewButton : view === "removed" ? removedViewButton : null;
  const selectionDisabled = saving || stale || unavailable;
  const canSelectAll = !selectionDisabled && unselectedCount > 0;
  const canClearSelection = !selectionDisabled && (resultViewButton ? visibleRows.length > 0 : selected.size > 0);
  const canConfirm = !selectionDisabled && (!hasDifferences || selected.size > 0);
  const updateLabel = t("queue.reminderComparisonPreview.updatedCount", { count: updateCount });
  const removalLabel = t("queue.reminderComparisonPreview.removedCount", { count: removalCount });
  const discardRows = confirmingDiscard ? differences.filter(({ previewChange }) =>
    previewChange && (discardView === "all" || discardView === previewChange)) : [];
  const undoCount = clearHistory.applied.length;
  const redoCount = clearHistory.undone.length;
  const undoLabel = t("queue.reminderComparisonUndoClear", { count: undoCount });
  const redoLabel = t("queue.reminderComparisonRedoClear", { count: redoCount });
  const lastClearedFields = clearHistory.applied[undoCount - 1];
  const nextClearFields = clearHistory.undone[redoCount - 1];
  const clearedLabel = lastClearedFields
    ? t("queue.reminderComparisonVisibleCleared", { count: lastClearedFields.length })
    : nextClearFields ? t("queue.reminderComparisonClearUndone") : "";

  function removeSelections(fields: FilterField[]) {
    setSelected((current) => {
      const next = new Set(current);
      for (const field of fields) next.delete(field);
      return next;
    });
  }

  function selectAll() {
    setSelected(new Set(changedFields));
    setError("");
  }

  function clearSelection() {
    if (resultViewButton) {
      const fields = visibleRows.map(({ field }) => field);
      resultViewButton.current?.focus();
      removeSelections(fields);
      setClearHistory((history) => ({ applied: [...history.applied, fields], undone: [] }));
    } else {
      setSelected(new Set());
      setClearHistory({ applied: [], undone: [] });
    }
    setError("");
  }

  function restoreClearedSelection() {
    if (!lastClearedFields) return;
    if (undoCount === 1) (resultViewButton ?? allViewButton).current?.focus();
    setSelected((current) => new Set([...current, ...lastClearedFields]));
    setClearHistory((history) => ({
      applied: history.applied.slice(0, -1),
      undone: [...history.undone, lastClearedFields],
    }));
    setError("");
  }

  function repeatClearedSelection() {
    if (!nextClearFields) return;
    if (redoCount === 1) (resultViewButton ?? allViewButton).current?.focus();
    const fields = nextClearFields.filter((field) => selected.has(field));
    removeSelections(fields);
    setClearHistory((history) => ({
      applied: fields.length ? [...history.applied, fields] : history.applied,
      undone: history.undone.slice(0, -1),
    }));
    setError("");
  }

  function handleShortcut(event: KeyboardEvent<HTMLDialogElement>) {
    if (event.key === "Tab" && confirmingDiscard && !event.defaultPrevented) {
      const buttons = discardBody.current?.querySelectorAll<HTMLButtonElement>("button:enabled");
      if (!buttons?.length) {
        event.preventDefault();
        return;
      }

      const first = buttons[0];
      const last = buttons[buttons.length - 1];
      const active = document.activeElement;
      if (active === (event.shiftKey ? first : last) || !Array.from(buttons).some((button) => button === active)) {
        event.preventDefault();
        (event.shiftKey ? last : first).focus();
      }
      return;
    }

    if (event.key === "Escape" && !event.defaultPrevented && !event.nativeEvent.isComposing) {
      event.preventDefault();
      if (!event.repeat) handleEscape();
      return;
    }

    const hasShortcutModifier = isMac ? event.metaKey && !event.ctrlKey : event.ctrlKey && !event.metaKey;
    if (event.defaultPrevented || saving || !hasShortcutModifier ||
      event.altKey || event.nativeEvent.isComposing) return;

    const key = event.key.toLowerCase();
    const isConfirm = key === "enter" && !event.shiftKey;
    const isDiscard = confirmingDiscard && key === "enter" && event.shiftKey;
    if (confirmingDiscard && !isConfirm && !isDiscard) return;
    if (selectionDisabled && !isDiscard) return;
    const isSelectAll = key === "a" && !event.shiftKey;
    const isClearVisible = key === "backspace" && !event.shiftKey && resultViewButton !== null;
    const isUndo = key === "z" && !event.shiftKey;
    const isRedo = (key === "z" && event.shiftKey) || (key === "y" && !event.shiftKey && !isMac);
    if (!isDiscard && !isConfirm && !isSelectAll && !isClearVisible && !isUndo && !isRedo) return;

    const target = event.target;
    if (target instanceof HTMLElement && (target.isContentEditable ||
      target.closest('textarea, input:not([type="checkbox"]), [role="textbox"]'))) return;

    event.preventDefault();
    if (event.repeat) return;
    if (isDiscard) {
      close();
      return;
    }
    if (isConfirm) {
      void confirm();
      return;
    }
    if (isSelectAll) {
      if (canSelectAll) {
        if (view === "unselected") unselectedViewButton.current?.focus();
        selectAll();
      }
      return;
    }
    if (isClearVisible) {
      if (canClearSelection) clearSelection();
      return;
    }
    if (isUndo ? !lastClearedFields : !nextClearFields) return;

    if (target instanceof HTMLInputElement) {
      const viewButton = isUndo ? (view === "unselected" ? unselectedViewButton : null)
        : view === "selected" ? selectedViewButton : resultViewButton;
      viewButton?.current?.focus();
    }

    if (isUndo) restoreClearedSelection();
    else repeatClearedSelection();
  }

  return <dialog ref={dialogRef} className="appointment-dialog queue-reminder-comparison"
    aria-labelledby={confirmingDiscard ? discardTitleId : titleId}
    aria-describedby={confirmingDiscard ? discardDescriptionId : undefined}
    onKeyDown={handleShortcut}
    onCancel={(event) => {
      event.preventDefault();
      handleEscape();
    }}>
    <div className="queue-reminder-comparison-body" hidden={confirmingDiscard}>
      <h3 id={titleId}>{t("queue.reminderComparisonTitle")}</h3>
      {comparison && <>
        <p>{t("queue.reminderConfirmSourceRefresh")}</p>
        <p className="sr-only" role="status">
          {t("queue.reminderComparisonCounts", {
            different: changedFields.length, unselected: unselectedCount, selected: selected.size,
          })}
          {" · "}{updateLabel}{" · "}{removalLabel}
          {clearedLabel && <>{" · "}{clearedLabel}</>}
          {" · "}{undoLabel}{" · "}{redoLabel}
        </p>
        <div className="queue-reminder-comparison-actions queue-reminder-comparison-views" role="group"
          aria-label={t("queue.reminderComparisonView")}>
          <button ref={allViewButton} type="button" className="ghost-button" aria-pressed={view === "all"} onClick={() => setView("all")}>
            {t("common.all")}
          </button>
          <button type="button" className="ghost-button" aria-pressed={view === "different"} onClick={() => setView("different")}>
            {t("queue.reminderComparisonDifferentCount", { count: changedFields.length })}
          </button>
          <button ref={unselectedViewButton} type="button" className="ghost-button" aria-pressed={view === "unselected"}
            onClick={() => setView("unselected")}>
            {t("queue.reminderComparisonUnselectedCount", { count: unselectedCount })}
          </button>
          <button ref={selectedViewButton} type="button" className="ghost-button" aria-pressed={view === "selected"}
            onClick={() => setView("selected")}>
            {t("queue.reminderComparisonSelectedCount", { count: selected.size })}
          </button>
        </div>
        {hasDifferences && <div className="queue-reminder-comparison-actions">
          <div className="queue-reminder-comparison-shortcut">
            <button type="button" className="ghost-button" aria-keyshortcuts={isMac ? "Meta+A" : "Control+A"}
              disabled={!canSelectAll} onClick={selectAll}>
              {t("queue.reminderComparisonSelectAll")}
            </button>
            <kbd aria-hidden="true">{isMac ? "Cmd+A" : "Ctrl+A"}</kbd>
          </div>
          <div className="queue-reminder-comparison-shortcut">
            <button type="button" className="ghost-button"
              aria-keyshortcuts={resultViewButton ? (isMac ? "Meta+Backspace" : "Control+Backspace") : undefined}
              disabled={!canClearSelection} onClick={clearSelection}>
              {t(resultViewButton ? "queue.reminderComparisonClearVisibleSelection" : "queue.reminderComparisonClearSelection")}
            </button>
            {resultViewButton && <kbd aria-hidden="true">{isMac ? "Cmd+Delete" : "Ctrl+Backspace"}</kbd>}
          </div>
        </div>}
        {clearedLabel && <div className="queue-reminder-comparison-actions queue-reminder-comparison-undo">
          <p>{clearedLabel}</p>
          <div className="queue-reminder-comparison-actions">
            <div className="queue-reminder-comparison-shortcut">
              <button type="button" className="ghost-button" aria-keyshortcuts={isMac ? "Meta+Z" : "Control+Z"}
                disabled={selectionDisabled || !lastClearedFields}
                onClick={restoreClearedSelection}>{undoLabel}</button>
              <kbd aria-hidden="true">{isMac ? "Cmd+Z" : "Ctrl+Z"}</kbd>
            </div>
            <div className="queue-reminder-comparison-shortcut">
              <button type="button" className="ghost-button" aria-keyshortcuts={isMac ? "Meta+Shift+Z" : "Control+Y Control+Shift+Z"}
                disabled={selectionDisabled || !nextClearFields}
                onClick={repeatClearedSelection}>{redoLabel}</button>
              <div className="queue-reminder-comparison-keys" aria-hidden="true">
                {isMac ? <kbd>Cmd+Shift+Z</kbd> : <><kbd>Ctrl+Y</kbd><kbd>Ctrl+Shift+Z</kbd></>}
              </div>
            </div>
          </div>
        </div>}
        <div className="queue-reminder-comparison-summary" role="group" aria-label={t("queue.reminderComparisonPreviewView")}>
          <button ref={updatedViewButton} type="button" className="ghost-button" data-change="updated"
            aria-pressed={view === "updated"} onClick={() => setView("updated")}>{updateLabel}</button>
          <button ref={removedViewButton} type="button" className="ghost-button" data-change="removed"
            aria-pressed={view === "removed"} onClick={() => setView("removed")}>{removalLabel}</button>
        </div>
        <table className="queue-reminder-comparison-table">
          <thead>
            <tr>
              <th scope="col">{t("queue.reminderComparisonCriterion")}</th>
              <th scope="col" className="queue-reminder-comparison-select">{t("queue.reminderComparisonSelect")}</th>
              <th scope="col">{t("queue.reminderComparisonCopy")}<small>{comparison.personal.name}</small></th>
              <th scope="col">{t("queue.reminderComparisonSource")}<small>{comparison.source.name}</small></th>
              <th scope="col" className="queue-reminder-comparison-preview">{t("queue.reminderComparisonPreview")}</th>
            </tr>
          </thead>
          <tbody>
            {visibleRows.map(({ field, label, before, after, different, previewChange }) => {
              const checked = selected.has(field);
              return <tr key={field}
                  className={different ? "queue-reminder-comparison-difference" : undefined}>
                <th scope="row">{t(label)}{different && <small>{t("queue.reminderComparisonChanged")}</small>}</th>
                <td className="queue-reminder-comparison-select">
                  {different && <input type="checkbox" aria-label={t("queue.reminderComparisonSelectField", { field: t(label) })}
                    checked={checked} disabled={selectionDisabled}
                    onChange={(event) => {
                      const checked = event.currentTarget.checked;
                      if (!checked && view === "selected") selectedViewButton.current?.focus();
                      if (!checked && view === "updated") updatedViewButton.current?.focus();
                      if (!checked && view === "removed") removedViewButton.current?.focus();
                      if (checked && view === "unselected") unselectedViewButton.current?.focus();
                      setSelected((current) => {
                        const next = new Set(current);
                        if (checked) next.add(field);
                        else next.delete(field);
                        return next;
                      });
                      setError("");
                    }} />}
                </td>
                <td>{before}</td>
                <td>{after}</td>
                <td className="queue-reminder-comparison-preview" data-change={previewChange}>
                  <span>{checked ? after : before}</span>
                  {previewChange && <small>{t(`queue.reminderComparisonPreview.${previewChange}`)}</small>}
                </td>
              </tr>;
            })}
            {visibleRows.length === 0 && <tr><td colSpan={5}>{t(emptyViewMessages[view])}</td></tr>}
          </tbody>
        </table>
        {!hasDifferences && view === "all" && <p>{t("queue.reminderComparisonNoDifferences")}</p>}
      </>}
      {!comparison && !error && <p role="status">{t("common.loading")}</p>}
      {error && <p className="inline-warning" role="alert">{t(error)}</p>}
      <div className="appointment-dialog-actions">
        <div className="queue-reminder-comparison-shortcut">
          <button ref={cancelButton} type="button" className="ghost-button" aria-keyshortcuts="Escape" disabled={saving}
            onClick={(event) => requestClose(event.currentTarget)}>{t("common.cancel")}</button>
          <kbd aria-hidden="true">Esc</kbd>
        </div>
        {(stale || (!comparison && !!error && !unavailable)) &&
          <button type="button" className="secondary-button" onClick={reload}>{t("queue.reminderReloadComparison")}</button>}
        {comparison && !stale && !unavailable && <div className="queue-reminder-comparison-shortcut">
          <button type="button" className="primary-button" aria-keyshortcuts={saveAriaShortcut}
            disabled={!canConfirm} onClick={() => void confirm()}>{t("queue.reminderApproveSourceRefresh")}</button>
          <kbd aria-hidden="true">{saveKey}</kbd>
        </div>}
      </div>
    </div>
    {confirmingDiscard && <div ref={discardBody} className="queue-reminder-comparison-body">
      <h3 id={discardTitleId}>{t("queue.reminderDiscardTitle")}</h3>
      <p id={discardDescriptionId}>{t("queue.reminderConfirmDiscardSelection", { count: selected.size })}</p>
      <div className="queue-reminder-comparison-summary" role="group" aria-label={t("queue.reminderDiscardView")}>
        <button type="button" className="ghost-button" aria-pressed={discardView === "all"} aria-controls={discardListId}
          onClick={() => setDiscardView("all")}>{t("common.all")}</button>
        <button type="button" className="ghost-button" data-change="updated" aria-pressed={discardView === "updated"}
          aria-controls={discardListId} onClick={() => setDiscardView("updated")}>{updateLabel}</button>
        <button type="button" className="ghost-button" data-change="removed" aria-pressed={discardView === "removed"}
          aria-controls={discardListId} onClick={() => setDiscardView("removed")}>{removalLabel}</button>
      </div>
      <div id={discardListId}>
        {discardRows.length > 0 ? <ul className="queue-reminder-comparison-discard-list">
          {discardRows.map(({ field, label, before, after, previewChange }) => <li key={field} data-change={previewChange}>
            <span>{t(label)}</span>
            <span className="queue-reminder-comparison-discard-badge" data-change={previewChange}>
              {t(`queue.reminderComparisonPreview.${previewChange}`)}
            </span>
            <dl className="queue-reminder-comparison-discard-values">
              <div><dt>{t("common.previousValue")}</dt><dd className="queue-reminder-comparison-discard-old">{before}</dd></div>
              <div><dt>{t("common.newValue")}</dt><dd className="queue-reminder-comparison-discard-new">{after}</dd></div>
            </dl>
          </li>)}
        </ul> : <p>{t(emptyViewMessages[discardView])}</p>}
      </div>
      {error && <p className="inline-warning" role="alert">{t(error)}</p>}
      <div className="appointment-dialog-actions queue-reminder-comparison-discard-actions">
        <div className="queue-reminder-comparison-shortcut">
          <button ref={returnToComparisonButton} type="button" className="ghost-button" aria-keyshortcuts="Escape" disabled={saving}
            onClick={handleEscape}>{t("queue.reminderReturnToComparison")}</button>
          <kbd aria-hidden="true">Esc</kbd>
        </div>
        <div className="queue-reminder-comparison-shortcut">
          <button type="button" className="ghost-button" aria-keyshortcuts={`${ariaModifier}+Shift+Enter`}
            disabled={saving} onClick={close}>{t("queue.reminderExitWithoutSaving")}</button>
          <kbd aria-hidden="true">{shortcutKey}+Shift+Enter</kbd>
        </div>
        <div className="queue-reminder-comparison-shortcut">
          <button type="button" className="primary-button" aria-keyshortcuts={saveAriaShortcut}
            disabled={!canConfirm} onClick={() => void confirm()}>{t(saving ? "common.saving" : "queue.reminderSaveAndExit")}</button>
          <kbd aria-hidden="true">{saveKey}</kbd>
        </div>
      </div>
    </div>}
  </dialog>;
}
