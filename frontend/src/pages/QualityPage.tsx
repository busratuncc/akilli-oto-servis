import { CarFront, ClipboardCheck, ClipboardList, Clock3, Download, RefreshCw, ShieldCheck } from "lucide-react";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";

import { api } from "../api";
import { PdfDownloadButton } from "../components/PdfDownloadButton";
import { useI18n } from "../i18n";
import type { RepeatRepairQualityFilters, RepeatRepairQualityPage, RepeatRepairQualityReviewer, RepeatRepairQualityRow, RepeatRepairQualitySummary, Vehicle } from "../types";
import { formatDate, formatNumber, orderCode } from "../utils";

const PAGE_SIZE = 25;
const EMPTY_FILTERS: RepeatRepairQualityFilters = {
  startDate: "", endDate: "", recordedStartDate: "", recordedEndDate: "",
  vehicleId: "", reason: "", reasonStatus: "", reviewerId: "",
};

function QualityFilters({ vehicles, reviewers, applied, onApply }: {
  vehicles: Vehicle[];
  reviewers: RepeatRepairQualityReviewer[] | null | undefined;
  applied: RepeatRepairQualityFilters;
  onApply: (filters: RepeatRepairQualityFilters) => void;
}) {
  const { t } = useI18n();
  const [draft, setDraft] = useState(applied);
  const { startDate, endDate, recordedStartDate, recordedEndDate, vehicleId, reason, reasonStatus, reviewerId } = draft;
  const reversedReturns = Boolean(startDate && endDate && startDate > endDate);
  const reversedRecordings = Boolean(recordedStartDate && recordedEndDate && recordedStartDate > recordedEndDate);
  const invalid = reversedReturns || reversedRecordings;
  const canClear = Object.values(draft).some(Boolean) || Object.values(applied).some(Boolean);

  return <form className="panel vehicle-history-filter quality-filters" aria-labelledby="quality-filters"
    onSubmit={(event) => {
      event.preventDefault();
      if (!invalid) onApply({ ...draft, reason: reason.trim() });
    }}>
    <h3 id="quality-filters">{t("quality.filters")}</h3>
    <div className="vehicle-history-filter-controls">
      <label>{t("quality.startDate")}<input type="date" value={startDate}
        aria-invalid={reversedReturns} onChange={(event) => setDraft({ ...draft, startDate: event.target.value })} /></label>
      <label>{t("quality.endDate")}<input type="date" value={endDate}
        aria-invalid={reversedReturns} onChange={(event) => setDraft({ ...draft, endDate: event.target.value })} /></label>
      <label>{t("quality.recordedStartDate")}<input type="date" value={recordedStartDate} aria-invalid={reversedRecordings}
        onChange={(event) => setDraft({ ...draft, recordedStartDate: event.target.value })} /></label>
      <label>{t("quality.recordedEndDate")}<input type="date" value={recordedEndDate} aria-invalid={reversedRecordings}
        onChange={(event) => setDraft({ ...draft, recordedEndDate: event.target.value })} /></label>
      <label>{t("orders.vehicle")}<select value={vehicleId}
        onChange={(event) => setDraft({ ...draft, vehicleId: event.target.value })}>
        <option value="">{t("quality.allVehicles")}</option>
        {vehicles.map((vehicle) => <option key={vehicle.id} value={vehicle.id}>
          {vehicle.anonymous_code} · {vehicle.brand} {vehicle.model}{vehicle.archived_at ? ` · ${t("vehicles.archivedList")}` : ""}
        </option>)}
      </select></label>
      <label>{t("quality.reasonFilter")}<input type="search" maxLength={200} value={reason}
        placeholder={t("quality.reasonPlaceholder")} onChange={(event) => setDraft({ ...draft, reason: event.target.value })} /></label>
      <label>{t("quality.reasonStatus")}<select value={reasonStatus}
        onChange={(event) => setDraft({ ...draft, reasonStatus: event.target.value as RepeatRepairQualityFilters["reasonStatus"] })}>
        <option value="">{t("quality.allReasonStatuses")}</option>
        <option value="recorded">{t("quality.reasonRecorded")}</option>
        <option value="missing">{t("quality.reasonMissing")}</option>
      </select></label>
      <label>{t("quality.reviewer")}<select value={reviewerId} disabled={!reviewers}
        onChange={(event) => setDraft({ ...draft, reviewerId: event.target.value })}>
        <option value="">{t("quality.allReviewers")}</option>
        {reviewerId && !reviewers?.some(({ id }) => id === reviewerId) && <option value={reviewerId}>{t("quality.unknownReviewer")}</option>}
        {reviewers?.map(({ id, name }) => <option key={id} value={id}>{name}</option>)}
      </select></label>
      <div className="vehicle-history-filter-actions">
        <button type="submit" className="secondary-button" disabled={invalid}>{t("quality.applyFilters")}</button>
        <button type="button" className="ghost-button" disabled={!canClear} onClick={() => {
          setDraft(EMPTY_FILTERS);
          onApply(EMPTY_FILTERS);
        }}>{t("quality.clearFilters")}</button>
      </div>
    </div>
    {reversedReturns && <p className="inline-warning" role="alert">{t("quality.reversedReturnDates")}</p>}
    {reversedRecordings && <p className="inline-warning" role="alert">{t("quality.reversedRecordedDates")}</p>}
    {reviewers === null && <p className="inline-warning" role="alert">{t("quality.reviewersLoadError")}</p>}
  </form>;
}

