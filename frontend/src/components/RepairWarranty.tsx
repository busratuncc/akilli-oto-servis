import { useEffect, useState } from "react";
import type { FormEvent } from "react";

import { api, ApiError } from "../api";
import { useI18n } from "../i18n";
import type { RepairWarrantyTerms, RepeatRepairQualityRow, WarrantyStatus } from "../types";
import { formatDate, formatDateOnly } from "../utils";

const scopes = ["part", "labor"] as const;
export const WARRANTY_STATUSES: readonly WarrantyStatus[] = ["covered", "partial", "not_covered", "under_review"];

export function WarrantyTerms({ terms, returnedAt }: { terms?: RepairWarrantyTerms | null; returnedAt?: string }) {
  const { language, t } = useI18n();
  const returnedDay = returnedAt && new Intl.DateTimeFormat("sv-SE", {
    timeZone: "Europe/Istanbul", year: "numeric", month: "2-digit", day: "2-digit",
  }).format(new Date(returnedAt));

  return <dl className="warranty-terms">
    {scopes.map((scope) => {
      const until = terms?.[`${scope}_valid_until`];
      const conditions = terms?.[`${scope}_terms`];
      return <div key={scope}>
        <dt>{t(scope === "part" ? "warranty.parts" : "warranty.labor")}</dt>
        {!conditions && !until && <dd className="muted-text">{t("warranty.noTerms")}</dd>}
        {conditions && <dd>{conditions}</dd>}
        {until && <dd>
          <small>{t("warranty.until")} · <time dateTime={until}>{formatDateOnly(until, language)}</time></small>
          {returnedDay && <small>{t(returnedDay <= until ? "warranty.dateAtReturn.active" : "warranty.dateAtReturn.expired")}</small>}
        </dd>}
      </div>;
    })}
  </dl>;
}

export function RepairWarrantyEditor({ orderId, canManage }: { orderId: string; canManage: boolean }) {
  const { t } = useI18n();
  const [terms, setTerms] = useState<RepairWarrantyTerms>();
  const [draft, setDraft] = useState<RepairWarrantyTerms>();
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<"loadError" | "saveError" | "stale">();
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    void api.getRepairWarrantyTerms(orderId, controller.signal)
      .then((record) => { if (!controller.signal.aborted) setTerms(record); })
      .catch(() => { if (!controller.signal.aborted) setError("loadError"); });
    return () => controller.abort();
  }, [orderId, attempt]);

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!draft || saving) return;
    setSaving(true);
    setError(undefined);
    try {
      setTerms(await api.saveRepairWarrantyTerms(orderId, draft));
      setDraft(undefined);
    } catch (err) {
      setError(err instanceof ApiError && err.status === 409 ? "stale" : "saveError");
    } finally {
      setSaving(false);
    }
  }

  return <section className="quality-visit repair-warranty-editor" aria-label={t("warranty.terms")}>
    <h4>{t("warranty.terms")}</h4>
    {terms && !draft && <WarrantyTerms terms={terms} />}
    {!terms && !error && <span role="status">{t("common.loading")}</span>}
    {draft ? <form className="warranty-form" onSubmit={save}>
      {scopes.map((scope) => {
        const dateKey = `${scope}_valid_until` as const;
        const termsKey = `${scope}_terms` as const;
        return <fieldset key={scope}>
          <legend>{t(scope === "part" ? "warranty.parts" : "warranty.labor")}</legend>
          <label>{t("warranty.until")}
            <input type="date" disabled={saving} value={draft[dateKey] ?? ""}
              onChange={(event) => setDraft({ ...draft, [dateKey]: event.target.value || null })} />
          </label>
          <label>{t("warranty.termsLabel")}
            <textarea rows={2} maxLength={1000} disabled={saving} value={draft[termsKey] ?? ""}
              onChange={(event) => setDraft({ ...draft, [termsKey]: event.target.value })} />
          </label>
        </fieldset>;
      })}
      <div className="queue-timing-actions">
        <button className="secondary-button" type="submit" disabled={saving || error === "stale"}>
          {t(saving ? "common.saving" : "warranty.saveTerms")}
        </button>
        <button type="button" className="ghost-button" disabled={saving} onClick={() => {
          setDraft(undefined);
          setError(undefined);
        }}>{t("common.cancel")}</button>
      </div>
    </form> : canManage && terms && <button type="button" className="ghost-button" onClick={() => setDraft(terms)}>
      {t("warranty.editTerms")}
    </button>}
    {error && <p className="inline-warning" role="alert">{t(`warranty.${error}`)}</p>}
    {(error === "stale" || error === "loadError") && <button type="button" className="ghost-button" onClick={() => {
      setTerms(undefined);
      setDraft(undefined);
      setError(undefined);
      setAttempt((value) => value + 1);
    }}>{t("common.refresh")}</button>}
  </section>;
}

