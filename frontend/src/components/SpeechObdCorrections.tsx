import { useEffect, useState } from "react";
import { Download } from "lucide-react";
import { Link, useSearchParams } from "react-router-dom";

import { api } from "../api";
import { useI18n } from "../i18n";
import type { SpeechObdCorrection, SpeechObdCorrectionFilters } from "../types";
import { formatDate } from "../utils";

const pageSize = 20;
const emptyFilters: SpeechObdCorrectionFilters = { startDate: "", endDate: "", confirmedCode: "" };
const obdCodePattern = /^[PBCU][0-3][0-9A-F]{3}$/;

export function SpeechObdCorrections() {
  const { language, t } = useI18n();
  const [searchParams] = useSearchParams();
  const recordingId = searchParams.get("recording");
  const [page, setPage] = useState(0);
  const [draft, setDraft] = useState(emptyFilters);
  const [filters, setFilters] = useState(emptyFilters);
  const [result, setResult] = useState<{ key: string; rows: SpeechObdCorrection[] | null }>();
  const [refresh, setRefresh] = useState(0);
  const key = JSON.stringify([recordingId, filters, page, refresh]);
  const rows = result?.key === key ? result.rows : undefined;
  const reversed = Boolean(draft.startDate && draft.endDate && draft.startDate > draft.endDate);
  const code = draft.confirmedCode.trim().toUpperCase();
  const invalidCode = Boolean(code && !obdCodePattern.test(code));
  const hasFilters = Object.values(filters).some(Boolean);

  useEffect(() => {
    const controller = new AbortController();
    void api.listSpeechObdCorrections(recordingId, filters, page * pageSize, pageSize + 1, controller.signal)
      .then((items) => { if (!controller.signal.aborted) setResult({ key, rows: items }); })
      .catch(() => { if (!controller.signal.aborted) setResult({ key, rows: null }); });
    return () => controller.abort();
  }, [recordingId, filters, page, key]);

  return <section className="panel form-panel" aria-labelledby="speech-obd-corrections">
    <div className="procurement-heading">
      <h3 id="speech-obd-corrections">{t("speech.obdCorrections")}</h3>
      <div className="voice-obd-actions">
        {recordingId && <Link className="vehicle-history-link" to="/speech-evaluation" onClick={() => setPage(0)}>{t("speech.allObdCorrections")}</Link>}
        <a className="ghost-button" href={api.speechObdCorrectionsCsvUrl(recordingId, filters)}>
          <Download size={15} aria-hidden="true" />{t("speech.obdDownloadCsv")}
        </a>
      </div>
    </div>
    <form className="speech-obd-filters" onSubmit={(event) => {
      event.preventDefault();
      if (reversed || invalidCode) return;
      setPage(0);
      setFilters({ ...draft, confirmedCode: code });
    }}>
      <label>{t("vehicleHistory.startDate")}<input type="date" value={draft.startDate}
        onChange={(event) => setDraft({ ...draft, startDate: event.target.value })} /></label>
      <label>{t("vehicleHistory.endDate")}<input type="date" value={draft.endDate}
        onChange={(event) => setDraft({ ...draft, endDate: event.target.value })} /></label>
      <label>{t("speech.obdConfirmed")}<input placeholder="P0299" maxLength={8}
        autoComplete="off" spellCheck={false} value={draft.confirmedCode}
        onChange={(event) => setDraft({ ...draft, confirmedCode: event.target.value.toUpperCase() })} /></label>
      <div className="voice-obd-actions">
        <button className="secondary-button" type="submit" disabled={reversed || invalidCode}>{t("vehicleHistory.applyDates")}</button>
        <button className="ghost-button" type="button" disabled={!hasFilters && !Object.values(draft).some(Boolean)} onClick={() => {
          setPage(0);
          setDraft(emptyFilters);
          setFilters(emptyFilters);
        }}>{t("vehicleHistory.clearDates")}</button>
      </div>
      {(reversed || invalidCode) && <p className="inline-warning span-2" role="alert">
        {t(reversed ? "vehicleHistory.reversedDates" : "speech.obdInvalidFilterCode")}
      </p>}
    </form>
    {rows === undefined && <p role="status">{t("common.loading")}</p>}
    {rows === null && <div className="procurement-heading">
      <p role="alert">{t("speech.obdCorrectionsError")}</p>
      <button type="button" className="ghost-button" onClick={() => setRefresh((value) => value + 1)}>{t("common.refresh")}</button>
    </div>}
    {rows?.length === 0 && <p className="panel-copy">{t(hasFilters ? "speech.obdCorrectionsNoMatches" : "speech.obdCorrectionsEmpty")}</p>}
    {rows && rows.length > 0 && <div className="work-order-comparison">
      <table aria-label={t("speech.obdCorrections")}>
        <thead><tr>
          <th scope="col">{t("speech.obdOriginal")}</th>
          <th scope="col">{t("speech.obdConfirmed")}</th>
        </tr></thead>
        <tbody>{rows.slice(0, pageSize).map((row) => <tr key={row.id}>
          <td><strong>?{row.original_suffix}</strong><small>{row.original_fragment}</small></td>
          <td><strong>{row.confirmed_code}</strong><small>{formatDate(row.created_at, language, "Europe/Istanbul")}</small></td>
        </tr>)}</tbody>
      </table>
    </div>}
    <div className="voice-obd-actions">
      {page > 0 && <button type="button" className="ghost-button" onClick={() => setPage(page - 1)}>{t("speech.obdPrevious")}</button>}
      {rows && rows.length > pageSize && <button type="button" className="ghost-button" onClick={() => setPage(page + 1)}>{t("speech.obdNext")}</button>}
    </div>
  </section>;
}
