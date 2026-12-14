import { useState } from "react";
import { Download } from "lucide-react";

import { useI18n } from "../i18n";

export function PdfDownloadButton({ loadPdf, fullWidth = false, disabled = false }: {
  loadPdf: (language: "tr" | "en") => Promise<{ blob: Blob; filename: string }>;
  fullWidth?: boolean;
  disabled?: boolean;
}) {
  const { language, t } = useI18n();
  const [downloading, setDownloading] = useState(false);
  const [failed, setFailed] = useState(false);

  async function download() {
    setDownloading(true);
    setFailed(false);
    try {
      const { blob, filename } = await loadPdf(language);
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = filename;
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
    <button type="button" className={fullWidth ? "secondary-button full-button" : "secondary-button"} disabled={disabled || downloading} onClick={() => void download()}>
      <Download size={17} /> {t(downloading ? "pdf.preparing" : "pdf.download")}
    </button>
    {failed && <p className="inline-warning" role="alert">{t("pdf.error")}</p>}
  </>;
}
