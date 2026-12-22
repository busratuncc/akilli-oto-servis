import { useEffect, useId, useRef, useState } from "react";

import { api, ApiError } from "../api";
import { useI18n } from "../i18n";
import type { PartReminderFilterComparison, PartReminderHistoryFilters, PartReminderSavedCriteria, PartReminderSavedFilter } from "../types";

type FilterField = keyof PartReminderHistoryFilters;
export type DescribeReminderFilters = (criteria: PartReminderSavedCriteria) => [FilterField, string, string][];

export function PartReminderFilterComparisonDialog({ filterId, describe, onClose, onSaved, onUnavailable }: {
  filterId: string;
  describe: DescribeReminderFilters;
  onClose: () => void;
  onSaved: (filter: PartReminderSavedFilter) => void;
  onUnavailable: () => void;
}) {
  const { t } = useI18n();
  const dialogRef = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const [comparison, setComparison] = useState<PartReminderFilterComparison | null>(null);
  const [loadVersion, setLoadVersion] = useState(0);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [stale, setStale] = useState(false);
  const [selected, setSelected] = useState<Set<FilterField>>(() => new Set());
  const unavailable = error === "queue.reminderSourceUnavailable";

  useEffect(() => {
    const dialog = dialogRef.current;
    dialog?.showModal();
    return () => dialog?.close();
  }, []);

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
    setError("");
    setLoadVersion((version) => version + 1);
  }

  function close() {
    if (saving) return;
    if (unavailable) onUnavailable();
    onClose();
  }

  async function confirm() {
    if (!comparison || !canConfirm) return;
    setSaving(true);
    setError("");
    try {
      const updated = await api.refreshPartReminderSavedFilter(filterId, comparison, [...selected]);
      dialogRef.current?.close();
      onSaved(updated);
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
  const differences = rows.map(([field, label, before]) => {
    const after = sourceValues.get(field) ?? "";
    const different = before !== after || comparison?.personal.filters[field] !== comparison?.source.filters[field];
    return { field, label, before, after, different };
  }).filter(({ field, before, after }) => before || after || field === "sort");
  const changedFields = differences.filter(({ different }) => different).map(({ field }) => field);
  const hasDifferences = changedFields.length > 0;
  const selectionDisabled = saving || stale || unavailable;
  const canConfirm = !selectionDisabled && (!hasDifferences || selected.size > 0);
  const notSet = t("queue.reminderComparisonNotSet");

  return <dialog ref={dialogRef} className="appointment-dialog queue-reminder-comparison" aria-labelledby={titleId}
    onCancel={(event) => { event.preventDefault(); close(); }}>
    <div className="queue-reminder-comparison-body">
      <h3 id={titleId}>{t("queue.reminderComparisonTitle")}</h3>
      {comparison && <>
        <p>{t("queue.reminderConfirmSourceRefresh")}</p>
        <p className="queue-reminder-comparison-counts" role="status">
          {t("queue.reminderComparisonCounts", { different: changedFields.length, selected: selected.size })}
        </p>
        {hasDifferences && <div className="queue-reminder-comparison-actions">
          <button type="button" className="ghost-button"
            disabled={selectionDisabled || changedFields.every((field) => selected.has(field))}
            onClick={() => { setSelected(new Set(changedFields)); setError(""); }}>
            {t("queue.reminderComparisonSelectAll")}
          </button>
          <button type="button" className="ghost-button" disabled={selectionDisabled || selected.size === 0}
            onClick={() => { setSelected(new Set()); setError(""); }}>
            {t("queue.reminderComparisonClearSelection")}
          </button>
        </div>}
        <table className="queue-reminder-comparison-table">
          <thead>
            <tr>
              <th scope="col">{t("queue.reminderComparisonCriterion")}</th>
              <th scope="col" className="queue-reminder-comparison-select">{t("queue.reminderComparisonSelect")}</th>
              <th scope="col">{t("queue.reminderComparisonCopy")}<small>{comparison.personal.name}</small></th>
              <th scope="col">{t("queue.reminderComparisonSource")}<small>{comparison.source.name}</small></th>
            </tr>
          </thead>
          <tbody>
            {differences.map(({ field, label, before, after, different }) => <tr key={field}
              className={different ? "queue-reminder-comparison-difference" : undefined}>
              <th scope="row">{t(label)}{different && <small>{t("queue.reminderComparisonChanged")}</small>}</th>
              <td className="queue-reminder-comparison-select">
                {different && <input type="checkbox" aria-label={t("queue.reminderComparisonSelectField", { field: t(label) })}
                  checked={selected.has(field)} disabled={selectionDisabled}
                  onChange={(event) => {
                    const checked = event.currentTarget.checked;
                    setSelected((current) => {
                      const next = new Set(current);
                      if (checked) next.add(field);
                      else next.delete(field);
                      return next;
                    });
                    setError("");
                  }} />}
              </td>
              <td>{before || (field === "sort" ? t("queue.reminderSortNewest") : notSet)}</td>
              <td>{after || (field === "sort" ? t("queue.reminderSortNewest") : notSet)}</td>
            </tr>)}
          </tbody>
        </table>
        {!hasDifferences && <p>{t("queue.reminderComparisonNoDifferences")}</p>}
      </>}
      {!comparison && !error && <p role="status">{t("common.loading")}</p>}
      {error && <p className="inline-warning" role="alert">{t(error)}</p>}
      <div className="appointment-dialog-actions">
        <button type="button" className="ghost-button" disabled={saving} onClick={close}>{t("common.cancel")}</button>
        {(stale || (!comparison && !!error && !unavailable)) &&
          <button type="button" className="secondary-button" onClick={reload}>{t("queue.reminderReloadComparison")}</button>}
        {comparison && !stale && !unavailable && <button type="button" className="primary-button" disabled={!canConfirm}
          onClick={() => void confirm()}>{t("queue.reminderApproveSourceRefresh")}</button>}
      </div>
    </div>
  </dialog>;
}
