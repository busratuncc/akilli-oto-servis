import { Bookmark, Pencil } from "lucide-react";
import { useEffect, useId, useState, type FormEvent } from "react";

import { ApiError } from "../api";
import { customerApi, type CustomerNoticeFilters, type CustomerNoticeSavedFilter } from "../customerPortal";
import { useI18n } from "../i18n";

export function CustomerNoticeSavedFilters({ filters, canSave, onApply }: {
  filters: CustomerNoticeFilters;
  canSave: boolean;
  onApply: (filters: CustomerNoticeFilters) => void;
}) {
  const { t } = useI18n();
  const nameId = useId();
  const [saved, setSaved] = useState<CustomerNoticeSavedFilter[]>();
  const [name, setName] = useState("");
  const [editing, setEditing] = useState<{ id: string; previousFilters: CustomerNoticeFilters }>();
  const [saving, setSaving] = useState(false);
  const [loadAttempt, setLoadAttempt] = useState(0);
  const [loadError, setLoadError] = useState(false);
  const [saveError, setSaveError] = useState("");
  const [message, setMessage] = useState<{ key: string; name: string }>();

  useEffect(() => {
    const controller = new AbortController();
    void customerApi.savedNoticeFilters(controller.signal).then((filters) => {
      if (!controller.signal.aborted) setSaved(filters);
    }).catch(() => {
      if (!controller.signal.aborted) setLoadError(true);
    });
    return () => controller.abort();
  }, [loadAttempt]);

  function edit(item: CustomerNoticeSavedFilter) {
    setEditing({ id: item.id, previousFilters: filters });
    setName(item.name);
    setSaveError("");
    setMessage(undefined);
    onApply(item.filters);
  }

  function cancelEdit() {
    if (!editing) return;
    onApply(editing.previousFilters);
    setEditing(undefined);
    setName("");
    setSaveError("");
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const trimmedName = name.trim();
    if (!saved || !canSave || !trimmedName || saving) return;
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

  return <details className="customer-notice-presets">
    <summary><Bookmark size={15} aria-hidden="true" />{t("customer.savedNoticeFilters")}</summary>
    {saved?.length ? <div className="customer-notice-preset-list" role="group" aria-label={t("customer.applyNoticeFilters")}>
      {saved.map((item) => <div key={item.id} className="customer-notice-preset-row">
        <button type="button" className="ghost-button customer-notice-action" disabled={saving || Boolean(editing)}
          onClick={() => { onApply(item.filters); setMessage(undefined); setSaveError(""); }}>
          {item.name}
        </button>
        <button type="button" className="ghost-button customer-notice-action" disabled={saving || Boolean(editing)}
          aria-label={t("customer.editNamedNoticeFilter", { name: item.name })} onClick={() => edit(item)}>
          <Pencil size={14} aria-hidden="true" />
        </button>
      </div>)}
    </div> : <p role={loadError ? "alert" : "status"}>{t(loadError ? "customer.noticeFiltersLoadFailed" :
      saved ? "customer.noSavedNoticeFilters" : "common.loading")}</p>}
    {loadError && <button type="button" className="ghost-button customer-notice-action"
      onClick={() => { setLoadError(false); setLoadAttempt((attempt) => attempt + 1); }}>
      {t("customer.retryNoticeFilters")}
    </button>}
    {saved && (canSave || editing) && <form onSubmit={(event) => void save(event)}>
      {editing && <p className="customer-notice-edit-help">{t("customer.editNoticeFilterHelp")}</p>}
      <div className="customer-notice-field">
        <label htmlFor={nameId}>{t("customer.noticeFilterName")}</label>
        <input id={nameId} value={name} maxLength={80} disabled={saving}
          onChange={(event) => { setName(event.target.value); setSaveError(""); setMessage(undefined); }} />
      </div>
      <div className="customer-notice-preset-list">
        <button type="submit" className="ghost-button customer-notice-action" disabled={saving || !canSave || !name.trim()}>
          {t(saving ? "common.saving" : editing ? "customer.updateNoticeFilter" : "customer.saveNoticeFilter")}
        </button>
        {editing && <button type="button" className="ghost-button customer-notice-action" disabled={saving} onClick={cancelEdit}>
          {t("common.cancel")}
        </button>}
      </div>
      {saveError && <p className="inline-warning" role="alert">{t(saveError)}</p>}
    </form>}
    {message && <p role="status">{t(message.key, { name: message.name })}</p>}
  </details>;
}
