import { CarFront, Clipboard, ClipboardCheck, ClipboardList, Clock3, Download, RefreshCw, ShieldCheck } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";
import { Link } from "react-router-dom";

import { api } from "../api";
import { PdfDownloadButton } from "../components/PdfDownloadButton";
import { ReturnWarranty, WarrantyTerms, WARRANTY_STATUSES } from "../components/RepairWarranty";
import { useI18n } from "../i18n";
import type { RepeatRepairQualityFilters, RepeatRepairQualityPage, RepeatRepairQualityReviewer, RepeatRepairQualityRow, RepeatRepairQualitySummary, Vehicle, WorkshopRole } from "../types";
import { formatDate, formatNumber, orderCode } from "../utils";

const PAGE_SIZE = 25;
const warrantyFilters = [...WARRANTY_STATUSES, "unrecorded"] as const;
const EMPTY_FILTERS: RepeatRepairQualityFilters = {
  startDate: "", endDate: "", recordedStartDate: "", recordedEndDate: "",
  vehicleId: "", reason: "", reasonStatus: "", warrantyStatus: "", reviewerId: "",
};

function QualityFilters({ vehicles, reviewers, applied, draft, onDraftChange, onApply }: {
  vehicles: Vehicle[];
  reviewers: RepeatRepairQualityReviewer[] | null | undefined;
  applied: RepeatRepairQualityFilters;
  draft: RepeatRepairQualityFilters;
  onDraftChange: (filters: RepeatRepairQualityFilters) => void;
  onApply: (filters: RepeatRepairQualityFilters) => void;
}) {
  const { t } = useI18n();
  const { startDate, endDate, recordedStartDate, recordedEndDate, vehicleId, reason, reasonStatus, warrantyStatus, reviewerId } = draft;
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
        aria-invalid={reversedReturns} onChange={(event) => onDraftChange({ ...draft, startDate: event.target.value })} /></label>
      <label>{t("quality.endDate")}<input type="date" value={endDate}
        aria-invalid={reversedReturns} onChange={(event) => onDraftChange({ ...draft, endDate: event.target.value })} /></label>
      <label>{t("quality.recordedStartDate")}<input type="date" value={recordedStartDate} aria-invalid={reversedRecordings}
        onChange={(event) => onDraftChange({ ...draft, recordedStartDate: event.target.value })} /></label>
      <label>{t("quality.recordedEndDate")}<input type="date" value={recordedEndDate} aria-invalid={reversedRecordings}
        onChange={(event) => onDraftChange({ ...draft, recordedEndDate: event.target.value })} /></label>
      <label>{t("orders.vehicle")}<select value={vehicleId}
        onChange={(event) => onDraftChange({ ...draft, vehicleId: event.target.value })}>
        <option value="">{t("quality.allVehicles")}</option>
        {vehicles.map((vehicle) => <option key={vehicle.id} value={vehicle.id}>
          {vehicle.anonymous_code} · {vehicle.brand} {vehicle.model}{vehicle.archived_at ? ` · ${t("vehicles.archivedList")}` : ""}
        </option>)}
      </select></label>
      <label>{t("quality.reasonFilter")}<input type="search" maxLength={200} value={reason}
        placeholder={t("quality.reasonPlaceholder")} onChange={(event) => onDraftChange({ ...draft, reason: event.target.value })} /></label>
      <label>{t("quality.reasonStatus")}<select value={reasonStatus}
        onChange={(event) => onDraftChange({ ...draft, reasonStatus: event.target.value as RepeatRepairQualityFilters["reasonStatus"] })}>
        <option value="">{t("quality.allReasonStatuses")}</option>
        <option value="recorded">{t("quality.reasonRecorded")}</option>
        <option value="missing">{t("quality.reasonMissing")}</option>
      </select></label>
      <label>{t("warranty.status")}<select value={warrantyStatus}
        onChange={(event) => onDraftChange({ ...draft, warrantyStatus: event.target.value as RepeatRepairQualityFilters["warrantyStatus"] })}>
        <option value="">{t("quality.allWarrantyStatuses")}</option>
        {warrantyFilters.map((status) =>
          <option key={status} value={status}>{t(`warranty.status.${status}`)}</option>)}
      </select></label>
      <label>{t("quality.reviewer")}<select value={reviewerId} disabled={!reviewers}
        onChange={(event) => onDraftChange({ ...draft, reviewerId: event.target.value })}>
        <option value="">{t("quality.allReviewers")}</option>
        {reviewerId && !reviewers?.some(({ id }) => id === reviewerId) && <option value={reviewerId}>{t("quality.unknownReviewer")}</option>}
        {reviewers?.map(({ id, name }) => <option key={id} value={id}>{name}</option>)}
      </select></label>
      <div className="vehicle-history-filter-actions">
        <button type="submit" className="secondary-button" disabled={invalid}>{t("quality.applyFilters")}</button>
        <button type="button" className="ghost-button" disabled={!canClear} onClick={() => {
          onDraftChange(EMPTY_FILTERS);
          onApply(EMPTY_FILTERS);
        }}>{t("quality.clearFilters")}</button>
      </div>
    </div>
    {reversedReturns && <p className="inline-warning" role="alert">{t("quality.reversedReturnDates")}</p>}
    {reversedRecordings && <p className="inline-warning" role="alert">{t("quality.reversedRecordedDates")}</p>}
    {reviewers === null && <p className="inline-warning" role="alert">{t("quality.reviewersLoadError")}</p>}
  </form>;
}

