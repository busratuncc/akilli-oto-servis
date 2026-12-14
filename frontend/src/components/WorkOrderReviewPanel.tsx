import { FormEvent, useEffect, useState } from "react";

import { api } from "../api";
import { useI18n } from "../i18n";
import type { WorkOrder, WorkOrderReview } from "../types";
import { formatDate } from "../utils";
import { parseDtcInput, WorkOrderComparison } from "./WorkOrderComparison";

function initialValues(order: WorkOrder) {
  return {
    mileage: order.mileage?.toString() ?? "",
    dtc: order.dtc_codes.map((item) => item.code).join(", "),
    symptoms: order.symptoms ?? "",
    diagnosis: order.diagnosis ?? "",
    actions: order.actions ?? "",
    result: order.result ?? "",
  };
}

export function WorkOrderReviewPanel({ order, onSaved, readOnly = false }: {
  readOnly?: boolean;
  order: WorkOrder;
  onSaved: () => Promise<void>;
}) {
  const { language, t } = useI18n();
  const [form, setForm] = useState(() => initialValues(order));
  const [review, setReview] = useState<WorkOrderReview | null>(null);
  const [revisionId, setRevisionId] = useState("");
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const [editing, setEditing] = useState(false);

  useEffect(() => {
    let active = true;
    void api.getWorkOrderReview(order.id)
      .then((data) => { if (active) setReview(data); })
      .catch(() => { if (active) setError(t("orders.reviewLoadError")); });
    return () => { active = false; };
  }, [order.id, order.updated_at, t]);

  const fields = {
    mileage: form.mileage === "" ? null : Number(form.mileage),
    dtc_codes: parseDtcInput(form.dtc),
    symptoms: form.symptoms.trim() || null,
    diagnosis: form.diagnosis.trim() || null,
    actions: form.actions.trim() || null,
    result: form.result.trim() || null,
  };
  const revision = review?.revisions.find((item) => item.id === revisionId);

  async function submit(event: FormEvent) {
    event.preventDefault();
    const invalidCode = fields.dtc_codes.find((code) => !/^[PBCU][0-3][0-9A-F]{3}$/.test(code));
    if (invalidCode) {
      setError(t("orders.reviewInvalidCode", { code: invalidCode }));
      return;
    }
    setError("");
    setSaving(true);
    try {
      const existingDescriptions = new Map(order.dtc_codes.map((item) => [item.code, item.description]));
      await api.updateWorkOrder(order.id, {
        ...fields,
        dtc_codes: fields.dtc_codes.map((code) => ({ code, description: existingDescriptions.get(code) ?? null })),
        approved_by_mechanic: true,
        review_version: order.updated_at,
      });
      setRevisionId("");
      setEditing(false);
      await onSaved();
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : t("orders.updateError"));
    } finally {
      setSaving(false);
    }
  }

  return (
    <section className="order-review-panel">
      <h4>{t("orders.reviewTitle")}</h4>
      {!review && !error && <p className="muted-text">{t("common.loading")}</p>}
      {review && <>
        {review.draft ? <>
          {review.revisions.length > 0 && !editing && <label>
            {t("orders.reviewVersion")}
            <select value={revisionId} onChange={(event) => setRevisionId(event.target.value)}>
              <option value="">{t("orders.reviewCurrent")}</option>
              {review.revisions.map((item, index) => <option key={item.id} value={item.id}>
                {review.revisions.length - index} · {formatDate(item.created_at, language)}
              </option>)}
            </select>
          </label>}
          <WorkOrderComparison draft={review.draft} current={revision?.verified_fields ?? fields} approved={Boolean(revision || (!editing && order.approved_by_mechanic))} />
        </> : <p className="muted-text">{t("orders.reviewNoDraft")}</p>}
        {!readOnly && !editing && <button type="button" className="ghost-button" onClick={() => {
          setForm(initialValues(order));
          setRevisionId("");
          setEditing(true);
        }}>{t("orders.reviewEdit")}</button>}
      </>}
      {editing && <form className="form-grid" onSubmit={submit}>
        <label>{t("orders.mileage")}<input type="number" min="0" max="5000000" value={form.mileage} onChange={(event) => setForm({ ...form, mileage: event.target.value })} /></label>
        <label>{t("orders.dtc")}<input value={form.dtc} onChange={(event) => setForm({ ...form, dtc: event.target.value.toUpperCase() })} placeholder="P0299, P0401" /></label>
        {(["symptoms", "diagnosis", "actions", "result"] as const).map((field) => <label key={field}>
          {t(`orders.${field}`)}
          <textarea rows={2} value={form[field]} onChange={(event) => setForm({ ...form, [field]: event.target.value })} />
        </label>)}
        <div className="form-actions span-2">
          <button type="button" className="ghost-button" disabled={saving} onClick={() => {
            setForm(initialValues(order));
            setEditing(false);
            setError("");
          }}>{t("common.cancel")}</button>
          <button className="primary-button" disabled={saving}>{t(saving ? "common.saving" : "orders.reviewSave")}</button>
        </div>
      </form>}
      {error && <p role="alert" className="inline-warning">{error}</p>}
    </section>
  );
}