function QualitySummary({ summary }: { summary: RepeatRepairQualitySummary }) {
  const { language, t } = useI18n();
  return <section className="quality-summary" aria-label={t("quality.summary")}>
    <article className="metric-card">
      <span className="metric-icon blue" aria-hidden="true"><CarFront size={21} /></span>
      <div><strong>{formatNumber(summary.vehicle_count, language)}</strong><span>{t("quality.returnedVehicles")}</span></div>
    </article>
    <article className="metric-card">
      <span className="metric-icon orange" aria-hidden="true"><Clock3 size={21} /></span>
      <div>
        <strong>{summary.average_days_to_return === null
          ? "—" : t("quality.averageValue", { count: formatNumber(summary.average_days_to_return, language) })}</strong>
        <span>{t("quality.averageDays")}</span>
        <small className="muted-text">{summary.measured_returns === 0
          ? t("quality.noMeasuredReturns")
          : t("quality.measuredReturns", { count: formatNumber(summary.measured_returns, language) })}</small>
      </div>
    </article>
    <article className="metric-card">
      <span className="metric-icon green" aria-hidden="true"><ClipboardCheck size={21} /></span>
      <div><strong>{formatNumber(summary.reason_recorded_count, language)}</strong><span>{t("quality.recordedJobs")}</span></div>
    </article>
    <article className="metric-card">
      <span className="metric-icon purple" aria-hidden="true"><ClipboardList size={21} /></span>
      <div><strong>{formatNumber(summary.reason_missing_count, language)}</strong><span>{t("quality.missingJobs")}</span></div>
    </article>
  </section>;
}

function RepairRecord({ row }: { row: RepeatRepairQualityRow }) {
  const { language, t } = useI18n();
  const previousTime = row.return_clock === "delivery" ? row.previous_delivered_at : row.previous_completed_at;
  const formatTime = (value: string) => formatDate(value, language, "Europe/Istanbul");
  const repairFields = [
    ["orders.complaint", row.previous_complaint],
    ["orders.diagnosis", row.previous_diagnosis],
    ["orders.actions", row.previous_actions],
    ["orders.resultShort", row.previous_result],
  ] as const;

  return <li className="panel quality-record">
    <header className="quality-record-header">
      <div>
        <h3>{row.vehicle_description}</h3>
        <p className="muted-text">{row.vehicle_code}</p>
      </div>
      <div className="quality-return-interval">
        <strong>{row.days_to_return === null ? t("quality.unknownInterval")
          : row.days_to_return === 0 ? t("quality.sameDay")
            : t("quality.returnAfter", { count: formatNumber(row.days_to_return, language) })}</strong>
        {row.return_clock && <small className="muted-text">
          {t(row.return_clock === "delivery" ? "quality.fromDelivery" : "quality.fromCompletion")}
        </small>}
      </div>
    </header>
    <div className="quality-visits">
      <section className="quality-visit">
        <h4>{t("quality.previousRepair")}</h4>
        <Link className="vehicle-history-link" to={`/work-orders?order=${row.previous_order_id}`}>{orderCode(row.previous_order_id)}</Link>
        {previousTime && <small className="muted-text">
          {t(row.return_clock === "delivery" ? "quality.previousDelivery" : "quality.repairFinished")} · <time dateTime={previousTime}>{formatTime(previousTime)}</time>
        </small>}
        <dl>
          {repairFields.filter(([, value]) => value).map(([label, value]) => <div key={label}>
            <dt>{t(label)}</dt><dd>{value}</dd>
          </div>)}
        </dl>
      </section>
      <section className="quality-visit">
        <h4>{t("quality.returnVisit")}</h4>
        <Link className="vehicle-history-link" to={`/work-orders?order=${row.work_order_id}`}>{orderCode(row.work_order_id)}</Link>
        <small className="muted-text"><time dateTime={row.returned_at}>{formatTime(row.returned_at)}</time></small>
        <dl>
          <div><dt>{t("orders.complaint")}</dt><dd>{row.current_complaint}</dd></div>
          <div><dt>{t("repeatFault.savedReason")}</dt>
            <dd className={row.repeat_reason ? undefined : "muted-text"}>{row.repeat_reason ?? t("quality.noReason")}</dd>
          </div>
          {row.repeat_reason && <div><dt>{t("quality.reviewer")}</dt>
            <dd>{row.reviewer_name ?? t("quality.unknownReviewer")}
              {row.reason_recorded_at && <> · <time dateTime={row.reason_recorded_at}>{formatTime(row.reason_recorded_at)}</time></>}
            </dd>
          </div>}
        </dl>
      </section>
    </div>
  </li>;
}

