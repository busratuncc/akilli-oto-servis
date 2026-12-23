import { useCallback, useEffect, useId, useMemo, useRef, useState } from "react";
import { Download, X } from "lucide-react";
import { Link, useLocation, useSearchParams } from "react-router-dom";

import { api } from "../api";
import { useI18n } from "../i18n";
import type { Notify, PartReminderBatch, PartReminderBatchHistory, PartReminderHistoryFilters, PartReminderReadUnit, PartReminderSavedCriteria, PartReminderSavedFilter, PartReminderSender, PartReminderSummary } from "../types";
import { formatDate, formatDateOnly, formatNumber, orderCode } from "../utils";
import { PartReminderSavedFilters, type SavedFilterEditor } from "./PartReminderSavedFilters";
import { PdfDownloadButton } from "./PdfDownloadButton";

const emptyFilters: PartReminderHistoryFilters = {
  start_date: "", end_date: "", sender_id: "", technician_id: "", outcome: "", read_state: "", read_duration: "",
  min_read_seconds: "", max_read_seconds: "", sort: "", search: "",
};
const outcomes = ["sent", "skipped", "failed"] as const;
const readFilters = ["read", "unread", "read_late"] as const;
const readRangeFields = [
  ["min_read_seconds", "min_read_unit", "queue.reminderMinReadDuration", "queue.reminderMinReadUnit"],
  ["max_read_seconds", "max_read_unit", "queue.reminderMaxReadDuration", "queue.reminderMaxReadUnit"],
] as const;
const maxReadSeconds = 315537897599;
const readUnits = [
  ["seconds", 1, "queue.reminderUnitSeconds"],
  ["minutes", 60, "queue.reminderUnitMinutes"],
  ["hours", 3600, "queue.reminderUnitHours"],
] as const;
type ReadRangeField = typeof readRangeFields[number][0];
type ReadBound = { value: string; unit: PartReminderReadUnit };
type ReadBounds = Record<ReadRangeField, ReadBound>;
const emptyReadBounds: ReadBounds = {
  min_read_seconds: { value: "", unit: "seconds" },
  max_read_seconds: { value: "", unit: "seconds" },
};
const summaryLabels = {
  sent: "queue.reminderSummary.sent",
  skipped: "queue.reminderSummary.skipped",
  failed: "queue.reminderSummary.failed",
  read: "queue.reminderRead.read",
  unread: "queue.reminderRead.unread",
  read_late: "queue.reminderReadLate",
} as const;
const durationFilters = [
  ["shortest", "shortest_read_delay_seconds", "queue.reminderShortestReadDelay"],
  ["longest", "longest_read_delay_seconds", "queue.reminderLongestReadDelay"],
] as const;
const sortLabels = {
  "": "queue.reminderSortNewest",
  read_asc: "queue.reminderSortReadAsc",
  read_desc: "queue.reminderSortReadDesc",
} as const;

function withHistoryFilters(search: URLSearchParams, filters: PartReminderHistoryFilters, bounds: ReadBounds) {
  const params = new URLSearchParams(search);
  for (const [name, value] of Object.entries({ ...filters, search: filters.search.trim() })) {
    if (value) params.set(name, value);
    else params.delete(name);
  }
  for (const [field, parameter] of readRangeFields) {
    const { unit } = bounds[field];
    if (filters[field] && unit !== "seconds") params.set(parameter, unit);
    else params.delete(parameter);
  }
  return params;
}

function formatReadDelay(seconds: number, language: "tr" | "en") {
  const units = language === "tr" ? ["gün", "sa", "dk", "sn"] : ["d", "h", "min", "s"];
  const parts: string[] = [];
  let remaining = seconds;
  [86400, 3600, 60, 1].forEach((size, index) => {
    const count = Math.floor(remaining / size);
    remaining %= size;
    if (count) parts.push(`${count} ${units[index]}`);
  });
  return parts.length ? parts.join(" ") : `0 ${units[3]}`;
}

function displayReadDelay(seconds: number | null | undefined, language: "tr" | "en") {
  return seconds == null ? "—" : formatReadDelay(seconds, language);
}

