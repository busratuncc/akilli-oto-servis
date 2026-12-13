import { useI18n } from "../i18n";
import type { WorkOrderReviewFields } from "../types";
import { formatNumber } from "../utils";

const fieldLabels: Record<keyof WorkOrderReviewFields, string> = {
  mileage: "orders.mileage",
  dtc_codes: "orders.dtc",
  symptoms: "orders.symptomsShort",
  diagnosis: "orders.diagnosis",
  actions: "orders.actions",
  result: "orders.resultShort",
};

export function parseDtcInput(value: string) {
  return [...new Set(value.split(/[,;\s]+/).filter(Boolean).map((code) => code.toUpperCase()))].sort();
}

export function WorkOrderComparison({ draft, current, approved = false }: {
  draft: WorkOrderReviewFields;
  current: WorkOrderReviewFields;
  approved?: boolean;
}) {
  const { language, t } = useI18n();

  function display(value: WorkOrderReviewFields[keyof WorkOrderReviewFields]) {
    if (typeof value === "number") return formatNumber(value, language);
    return (Array.isArray(value) ? value.join(", ") : value) || "—";
  }

  return (
    <div className="work-order-comparison" tabIndex={0} role="region" aria-label={t("orders.reviewCompare")}>
      <table>
        <thead><tr><th scope="col">{t("orders.reviewField")}</th><th scope="col">{t("orders.reviewDraft")}</th><th scope="col">{t(approved ? "orders.reviewVerified" : "orders.reviewCurrent")}</th></tr></thead>
        <tbody>
          {(Object.keys(fieldLabels) as (keyof WorkOrderReviewFields)[]).map((field) => (
            <tr key={field}>
              <th scope="row">{t(fieldLabels[field])}</th>
              <td>{display(draft[field])}</td>
              <td>
                {display(current[field])}
                {JSON.stringify(draft[field]) !== JSON.stringify(current[field]) && <small>{t("orders.reviewChanged")}</small>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
