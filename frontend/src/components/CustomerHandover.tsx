import { useI18n } from "../i18n";
import type { CustomerHandover as CustomerHandoverData } from "../types";
import { formatDate, formatDateOnly, formatNumber } from "../utils";
import { PdfDownloadButton } from "./PdfDownloadButton";

export function CustomerHandover({ receipt, resource, id, token }: {
  receipt: CustomerHandoverData;
  resource: "estimates" | "service-tracking";
  id: string;
  token: string | null;
}) {
  const { language, t } = useI18n();
  const { maintenance, delivered_at } = receipt;
  return <section className="order-review-panel handover-customer-summary">
    <h3>{t("handover.receipt")}</h3>
    <p>{receipt.vehicle_description} · {receipt.work_order_code} · <time dateTime={delivered_at}>
      {formatDate(delivered_at, language, "Europe/Istanbul")}
    </time></p>
    {receipt.service_summary && <div className="handover-actions">
      <h4>{t("orders.actions")}</h4><p>{receipt.service_summary}</p>
    </div>}
    {maintenance && <div className="handover-actions">
      <h4>{t("handover.maintenance")}</h4>
      <p>{maintenance.title}</p>
      <p>{[
        maintenance.due_date && formatDateOnly(maintenance.due_date, language),
        maintenance.due_mileage !== null && `${formatNumber(maintenance.due_mileage, language)} km`,
      ].filter(Boolean).join(" · ")}</p>
    </div>}
    <PdfDownloadButton token={token} label={t("handover.receiptDownload")}
      pdfPath={(locale) => `/public/${resource}/${id}/handover/pdf?language=${locale}`} />
  </section>;
}