function readBoundFromUrl(seconds: string, unitParam: string | null): ReadBound {
  const unit = readUnits.find(([value, multiplier]) =>
    value === unitParam && Number(seconds) % multiplier === 0,
  );
  return unit && seconds !== ""
    ? { value: String(Number(seconds) / unit[1]), unit: unit[0] }
    : { value: seconds, unit: "seconds" };
}

function readBoundInSeconds({ value, unit }: ReadBound): number | null {
  if (value === "") return null;
  if (!/^[0-9]+$/.test(value)) return NaN;
  const multiplier = readUnits.find(([name]) => name === unit)?.[1] ?? 1;
  return Number(value) * multiplier;
}

function savedFilterValues({
  min_read_seconds, max_read_seconds, min_read_unit, max_read_unit, ...criteria
}: PartReminderSavedCriteria) {
  const minimum = min_read_seconds?.toString() ?? "";
  const maximum = max_read_seconds?.toString() ?? "";
  return {
    filters: { ...emptyFilters, ...criteria, min_read_seconds: minimum, max_read_seconds: maximum },
    readBounds: {
      min_read_seconds: readBoundFromUrl(minimum, min_read_unit ?? null),
      max_read_seconds: readBoundFromUrl(maximum, max_read_unit ?? null),
    },
  };
}

type HistoryFilterAction = { apply: (filters: PartReminderHistoryFilters, bounds: ReadBounds) => void; editor?: never }
  | { editor: SavedFilterEditor; apply?: never };

