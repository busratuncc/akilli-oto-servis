import { useI18n } from "../i18n";
import type { AffectedPartOrder } from "../types";
import { formatDateOnly } from "../utils";

export function AffectedPartOrders({ parts }: { parts: AffectedPartOrder[] }) {
  const { language, t } = useI18n();
  return <ul className="affected-part-list">
    {parts.map((part) => <li key={part.id}>
      <strong>{part.part_name} · {part.sku}</strong>
      {part.previous_expected_on && <small>
        {t("procurement.previousDate")} · <time dateTime={part.previous_expected_on}>{formatDateOnly(part.previous_expected_on, language)}</time>
      </small>}
      <small>{t("procurement.expected")} · <time dateTime={part.expected_on}>{formatDateOnly(part.expected_on, language)}</time></small>
    </li>)}
  </ul>;
}