function QualitySummary({ summary, reasonCounts, reasonStatus, onReasonStatusClick }: {
  summary: RepeatRepairQualitySummary | undefined;
  reasonCounts: Pick<RepeatRepairQualitySummary, "reason_recorded_count" | "reason_missing_count"> | undefined;
  reasonStatus: RepeatRepairQualityFilters["reasonStatus"];
  onReasonStatusClick: (status: RepeatRepairQualityFilters["reasonStatus"]) => void;
}) {
  const { language, t } = useI18n();
  const tooltipId = useId();
  const reasonTrack = useRef<HTMLDivElement>(null);
  const touchActivation = useRef(false);
  const [dismissedTooltip, setDismissedTooltip] = useState<"recorded" | "missing">();
  const [touchedTooltip, setTouchedTooltip] = useState<"recorded" | "missing">();
  useEffect(() => {
    if (!touchedTooltip) return;
    function dismissOnOutsidePress(event: PointerEvent) {
      if (event.target instanceof Node && !reasonTrack.current?.contains(event.target)) {
        setTouchedTooltip(undefined);
      }
    }
    document.addEventListener("pointerdown", dismissOnOutsidePress);
    return () => document.removeEventListener("pointerdown", dismissOnOutsidePress);
  }, [touchedTooltip]);
  const formatCount = (count: number | undefined) => count === undefined ? "—" : formatNumber(count, language);
  const percentFormat = new Intl.NumberFormat(language === "tr" ? "tr-TR" : "en-GB", {
    style: "percent", maximumFractionDigits: 1,
  });
  const totalJobs = reasonCounts && reasonCounts.reason_recorded_count + reasonCounts.reason_missing_count;
  const recordedShare = totalJobs && reasonCounts ? reasonCounts.reason_recorded_count / totalJobs : 0;
  const missingShare = totalJobs && reasonCounts ? reasonCounts.reason_missing_count / totalJobs : 0;
  const distribution = [
    { status: "recorded", label: t("quality.reasonRecorded"), share: recordedShare,
      count: reasonCounts?.reason_recorded_count, midpoint: recordedShare / 2 },
    { status: "missing", label: t("quality.reasonMissing"), share: missingShare,
      count: reasonCounts?.reason_missing_count, midpoint: recordedShare + missingShare / 2 },
  ] as const;
  const statusCards = [
    { status: "", label: "quality.allJobs", count: totalJobs, icon: Clipboard, color: "blue" },
    { status: "recorded", label: "quality.recordedJobs", count: reasonCounts?.reason_recorded_count, icon: ClipboardCheck, color: "green" },
    { status: "missing", label: "quality.missingJobs", count: reasonCounts?.reason_missing_count, icon: ClipboardList, color: "purple" },
  ] as const;
  return <section className="quality-summary" aria-label={t("quality.summary")} aria-busy={summary === undefined}>
    <article className="metric-card">
      <span className="metric-icon blue" aria-hidden="true"><CarFront size={21} /></span>
      <div><strong>{formatCount(summary?.vehicle_count)}</strong><span>{t("quality.returnedVehicles")}</span></div>
    </article>
    <article className="metric-card">
      <span className="metric-icon orange" aria-hidden="true"><Clock3 size={21} /></span>
      <div>
        <strong>{summary?.average_days_to_return == null
          ? "—" : t("quality.averageValue", { count: formatNumber(summary.average_days_to_return, language) })}</strong>
        <span>{t("quality.averageDays")}</span>
        {summary && <small className="muted-text">{summary.measured_returns === 0
          ? t("quality.noMeasuredReturns")
          : t("quality.measuredReturns", { count: formatNumber(summary.measured_returns, language) })}</small>}
      </div>
    </article>
    <div className="quality-summary-filters">
      {statusCards.map(({ status, label, count, icon: Icon, color }) => <button key={status} type="button"
        className="metric-card quality-summary-filter" aria-pressed={reasonStatus === status}
        onClick={() => onReasonStatusClick(status)}>
        <span className={`metric-icon ${color}`} aria-hidden="true"><Icon size={21} /></span>
        <span className="quality-summary-filter-copy">
          <span className="quality-summary-filter-value">
            <strong>{formatCount(count)}</strong>
            {status && count !== undefined && <small>{percentFormat.format(totalJobs ? count / totalJobs : 0)}</small>}
          </span>
          <span>{t(label)}</span>
        </span>
      </button>)}
    </div>
    <div className="quality-reason-distribution">
      <div ref={reasonTrack} className="quality-reason-track" role="group" aria-label={t("quality.reasonStatus")}>
        {distribution.filter(({ share }) => share > 0).map(({ status, label, share, count, midpoint }) => <button key={status}
          type="button" className={`quality-reason-segment quality-reason-${status}`} style={{ width: `${share * 100}%` }}
          aria-label={`${label} ${percentFormat.format(share)}`} aria-pressed={reasonStatus === status}
          data-tooltip-dismissed={dismissedTooltip === status}
          data-tooltip-touched={touchedTooltip === status && reasonStatus === status}
          aria-describedby={`${tooltipId}-${status}-count`}
          onPointerLeave={(event) => {
            if (event.pointerType === "mouse") setDismissedTooltip(undefined);
          }}
          onPointerDown={(event) => { touchActivation.current = event.pointerType === "touch"; }}
          onPointerCancel={() => { touchActivation.current = false; }}
          onPointerEnter={(event) => {
            if (event.pointerType === "mouse") {
              setTouchedTooltip(undefined);
              setDismissedTooltip(undefined);
            }
          }}
          onFocus={() => setDismissedTooltip(undefined)}
          onKeyDown={(event) => {
            if (event.key === "Escape") {
              setTouchedTooltip(undefined);
              setDismissedTooltip(status);
            }
          }}
          onClick={(event) => {
            const tapped = touchActivation.current && event.detail > 0;
            touchActivation.current = false;
            setDismissedTooltip(tapped && reasonStatus === status ? status : undefined);
            setTouchedTooltip(tapped && reasonStatus !== status ? status : undefined);
            onReasonStatusClick(status);
          }}>
          <span className="quality-reason-tooltip" role="tooltip"
            style={{ insetInlineStart: `clamp(0px, calc(${midpoint * 100}% - 5rem), calc(100% - 10rem))` }}>
            <strong>{label}</strong>
            <span id={`${tooltipId}-${status}-count`}>{t("quality.segmentJobCount", { count: formatCount(count) })}</span>
            <span>{percentFormat.format(share)}</span>
          </span>
        </button>)}
      </div>
      <div className="quality-reason-legend" aria-hidden="true">
        {distribution.map(({ status, label }) => <span key={status}><i className={`quality-reason-${status}`} />{label}</span>)}
      </div>
    </div>
  </section>;
}