function HistoryFilters({ filters, readBounds, senders, technicians, busy, apply, editor }: {
  filters: PartReminderHistoryFilters;
  readBounds: ReadBounds;
  senders: PartReminderSender[];
  technicians: PartReminderSender[];
  busy: boolean;
} & HistoryFilterAction) {
  const { t } = useI18n();
  const technicianFilterId = useId();
  const readFilterId = useId();
  const [draft, setDraft] = useState(filters);
  const [bounds, setBounds] = useState(readBounds);
  const [name, setName] = useState(editor?.name ?? "");
  const reversed = !!draft.start_date && !!draft.end_date && new Date(draft.start_date) > new Date(draft.end_date);
  const minimum = readBoundInSeconds(bounds.min_read_seconds);
  const maximum = readBoundInSeconds(bounds.max_read_seconds);
  const invalidDuration = [minimum, maximum].some((seconds) =>
    seconds !== null && (!Number.isSafeInteger(seconds) || seconds > maxReadSeconds),
  );
  const reversedDuration = minimum !== null && maximum !== null && minimum > maximum;
  const criteria = {
    ...draft, search: draft.search.trim(), min_read_seconds: minimum === null ? "" : String(minimum),
    max_read_seconds: maximum === null ? "" : String(maximum),
  };
  const cannotSubmit = busy || reversed || invalidDuration || reversedDuration ||
    Boolean(editor && (!name.trim() || !Object.values(criteria).some(Boolean)));
  const dirty = Object.values(draft).some(Boolean) || Object.values(filters).some(Boolean) ||
    Object.values(bounds).some(({ value, unit }) => value !== "" || unit !== "seconds");

  const copying = editor?.mode === "copy";
  const formLabel = copying ? "queue.reminderCopySharedFilter" : editor ? "queue.reminderEditFilter" : "queue.reminderFilters";
  const submitLabel = copying ? "queue.reminderSaveFilterCopy" : editor ? "common.save" : "vehicleHistory.applyDates";

  return <form aria-label={t(formLabel)} onSubmit={(event) => {
    event.preventDefault();
    if (cannotSubmit) return;
    if (editor) editor.save(name, criteria, { minimum: bounds.min_read_seconds.unit, maximum: bounds.max_read_seconds.unit });
    else apply(criteria, bounds);
  }}>
    <fieldset className="clean-fieldset queue-reminder-filter-fields" disabled={!!editor && busy}>
      <div className="vehicle-history-filter-controls">
        {editor && <label>{t("queue.reminderSavedFilterName")}
          <input autoFocus value={name} onChange={(event) => setName(event.target.value)}
            maxLength={80} autoComplete="off" required />
        </label>}
        <label>{t("queue.reminderOrderSearch")}<input type="search" maxLength={120} value={draft.search}
          placeholder={t("queue.reminderOrderSearchPlaceholder")}
          onChange={(event) => setDraft({ ...draft, search: event.target.value })} /></label>
        <label>{t("vehicleHistory.startDate")}<input type="date" value={draft.start_date}
          onChange={(event) => setDraft({ ...draft, start_date: event.target.value })} /></label>
        <label>{t("vehicleHistory.endDate")}<input type="date" value={draft.end_date}
          onChange={(event) => setDraft({ ...draft, end_date: event.target.value })} /></label>
        <label>{t("queue.reminderSender")}<select value={draft.sender_id}
          onChange={(event) => setDraft({ ...draft, sender_id: event.target.value })}>
          <option value="">{t("queue.allReminderSenders")}</option>
          {draft.sender_id && !senders.some(({ id }) => id === draft.sender_id) &&
            <option value={draft.sender_id}>{t("queue.reminderSender")}</option>}
          {senders.map(({ id, name }) => <option key={id} value={id}>{name}</option>)}
        </select></label>
        <label><span id={technicianFilterId}>{t("queue.reminderTechnician")}</span>
          <select aria-labelledby={technicianFilterId} value={draft.technician_id}
            onChange={(event) => setDraft({ ...draft, technician_id: event.target.value })}>
            <option value="">{t("queue.allReminderTechnicians")}</option>
            {draft.technician_id && !technicians.some(({ id }) => id === draft.technician_id) &&
              <option value={draft.technician_id}>{t("queue.reminderTechnician")}</option>}
            {technicians.map(({ id, name }) => <option key={id} value={id}>{name}</option>)}
        </select></label>
        <label>{t("queue.reminderOutcome")}<select value={draft.outcome}
          onChange={(event) => setDraft({ ...draft, outcome: event.target.value as PartReminderHistoryFilters["outcome"] })}>
          <option value="">{t("queue.allReminderOutcomes")}</option>
          {outcomes.map((status) => <option key={status} value={status}>{t(`queue.reminderResult.${status}`)}</option>)}
        </select></label>
        <label><span id={readFilterId}>{t("queue.reminderReadFilter")}</span>
          <select aria-labelledby={readFilterId} value={draft.read_state}
            onChange={(event) => setDraft({ ...draft, read_state: event.target.value as PartReminderHistoryFilters["read_state"] })}>
            <option value="">{t("queue.allReminderReadStates")}</option>
            {readFilters.map((status) => <option key={status} value={status}>{t(summaryLabels[status])}</option>)}
          </select></label>
        <label>{t("queue.reminderSort")}<select value={draft.sort}
          onChange={(event) => setDraft({ ...draft, sort: event.target.value as PartReminderHistoryFilters["sort"] })}>
          {Object.entries(sortLabels).map(([value, label]) => <option key={value} value={value}>{t(label)}</option>)}
        </select></label>
        {editor && <label>{t("queue.reminderDurationSelection")}<select value={draft.read_duration}
          onChange={(event) => setDraft({ ...draft, read_duration: event.target.value as PartReminderHistoryFilters["read_duration"] })}>
          <option value="">{t("common.all")}</option>
          {durationFilters.map(([value, , label]) => <option key={value} value={value}>{t(label)}</option>)}
        </select></label>}
        {readRangeFields.map(([field, , label, unitLabel]) => <div key={field} className="queue-reminder-read-bound">
          <label htmlFor={readFilterId + field}>{t(label)}</label>
          <input id={readFilterId + field} type="number" min={0} step={1} inputMode="numeric" value={bounds[field].value}
            aria-invalid={invalidDuration || reversedDuration}
            onChange={(event) => setBounds({ ...bounds, [field]: { ...bounds[field], value: event.target.value } })} />
          <select aria-label={t(unitLabel)} value={bounds[field].unit}
            onChange={(event) => setBounds({ ...bounds, [field]: { ...bounds[field], unit: event.target.value as PartReminderReadUnit } })}>
            {readUnits.map(([unit, , unitName]) => <option key={unit} value={unit}>{t(unitName)}</option>)}
          </select>
        </div>)}
        <div className="vehicle-history-filter-actions">
          <button type="submit" className="secondary-button" disabled={cannotSubmit}>
            {t(submitLabel)}
          </button>
          {editor ? <button type="button" className="ghost-button" onClick={editor.cancel}>{t("common.cancel")}</button>
            : <button type="button" className="ghost-button" disabled={busy || !dirty} onClick={() => {
              setDraft(emptyFilters);
              setBounds(emptyReadBounds);
              apply(emptyFilters, emptyReadBounds);
            }}>{t("vehicleHistory.clearDates")}</button>}
        </div>
      </div>
    </fieldset>
    {reversed && <p className="inline-warning" role="alert">{t("vehicleHistory.reversedDates")}</p>}
    {invalidDuration && <p className="inline-warning" role="alert">{t("queue.reminderReadRangeInvalid")}</p>}
    {!invalidDuration && reversedDuration &&
      <p className="inline-warning" role="alert">{t("queue.reminderReadRangeReversed")}</p>}
  </form>;
}