export default function QualityPage({ vehicles }: { vehicles: Vehicle[] }) {
  const { language, t } = useI18n();
  const [filters, setFilters] = useState(EMPTY_FILTERS);
  const [offset, setOffset] = useState(0);
  const [revision, setRevision] = useState(0);
  const requestKey = JSON.stringify([filters, offset, revision]);
  const [loaded, setLoaded] = useState<{ key: string; result: RepeatRepairQualityPage | null }>();
  const [reviewers, setReviewers] = useState<RepeatRepairQualityReviewer[] | null>();
  const result = loaded?.key === requestKey ? loaded.result : undefined;
  const hasFilters = Object.values(filters).some(Boolean);

  useEffect(() => {
    const controller = new AbortController();
    void api.repeatRepairQualityReviewers(controller.signal)
      .then((rows) => { if (!controller.signal.aborted) setReviewers(rows); })
      .catch(() => { if (!controller.signal.aborted) setReviewers(null); });
    return () => controller.abort();
  }, [revision]);

  useEffect(() => {
    const controller = new AbortController();
    void api.repeatRepairQuality(filters, offset, PAGE_SIZE, controller.signal)
      .then((result) => { if (!controller.signal.aborted) setLoaded({ key: requestKey, result }); })
      .catch(() => { if (!controller.signal.aborted) setLoaded({ key: requestKey, result: null }); });
    return () => controller.abort();
  }, [filters, offset, requestKey]);

  return <div className="page-stack">
    <section className="page-title-row">
      <div><h2>{t("quality.title")}</h2><p>{t("quality.subtitle")}</p></div>
      <button type="button" className="ghost-button" disabled={result === undefined} onClick={() => setRevision((current) => current + 1)}>
        <RefreshCw size={16} aria-hidden="true" /> {t("common.refresh")}
      </button>
    </section>
    <QualityFilters vehicles={vehicles} reviewers={reviewers} applied={filters} onApply={(next) => {
      setFilters(next);
      setOffset(0);
    }} />
    {result && <>
      <QualitySummary summary={result.summary} />
      <div className="quality-export">
        <PdfDownloadButton key={JSON.stringify(filters)} pdfPath={(locale) => api.repeatRepairQualityPdfPath(filters, locale)} />
        <a className="ghost-button" href={api.repeatRepairQualityCsvUrl(filters, language)}>
          <Download size={16} aria-hidden="true" /> {t("inventory.exportMovements")}
        </a>
      </div>
    </>}
    {result === undefined ? <p className="loading-card" role="status">{t("common.loading")}</p>
      : result === null ? <p className="inline-warning" role="alert">{t("quality.loadError")}</p>
        : result.rows.length ? <ul className="quality-records">{result.rows.map((row) => <RepairRecord key={row.work_order_id} row={row} />)}</ul>
          : <div className="panel empty-state"><ShieldCheck size={26} aria-hidden="true" />
            <p>{t(hasFilters ? "quality.noFilterMatches" : "quality.empty")}</p></div>}
    {result && (offset > 0 || result.has_more) && <nav className="quality-pagination" aria-label={t("quality.title")}>
      <button type="button" className="ghost-button" disabled={offset === 0} onClick={() => setOffset((current) => current - PAGE_SIZE)}>
        {t("quality.previousPage")}
      </button>
      <span>{t("quality.page", { number: formatNumber(offset / PAGE_SIZE + 1, language) })}</span>
      <button type="button" className="ghost-button" disabled={!result.has_more} onClick={() => setOffset((current) => current + PAGE_SIZE)}>
        {t("quality.nextPage")}
      </button>
    </nav>}
  </div>;
}