function WarrantyCounts({ counts, selected, onSelect }: {
  counts?: RepeatRepairQualitySummary["warranty_counts"];
  selected: RepeatRepairQualityFilters["warrantyStatus"];
  onSelect: (status: RepeatRepairQualityFilters["warrantyStatus"]) => void;
}) {
  const { language, t } = useI18n();
  const tooltipId = useId();
  const track = useRef<HTMLDivElement>(null);
  const touchActivation = useRef(false);
  const [tooltipDismissed, setTooltipDismissed] = useState(false);
  const [touchedStatus, setTouchedStatus] = useState<(typeof warrantyFilters)[number]>();
  useEffect(() => {
    function dismissTooltip(event: KeyboardEvent) {
      if (event.key !== "Escape") return;
      if (track.current?.matches(":hover, :focus-within")) setTooltipDismissed(true);
      setTouchedStatus(undefined);
    }
    document.addEventListener("keydown", dismissTooltip);
    return () => document.removeEventListener("keydown", dismissTooltip);
  }, []);
  useEffect(() => {
    if (!touchedStatus) return;
    function dismissOnOutsidePress(event: PointerEvent) {
      if (event.target instanceof Node && !track.current?.contains(event.target)) {
        setTouchedStatus(undefined);
      }
    }
    document.addEventListener("pointerdown", dismissOnOutsidePress);
    return () => document.removeEventListener("pointerdown", dismissOnOutsidePress);
  }, [touchedStatus]);

  const totalJobs = counts && Object.values(counts).reduce((total, count) => total + count, 0);
  const percentFormat = new Intl.NumberFormat(language === "tr" ? "tr-TR" : "en-GB", {
    style: "percent", maximumFractionDigits: 1,
  });
  let precedingShare = 0;
  const distribution = warrantyFilters.map((status) => {
    const count = counts?.[status];
    const share = totalJobs && count ? count / totalJobs : 0;
    const midpoint = precedingShare + share / 2;
    precedingShare += share;
    return { status, label: t(`warranty.status.${status}`), count, share, midpoint };
  });
  const cards = [{ status: "" as const, label: t("quality.allJobs"), count: totalJobs, share: 0 }, ...distribution];
  const toggleStatus = (status: RepeatRepairQualityFilters["warrantyStatus"]) => onSelect(selected === status ? "" : status);

  return <section className="panel quality-warranty-counts" aria-labelledby="quality-warranty-counts" aria-busy={counts === undefined}>
    <h3 id="quality-warranty-counts">{t("quality.warrantyCounts")}</h3>
    <div className="quality-warranty-grid">
      {cards.map(({ status, label, count, share }) => <button key={status} type="button" className="quality-warranty-card quality-summary-filter"
        aria-pressed={selected === status} onClick={() => toggleStatus(status)}>
        <span className="quality-warranty-label">
          {status && <i className={`quality-warranty-swatch quality-warranty-${status}`} aria-hidden="true" />}
          {label}
        </span>
        <span className="quality-summary-filter-value">
          <strong>{count === undefined ? "—" : formatNumber(count, language)}</strong>
          {status && count !== undefined && <small>{percentFormat.format(share)}</small>}
        </span>
      </button>)}
    </div>
    <div ref={track} className="quality-warranty-track" data-filtered={Boolean(selected)} data-tooltip-dismissed={tooltipDismissed}
      role="group" aria-label={t("warranty.status")} aria-hidden={!totalJobs}>
      {distribution.filter(({ share }) => share > 0).map(({ status, label, count, share, midpoint }) =>
        <div key={status} className="quality-warranty-bar-item" style={{ width: `${share * 100}%` }}
          data-tooltip-touched={selected === status && touchedStatus === status}
          onPointerEnter={(event) => {
            setTooltipDismissed(false);
            if (event.pointerType === "mouse") setTouchedStatus(undefined);
          }}>
          <button type="button" className={`quality-warranty-segment quality-warranty-${status}`}
            aria-label={`${label} ${percentFormat.format(share)}`} aria-describedby={`${tooltipId}-${status}-count`}
            aria-pressed={selected === status} onFocus={() => setTooltipDismissed(false)}
            onPointerDown={(event) => { touchActivation.current = event.pointerType === "touch"; }}
            onPointerCancel={() => { touchActivation.current = false; }}
            onClick={(event) => {
              const tapped = touchActivation.current && event.detail > 0;
              touchActivation.current = false;
              setTouchedStatus(tapped && selected !== status ? status : undefined);
              setTooltipDismissed(tapped && selected === status);
              toggleStatus(status);
            }} />
          <span className="quality-warranty-tooltip" role="tooltip"
            style={{ insetInlineStart: `clamp(0px, calc(${midpoint * 100}% - 5rem), calc(100% - 10rem))` }}>
            <strong>{label}</strong>
            <span id={`${tooltipId}-${status}-count`}>{t("quality.segmentJobCount", { count: formatNumber(count ?? 0, language) })}</span>
            <span>{percentFormat.format(share)}</span>
          </span>
        </div>)}
    </div>
  </section>;
}