function describeHistoryFilters({ filters, readBounds, senders, technicians, language, t }: {
  filters: PartReminderHistoryFilters;
  readBounds: ReadBounds;
  senders: PartReminderSender[];
  technicians: PartReminderSender[];
  language: ReturnType<typeof useI18n>["language"];
  t: ReturnType<typeof useI18n>["t"];
}) {
  const { start_date, end_date, sender_id, technician_id, outcome, read_state, read_duration, search, sort } = filters;
  const durationLabel = durationFilters.find(([filter]) => filter === read_duration)?.[2];
  const unknownName = t("queue.reminderFilterNameUnknown");
  const items: [keyof PartReminderHistoryFilters, string, string][] = [
    ["start_date", "vehicleHistory.startDate", start_date && (Number.isNaN(Date.parse(start_date)) ? start_date : formatDateOnly(start_date, language))],
    ["end_date", "vehicleHistory.endDate", end_date && (Number.isNaN(Date.parse(end_date)) ? end_date : formatDateOnly(end_date, language))],
    ["sender_id", "queue.reminderSender", sender_id && (senders.find(({ id }) => id === sender_id)?.name ?? unknownName)],
    ["technician_id", "queue.reminderTechnician", technician_id && (technicians.find(({ id }) => id === technician_id)?.name ?? unknownName)],
    ["outcome", "queue.reminderOutcome", outcome && t(`queue.reminderResult.${outcome}`)],
    ["read_state", "queue.reminderReadFilter", read_state && t(summaryLabels[read_state])],
    ["read_duration", "queue.reminderDurationSelection", durationLabel ? t(durationLabel) : ""],
    ["search", "queue.reminderSearchFilter", search],
    ["sort", "queue.reminderSort", sort && t(sortLabels[sort])],
  ];
  for (const [field, , label] of readRangeFields) {
    const { value, unit } = readBounds[field];
    const unitLabel = t(`queue.reminderBoundUnit.${unit}${Number(value) === 1 ? ".one" : ""}`);
    items.push([field, label, value && `${value} ${unitLabel}`]);
  }
  return items;
}

function AppliedHistoryFilters({ filters, readBounds, senders, technicians, busy, remove, clear }: {
  filters: PartReminderHistoryFilters;
  readBounds: ReadBounds;
  senders: PartReminderSender[];
  technicians: PartReminderSender[];
  busy: boolean;
  remove: (field: keyof PartReminderHistoryFilters) => void;
  clear: () => void;
}) {
  const { language, t } = useI18n();
  const headingId = useId();
  const buttonRefs = useRef<Partial<Record<keyof PartReminderHistoryFilters, HTMLButtonElement | null>>>({});
  const active = describeHistoryFilters({ filters, readBounds, senders, technicians, language, t })
    .filter(([, , value]) => value !== "");
  if (!active.length) return null;

  return <section className="queue-reminder-applied-filters" aria-labelledby={headingId}>
    <div className="queue-reminder-result-heading">
      <h4 id={headingId} tabIndex={-1}>{t("queue.reminderAppliedFilters")}</h4>
      <button type="button" className="ghost-button" disabled={busy} onClick={clear}>
        {t("queue.reminderClearAllFilters")}
      </button>
    </div>
    <ul>
      {active.map(([field, label, value], index) => <li key={field}>
        <button type="button" className="ghost-button" disabled={busy}
          ref={(button) => { buttonRefs.current[field] = button; }}
          aria-label={t("queue.reminderRemoveFilter", { label: t(label), value })}
          onClick={(event) => {
            if (event.currentTarget === document.activeElement) {
              const sibling = active[index + 1] ?? active[index - 1];
              if (sibling) buttonRefs.current[sibling[0]]?.focus();
              else event.currentTarget.closest(".queue-reminder-history")?.querySelector<HTMLElement>("h3")?.focus();
            }
            remove(field);
          }}>
          <span><strong>{t(label)}</strong> · {value}</span>
          <X size={15} aria-hidden="true" />
        </button>
      </li>)}
    </ul>
  </section>;
}

