import { useI18n } from "../i18n";
import type { TaxBreakdown } from "../types";
import { formatCurrency } from "../utils";

export function VatBreakdown({ groups }: { groups: TaxBreakdown[] }) {
  const { language, t } = useI18n();
  return <>{groups.map((group) => <span key={group.tax_rate}>
    {t("finance.vatAtRate", { rate: Number(group.tax_rate) })}
    <strong>{formatCurrency(group.tax_amount, language)}</strong>
  </span>)}</>;
}