function RepairRecord({ row, canManage, onRefresh, onWarrantySaved }: {
  row: RepeatRepairQualityRow;
  canManage: boolean;
  onRefresh: () => void;
  onWarrantySaved: () => void;
}) {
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
        <section className="return-warranty" aria-label={t("warranty.terms")}>
          <h5>{t("warranty.terms")}</h5>
          <WarrantyTerms terms={row.warranty_terms} returnedAt={row.returned_at} />
        </section>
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
        <ReturnWarranty row={row} canManage={canManage} onRefresh={onRefresh} onSaved={onWarrantySaved} />
      </section>
    </div>
  </li>;
}

export default function QualityPage({ vehicles, role }: { vehicles: Vehicle[]; role: WorkshopRole }) {
  const { language, t } = useI18n();
  const [filters, setFilters] = useState(EMPTY_FILTERS);
  const [draft, setDraft] = useState(EMPTY_FILTERS);
  const [offset, setOffset] = useState(0);
  const [revision, setRevision] = useState(0);
  const requestKey = JSON.stringify([filters, offset, revision]);
  const reasonCountsKey = JSON.stringify([{ ...filters, reasonStatus: "" }, revision]);
  const warrantyCountsKey = JSON.stringify([{ ...filters, warrantyStatus: "" }, revision]);
  const [loaded, setLoaded] = useState<{
    key: string; reasonCountsKey: string; warrantyCountsKey: string; result: RepeatRepairQualityPage | null;
  }>();
  const [reviewers, setReviewers] = useState<RepeatRepairQualityReviewer[] | null>();
  const result = loaded?.key === requestKey ? loaded.result : undefined;
  const reasonCounts = loaded?.reasonCountsKey === reasonCountsKey ? loaded.result?.summary : undefined;
  const warrantyCounts = loaded?.warrantyCountsKey === warrantyCountsKey ? loaded.result?.summary.warranty_counts : undefined;
  const hasFilters = Object.values(filters).some(Boolean);
  const refresh = () => setRevision((current) => current + 1);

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
      .then((result) => { if (!controller.signal.aborted) setLoaded({ key: requestKey, reasonCountsKey, warrantyCountsKey, result }); })
      .catch(() => { if (!controller.signal.aborted) setLoaded({ key: requestKey, reasonCountsKey, warrantyCountsKey, result: null }); });
    return () => controller.abort();
  }, [filters, offset, requestKey, reasonCountsKey, warrantyCountsKey]);

  return <div className="page-stack">
    <section className="page-title-row">
      <div><h2>{t("quality.title")}</h2><p>{t("quality.subtitle")}</p></div>
      <button type="button" className="ghost-button" disabled={result === undefined} onClick={refresh}>
        <RefreshCw size={16} aria-hidden="true" /> {t("common.refresh")}
      </button>
    </section>
    <QualityFilters vehicles={vehicles} reviewers={reviewers} applied={filters} draft={draft} onDraftChange={setDraft} onApply={(next) => {
      setFilters(next);
      setOffset(0);
    }} />
    {loaded?.result && result !== null && <QualitySummary summary={result?.summary} reasonCounts={reasonCounts} reasonStatus={filters.reasonStatus}
      onReasonStatusClick={(status) => {
        const reasonStatus = filters.reasonStatus === status ? "" : status;
        setDraft((current) => ({ ...current, reasonStatus }));
        if (reasonStatus !== filters.reasonStatus) {
          setFilters({ ...filters, reasonStatus });
          setOffset(0);
        }
      }} />}
    {loaded?.result && result !== null && <WarrantyCounts counts={warrantyCounts} selected={filters.warrantyStatus}
      onSelect={(warrantyStatus) => {
        setDraft((current) => ({ ...current, warrantyStatus }));
        if (warrantyStatus !== filters.warrantyStatus) {
          setFilters((current) => ({ ...current, warrantyStatus }));
          setOffset(0);
        }
      }} />}
    {result &&
      <div className="quality-export">
        <PdfDownloadButton key={JSON.stringify(filters)} pdfPath={(locale) => api.repeatRepairQualityPdfPath(filters, locale)} />
        <a className="ghost-button" href={api.repeatRepairQualityCsvUrl(filters, language)}>
          <Download size={16} aria-hidden="true" /> {t("inventory.exportMovements")}
        </a>
      </div>}
    {result === undefined ? <p className="loading-card" role="status">{t("common.loading")}</p>
      : result === null ? <p className="inline-warning" role="alert">{t("quality.loadError")}</p>
        : result.rows.length ? <ul className="quality-records">{result.rows.map((row) =>
          <RepairRecord key={row.work_order_id} row={row} canManage={role !== "mechanic"} onRefresh={refresh}
            onWarrantySaved={() => {
              if (filters.warrantyStatus) setOffset(0);
              refresh();
            }} />)}</ul>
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