function ReminderBatch({ batch, open, busy, retry }: {
  batch: PartReminderBatch;
  open: boolean;
  busy: boolean;
  retry: (id: string) => void;
}) {
  const { language, t } = useI18n();
  const counts = { sent: 0, skipped: 0, failed: 0 };
  for (const result of batch.results) counts[result.status]++;

  return <details className="queue-reminder-results" open={open}>
    <summary className="queue-reminder-result-heading">
      <span><strong>{batch.actor_name}</strong> · <time dateTime={batch.created_at}>{formatDate(batch.created_at, language, "Europe/Istanbul")}</time>
        {batch.retry_of && ` · ${t("queue.reminderRetry")}`}</span>
      <span className="queue-reminder-result">
        {t("queue.remindersSentCount", { count: counts.sent })}
        {` · ${t("queue.remindersSkippedCount", { count: counts.skipped })}`}
        {counts.failed > 0 && ` · ${t("queue.remindersFailedCount", { count: counts.failed })}`}
      </span>
    </summary>
    <div className="queue-reminder-result-content">
      <ul className="customer-notification-history">
        {batch.results.map((result) => <li key={result.work_order_id}>
          <div className="queue-reminder-result-heading">
            {result.vehicle_code ? <Link to={`/work-orders?order=${result.work_order_id}#part-orders`} className="queue-order-link">
              {orderCode(result.work_order_id)} · {result.vehicle_code} · {result.vehicle_description}
            </Link> : <span>{orderCode(result.work_order_id)}</span>}
            <strong>{t(`queue.reminderResult.${result.status}`)}</strong>
          </div>
          <small>{t(result.status === "sent" ? "queue.reminderRecipient" : "queue.reminderAssignedTechnician", {
            name: result.technician_name ?? t("queue.reminderTechnicianUnknown"),
          })}</small>
          <small>{t("queue.reminderRead." + result.read_state)}
            {result.read_at && <>
              {" · "}<time dateTime={result.read_at}>{formatDate(result.read_at, language, "Europe/Istanbul")}</time>
              {result.read_by_name && " · " + result.read_by_name}
            </>}
          </small>
          {typeof result.read_delay_seconds === "number" && <small>
            {t("queue.reminderReadDelay")} · <time dateTime={`PT${result.read_delay_seconds}S`}>
              {formatReadDelay(result.read_delay_seconds, language)}
            </time>
          </small>}
          {result.reason && <small>{t(`queue.reminderReason.${result.reason}`)}</small>}
        </li>)}
      </ul>
      {batch.can_retry && <button type="button" className="secondary-button" disabled={busy}
        onClick={() => retry(batch.id)}>{t("queue.retryFailedReminders", { count: counts.failed })}</button>}
    </div>
  </details>;
}

