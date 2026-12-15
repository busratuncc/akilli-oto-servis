import { useEffect, useState } from "react";
import { Download } from "lucide-react";
import { Link, useSearchParams } from "react-router-dom";

import { api } from "../api";
import { useI18n } from "../i18n";
import type { SpeechObdCorrection } from "../types";
import { formatDate } from "../utils";

const pageSize = 20;

export function SpeechObdCorrections() {
  const { language, t } = useI18n();
  const [searchParams] = useSearchParams();
  const recordingId = searchParams.get("recording");
  const [page, setPage] = useState(0);
  const [result, setResult] = useState<{
    recordingId: string | null;
    page: number;
    rows: SpeechObdCorrection[] | null;
  }>();
  const rows = result?.recordingId === recordingId && result.page === page ? result.rows : undefined;
  const [refresh, setRefresh] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    void api.listSpeechObdCorrections(recordingId, page * pageSize, pageSize + 1, controller.signal)
      .then((items) => setResult({ recordingId, page, rows: items }))
      .catch(() => { if (!controller.signal.aborted) setResult({ recordingId, page, rows: null }); });
    return () => controller.abort();
  }, [recordingId, page, refresh]);

  return <section className="panel form-panel" aria-labelledby="speech-obd-corrections">
    <div className="procurement-heading">
      <h3 id="speech-obd-corrections">{t("speech.obdCorrections")}</h3>
      <div className="voice-obd-actions">
        {recordingId && <Link className="vehicle-history-link" to="/speech-evaluation" onClick={() => setPage(0)}>{t("speech.allObdCorrections")}</Link>}
        <a className="ghost-button" href={api.speechObdCorrectionsCsvUrl(recordingId)}>
          <Download size={15} aria-hidden="true" />{t("speech.obdDownloadCsv")}
        </a>
      </div>
    </div>
    {rows === undefined && <p role="status">{t("common.loading")}</p>}
    {rows === null && <div className="procurement-heading">
      <p role="alert">{t("speech.obdCorrectionsError")}</p>
      <button type="button" className="ghost-button" onClick={() => setRefresh((value) => value + 1)}>{t("common.refresh")}</button>
    </div>}
    {rows?.length === 0 && <p className="panel-copy">{t("speech.obdCorrectionsEmpty")}</p>}
    {rows && rows.length > 0 && <div className="work-order-comparison">
      <table aria-label={t("speech.obdCorrections")}>
        <thead><tr>
          <th scope="col">{t("speech.obdOriginal")}</th>
          <th scope="col">{t("speech.obdConfirmed")}</th>
        </tr></thead>
        <tbody>{rows.slice(0, pageSize).map((row) => <tr key={row.id}>
          <td><strong>?{row.original_suffix}</strong><small>{row.original_fragment}</small></td>
          <td><strong>{row.confirmed_code}</strong><small>{formatDate(row.created_at, language)}</small></td>
        </tr>)}</tbody>
      </table>
    </div>}
    <div className="voice-obd-actions">
      {page > 0 && <button type="button" className="ghost-button" onClick={() => setPage(page - 1)}>{t("speech.obdPrevious")}</button>}
      {rows && rows.length > pageSize && <button type="button" className="ghost-button" onClick={() => setPage(page + 1)}>{t("speech.obdNext")}</button>}
    </div>
  </section>;
}
