import { useState } from "react";
import { Download } from "lucide-react";

import { api } from "../api";
import { useI18n } from "../i18n";

export function FinancialPdfButton({ resource, id, number }: {
  resource: "estimates" | "invoices";
  id: string;
  number: string;
}) {
  const { language, t } = useI18n();
  const [downloading, setDownloading] = useState(false);
  const [failed, setFailed] = useState(false);

  async function download() {
    setDownloading(true);
    setFailed(false);
    try {
      const pdf = await api.financialPdf(resource, id, language);
      const url = URL.createObjectURL(pdf);
      const link = document.createElement("a");
      link.href = url;
      link.download = `${number}.pdf`;
      document.body.append(link);
      link.click();
      link.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch {
      setFailed(true);
    } finally {
      setDownloading(false);
    }
  }

  return <>
    <button type="button" className="secondary-button full-button" disabled={downloading} onClick={() => void download()}>
      <Download size={17} /> {t(downloading ? "finance.pdfPreparing" : "finance.pdfDownload")}
    </button>
    {failed && <p className="inline-warning" role="alert">{t("finance.pdfError")}</p>}
  </>;
}