export function PartReminderBatchResults({ initialBatch, historyVersion, busy, retry, notify }: {
  initialBatch: PartReminderBatch | null;
  historyVersion: number;
  busy: boolean;
  retry: (id: string) => void;
  notify: Notify;
}) {
  const { language, t } = useI18n();
  const { state } = useLocation();
  const [routeSearch, setSearch] = useSearchParams();
  const [defaultFilter, setDefaultFilter] = useState<PartReminderSavedFilter | null | undefined>(undefined);
  const view = routeSearch.get("reminderView");
  const useDefault = view === "default" ||
    (view !== "unfiltered" && !Object.keys(emptyFilters).some((key) => routeSearch.has(key)));
  const awaitingDefault = useDefault && defaultFilter === undefined;
  const defaultValues = useDefault && defaultFilter ? savedFilterValues(defaultFilter.filters) : null;
  const search = defaultValues ? withHistoryFilters(routeSearch, defaultValues.filters, defaultValues.readBounds) : routeSearch;
  const start_date = search.get("start_date") ?? "";
  const end_date = search.get("end_date") ?? "";
  const sender_id = search.get("sender_id") ?? "";
  const technician_id = search.get("technician_id") ?? "";
  const selectedOutcome = search.get("outcome");
  const outcome = outcomes.find((status) => status === selectedOutcome) ?? "";
  const read_state = readFilters.find((status) => status === search.get("read_state")) ?? "";
  const selectedDuration = search.get("read_duration");
  const read_duration = selectedDuration === "shortest" || selectedDuration === "longest" ? selectedDuration : "";
  const min_read_seconds = search.get("min_read_seconds") ?? "";
  const max_read_seconds = search.get("max_read_seconds") ?? "";
  const minReadUnit = search.get("min_read_unit");
  const maxReadUnit = search.get("max_read_unit");
  const readBounds = {
    min_read_seconds: readBoundFromUrl(min_read_seconds, minReadUnit),
    max_read_seconds: readBoundFromUrl(max_read_seconds, maxReadUnit),
  };
  const reportUnits = { minimum: readBounds.min_read_seconds.unit, maximum: readBounds.max_read_seconds.unit };
  const selectedSort = search.get("sort");
  const sort = selectedSort === "read_asc" || selectedSort === "read_desc" ? selectedSort : "";
  const orderSearch = search.get("search")?.trim() ?? "";
  const filters = useMemo<PartReminderHistoryFilters>(() => ({
    start_date, end_date, sender_id, technician_id, outcome, read_state, read_duration,
    min_read_seconds, max_read_seconds, sort, search: orderSearch,
  }), [start_date, end_date, sender_id, technician_id, outcome, read_state, read_duration,
    min_read_seconds, max_read_seconds, sort, orderSearch]);
  const filterKey = JSON.stringify(filters);
  const requestKey = `${filterKey}/${historyVersion}`;
  const hasFilters = Object.values(filters).some(Boolean);
  const hasDurationBounds = Boolean(min_read_seconds || max_read_seconds);
  const refreshInOrder = Boolean(read_state || read_duration || sort || hasDurationBounds);
  const [batches, setBatches] = useState<PartReminderBatch[]>([]);
  const [senders, setSenders] = useState<PartReminderSender[]>([]);
  const [technicians, setTechnicians] = useState<PartReminderSender[]>([]);
  const [summary, setSummary] = useState<PartReminderSummary | null>(null);
  const [durationOptions, setDurationOptions] = useState<PartReminderBatchHistory["duration_filter_options"]>(null);
  const [nextBefore, setNextBefore] = useState<string | null>(null);
  const [nextBeforeWorkOrder, setNextBeforeWorkOrder] = useState<string | null>(null);
  const [loadedKey, setLoadedKey] = useState("");
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);
  const [formVersion, setFormVersion] = useState(0);
  const historyHeading = useRef<HTMLHeadingElement>(null);
  const activeRequest = useRef<AbortController | null>(null);
  const loadedCursors = useRef<(string | undefined)[]>([]);

  const load = useCallback(async (before?: string, beforeWorkOrder?: string) => {
    activeRequest.current?.abort();
    const controller = new AbortController();
    activeRequest.current = controller;
    const { signal } = controller;
    setLoading(true);
    setFailed(false);
    try {
      const page = await api.partReminderBatches(filters, before, signal, beforeWorkOrder);
      if (signal.aborted) return;
      setBatches((current) => before ? [...current, ...page.batches] : page.batches);
      if (!before) {
        setSenders(page.senders);
        setTechnicians(page.technicians);
        setSummary(page.summary);
        setDurationOptions(page.duration_filter_options);
        loadedCursors.current = [undefined];
      } else {
        loadedCursors.current.push(before);
      }
      setNextBefore(page.next_before);
      setNextBeforeWorkOrder(page.next_before_work_order);
    } catch {
      if (!signal.aborted) {
        if (!before) {
          setBatches(!hasFilters && initialBatch ? [initialBatch] : []);
          setNextBefore(null);
          setNextBeforeWorkOrder(null);
          setSummary(null);
          setDurationOptions(null);
        }
        setFailed(true);
      }
    } finally {
      if (!signal.aborted) {
        if (!before) setLoadedKey(requestKey);
        setLoading(false);
      }
    }
  }, [filters, requestKey, hasFilters, initialBatch]);

  useEffect(() => {
    if (awaitingDefault) return;
    void load();
    return () => activeRequest.current?.abort();
  }, [awaitingDefault, load]);

  useEffect(() => {
    if (busy || loading || failed || loadedKey !== requestKey || (!batches.length && !refreshInOrder)) return;
    const controller = new AbortController();
    let refreshing = false;
    const refresh = () => {
      if (document.hidden || refreshing) return;
      refreshing = true;
      const visiblePages = loadedCursors.current.length;
      async function refreshPages() {
        const pages = [await api.partReminderBatches(filters, undefined, controller.signal)];
        if (refreshInOrder) {
          // Read updates can move results between pages. Follow the new cursors.
          while (pages.length < visiblePages) {
            const last = pages[pages.length - 1];
            const next = last.next_before;
            if (!next || controller.signal.aborted) break;
            pages.push(await api.partReminderBatches(filters, next, controller.signal, last.next_before_work_order ?? undefined));
          }
        } else {
          pages.push(...await Promise.all(loadedCursors.current.slice(1).map((cursor) =>
            api.partReminderBatches(filters, cursor, controller.signal))));
        }
        return pages;
      }
      void refreshPages().then((pages) => {
        if (controller.signal.aborted) return;
        setSummary(pages[0].summary);
        setDurationOptions(pages[0].duration_filter_options);
        if (refreshInOrder) {
          const last = pages[pages.length - 1];
          setBatches(pages.flatMap((page) => page.batches));
          setNextBefore(last.next_before);
          setNextBeforeWorkOrder(last.next_before_work_order);
          loadedCursors.current = [undefined, ...pages.slice(0, -1).map((page) => page.next_before ?? undefined)];
          return;
        }
        const current = new Map(pages.flatMap((page) => page.batches.map((batch) => [batch.id, batch] as const)));
        setBatches((previous) => previous.map((batch) => current.get(batch.id) ?? batch));
      }).catch(() => {}).finally(() => { refreshing = false; });
    };
    const timer = window.setInterval(refresh, 30_000);
    document.addEventListener("visibilitychange", refresh);
    return () => {
      controller.abort();
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", refresh);
    };
  }, [busy, loading, failed, loadedKey, requestKey, batches.length, refreshInOrder, filters]);

  function applyFilters(filters: PartReminderHistoryFilters, bounds = readBounds) {
    const params = withHistoryFilters(routeSearch, filters, bounds);
    if (!Object.keys(emptyFilters).some((key) => params.has(key)) && defaultFilter !== null) {
      params.set("reminderView", "unfiltered");
    } else {
      params.delete("reminderView");
    }
    if (params.toString() !== routeSearch.toString()) setSearch(params, { replace: true, state });
  }

  function applySavedFilter(criteria: PartReminderSavedCriteria) {
    setFormVersion((version) => version + 1);
    const values = savedFilterValues(criteria);
    applyFilters(values.filters, values.readBounds);
  }

  const refreshing = loadedKey !== requestKey;
  const pending = awaitingDefault || loading || refreshing;
  const visibleBatches = refreshing ? (!hasFilters && initialBatch ? [initialBatch] : []) : batches;

  return <section className="panel queue-reminder-history" aria-label={t("queue.reminderHistory")} aria-busy={busy || pending}>
    <div className="queue-reminder-result-heading">
      <h3 ref={historyHeading} tabIndex={-1}>{t("queue.reminderHistory")}</h3>
      {!pending && !failed && (visibleBatches.length > 0 || hasFilters) && <div className="stock-history-export">
        <a className="ghost-button" href={api.partReminderHistoryCsvUrl(filters, language, reportUnits)}>
          <Download size={16} aria-hidden="true" /> {t("inventory.exportMovements")}
        </a>
        <PdfDownloadButton pdfPath={(locale) => api.partReminderHistoryPdfPath(filters, locale, reportUnits)} />
      </div>}
    </div>
    <PartReminderSavedFilters filters={filters} units={reportUnits} busy={busy} onDefaultChange={setDefaultFilter} notify={notify}
      canSave={hasFilters && !pending && !failed} apply={applySavedFilter}
      describe={(criteria) => describeHistoryFilters({ ...savedFilterValues(criteria), senders, technicians, language, t })}
      renderEditor={(filter, editor) => <HistoryFilters key={filter.id} {...savedFilterValues(filter.filters)}
        senders={senders} technicians={technicians} busy={editor.busy} editor={editor} />} />
    <AppliedHistoryFilters filters={filters} readBounds={readBounds} senders={senders} technicians={technicians} busy={busy}
      clear={() => {
        historyHeading.current?.focus();
        applyFilters(emptyFilters, emptyReadBounds);
      }}
      remove={(field) => applyFilters({ ...filters, [field]: "" })} />
    <HistoryFilters key={JSON.stringify([filterKey, minReadUnit, maxReadUnit, formVersion])} filters={filters} readBounds={readBounds}
      senders={senders} technicians={technicians}
      busy={busy || pending} apply={applyFilters} />
    {summary && <section className="queue-reminder-summary-panel" aria-label={t("queue.reminderSummary")}>
      <h4>{t("queue.reminderSummary")}</h4>
      <div className="queue-reminder-summary-cards">
        {outcomes.map((status) => <button key={status} type="button" aria-pressed={outcome === status}
          disabled={busy} onClick={() => applyFilters({ ...filters, outcome: outcome === status ? "" : status })}>
          <span>{t(summaryLabels[status])}</span>
          <strong>{refreshing ? "—" : formatNumber(summary[status], language)}</strong>
        </button>)}
        {readFilters.map((status) => <button key={status} type="button" aria-pressed={read_state === status}
          disabled={busy} onClick={() => applyFilters({ ...filters, read_state: read_state === status ? "" : status })}>
          <span>{t(summaryLabels[status])}</span>
          <strong>{refreshing ? "—" : formatNumber(summary[status], language)}</strong>
        </button>)}
      </div>
      <div className="queue-reminder-summary-cards queue-reminder-duration-metrics">
        <div className="queue-reminder-summary-metric">
          <span>{t("queue.reminderAverageReadDelay")}</span>
          <strong>{displayReadDelay(refreshing ? null : summary.average_read_delay_seconds, language)}</strong>
        </div>
        {durationFilters.map(([filter, key, label]) => {
          const seconds = durationOptions ? durationOptions[filter] : summary[key];
          const selected = read_duration === filter;
          return <button key={key} type="button" aria-pressed={selected}
            disabled={busy || pending || (!selected && seconds == null)}
            onClick={() => applyFilters({ ...filters, read_duration: selected ? "" : filter })}>
            <span>{t(label)}</span>
            <strong>{displayReadDelay(refreshing ? null : seconds, language)}</strong>
          </button>;
        })}
      </div>
    </section>}
    {visibleBatches.map((batch, index) => <ReminderBatch key={sort ? batch.id + "/" + batch.results[0].work_order_id : batch.id}
      batch={batch} open={Boolean(read_duration || sort || hasDurationBounds) || index === 0}
      busy={busy || pending} retry={retry} />)}
    {pending && <p role="status">{t("common.loading")}</p>}
    {!pending && failed && <p role="alert" className="inline-warning">{t("queue.reminderHistoryError")}</p>}
    {!pending && !failed && visibleBatches.length === 0 && <p>{t(hasFilters ? "queue.reminderHistoryNoMatches" : "queue.reminderHistoryEmpty")}</p>}
    {!refreshing && (nextBefore || failed) && <button type="button" className="secondary-button" disabled={busy || pending}
      onClick={() => void load(nextBefore ?? undefined, nextBeforeWorkOrder ?? undefined)}>
      {t(failed ? "common.refresh" : sort ? "queue.moreReminderResults" : "queue.olderReminderBatches")}
    </button>}
  </section>;
}
