import { Bookmark } from "lucide-react";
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
  const [saving, setSaving] = useState(false);
  const [loadAttempt, setLoadAttempt] = useState(0);
  const [loadError, setLoadError] = useState(false);
  const [saveError, setSaveError] = useState("");
  const [savedName, setSavedName] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    void customerApi.savedNoticeFilters(controller.signal).then((filters) => {
      if (!controller.signal.aborted) setSaved(filters);
    }).catch(() => {
      if (!controller.signal.aborted) setLoadError(true);
    });
    return () => controller.abort();
  }, [loadAttempt]);

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const trimmedName = name.trim();
    if (!saved || !canSave || !trimmedName || saving) return;
    setSaving(true);
    setSaveError("");
    setSavedName("");
    try {
      const created = await customerApi.saveNoticeFilter(trimmedName, filters);
      setSaved((current) => [created, ...(current ?? [])]);
      setName("");
      setSavedName(created.name);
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
      {saved.map((item) => <button key={item.id} type="button" className="ghost-button customer-notice-action"
        onClick={() => { onApply(item.filters); setSavedName(""); }}>
        {item.name}
      </button>)}
    </div> : <p role={loadError ? "alert" : "status"}>{t(loadError ? "customer.noticeFiltersLoadFailed" :
      saved ? "customer.noSavedNoticeFilters" : "common.loading")}</p>}
    {loadError && <button type="button" className="ghost-button customer-notice-action"
      onClick={() => { setLoadError(false); setLoadAttempt((attempt) => attempt + 1); }}>
      {t("customer.retryNoticeFilters")}
    </button>}
    {saved && canSave && <form onSubmit={(event) => void save(event)}>
      <div className="customer-notice-field">
        <label htmlFor={nameId}>{t("customer.noticeFilterName")}</label>
        <input id={nameId} value={name} maxLength={80} disabled={saving}
          onChange={(event) => { setName(event.target.value); setSaveError(""); setSavedName(""); }} />
      </div>
      <button type="submit" className="ghost-button customer-notice-action" disabled={saving || !name.trim()}>
        {t(saving ? "common.saving" : "customer.saveNoticeFilter")}
      </button>
      {saveError && <p className="inline-warning" role="alert">{t(saveError)}</p>}
    </form>}
    {savedName && <p role="status">{t("customer.noticeFilterSaved", { name: savedName })}</p>}
  </details>;
}
