import { useState } from "react";
import { Download } from "lucide-react";

import { requestPdf } from "../api";
import { useI18n } from "../i18n";
import { sendToMobilePanel } from "../mobilePanel";

export function PdfDownloadButton({ pdfPath, token, label, fullWidth = false, disabled = false }: {
  pdfPath: (language: "tr" | "en") => string;
  token?: string | null;
  label?: string;
  fullWidth?: boolean;
  disabled?: boolean;
}) {
  const { language, t } = useI18n();
  const [downloading, setDownloading] = useState(false);
  const [failed, setFailed] = useState(false);

  async function download() {
    const path = pdfPath(language);
    if (token === undefined && sendToMobilePanel({ kind: "download", url: `/api${path}` })) return;
    setDownloading(true);
    setFailed(false);
    try {
      const { blob, filename } = await requestPdf(path, token === undefined ? undefined : { method: "POST", body: JSON.stringify({ token }) });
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
      <Download size={17} /> {downloading ? t("pdf.preparing") : label ?? t("pdf.download")}
    </button>
    {failed && <p className="inline-warning" role="alert">{t("pdf.error")}</p>}
  </>;
}