export function ReturnWarranty({ row, canManage, onRefresh, onSaved }: {
  row: RepeatRepairQualityRow;
  canManage: boolean;
  onRefresh: () => void;
  onSaved: () => void;
}) {
  const { language, t } = useI18n();
  const [decision, setDecision] = useState(row.warranty_decision);
  const [draft, setDraft] = useState<{ status: WarrantyStatus | ""; reason: string }>();
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<"saveError" | "stale">();
  const termsRevision = row.warranty_terms?.revision ?? 0;

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!draft?.status || !row.repeat_review_version || saving) return;
    setSaving(true);
    setError(undefined);
    try {
      setDecision(await api.saveReturnWarranty(row.work_order_id, {
        previous_order_id: row.previous_order_id, repeat_review_version: row.repeat_review_version,
        terms_revision: termsRevision, revision: decision?.revision ?? 0, status: draft.status, reason: draft.reason.trim(),
      }));
      setDraft(undefined);
      onSaved();
    } catch (err) {
      setError(err instanceof ApiError && err.status === 409 ? "stale" : "saveError");
    } finally {
      setSaving(false);
    }
  }

  return <section className="return-warranty" aria-label={t("warranty.decision")}>
    <h5>{t("warranty.decision")}</h5>
    <strong className={`warranty-badge ${decision?.status ?? "unrecorded"}`}>
      {t(`warranty.status.${decision?.status ?? "unrecorded"}`)}
    </strong>
    {decision && <>
      <p>{decision.reason}</p>
      <small className="muted-text">{decision.decided_by_name} ·{" "}
        <time dateTime={decision.decided_at}>{formatDate(decision.decided_at, language, "Europe/Istanbul")}</time>
      </small>
      {decision.terms_revision !== termsRevision && <p className="inline-warning">{t("warranty.changedTerms")}</p>}
    </>}
    {draft ? <form className="warranty-form" onSubmit={save}>
      <label>{t("warranty.status")}
        <select required disabled={saving} value={draft.status} onChange={(event) => {
          const status = WARRANTY_STATUSES.find((value) => value === event.target.value) ?? "";
          setDraft({ ...draft, status });
        }}>
          <option value="">{t("common.select")}</option>
          {WARRANTY_STATUSES.map((status) => <option key={status} value={status}>{t(`warranty.status.${status}`)}</option>)}
        </select>
      </label>
      <label>{t("warranty.reason")}
        <textarea required minLength={3} maxLength={1000} rows={3} disabled={saving} value={draft.reason}
          onChange={(event) => setDraft({ ...draft, reason: event.target.value })} />
      </label>
      <div className="queue-timing-actions">
        <button type="submit" className="secondary-button" disabled={saving || error === "stale" || !draft.status || draft.reason.trim().length < 3}>
          {t(saving ? "common.saving" : "warranty.recordDecision")}
        </button>
        <button type="button" className="ghost-button" disabled={saving} onClick={() => {
          setDraft(undefined);
          setError(undefined);
        }}>{t("common.cancel")}</button>
      </div>
    </form> : canManage && row.repeat_review_version && <button type="button" className="ghost-button" onClick={() => {
      setDraft({ status: decision?.status ?? "", reason: decision?.reason ?? "" });
    }}>{t(decision ? "warranty.editDecision" : "warranty.recordDecision")}</button>}
    {error && <p className="inline-warning" role="alert">{t(`warranty.${error}`)}</p>}
    {error === "stale" && <button type="button" className="ghost-button" onClick={onRefresh}>{t("common.refresh")}</button>}
  </section>;
}
