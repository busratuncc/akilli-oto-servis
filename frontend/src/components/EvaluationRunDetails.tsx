import { useMemo, useState } from "react";
import { Download } from "lucide-react";
import { Link } from "react-router-dom";

import { api } from "../api";
import { useI18n } from "../i18n";
import type { EvaluationMode, EvaluationQueryKind, EvaluationRun, WorkOrder } from "../types";
import { orderCode } from "../utils";

export const evaluationQueryKinds: EvaluationQueryKind[] = ["general", "colloquial", "typo"];
const pageSize = 15;

function CaseLink({ id, orders }: { id: string; orders: Map<string, WorkOrder> }) {
  const { t } = useI18n();
  return orders.has(id)
    ? <Link className="vehicle-history-link" to={`/work-orders?order=${id}`}>{orderCode(id)}</Link>
    : <span>{orderCode(id)} · {t("evaluation.caseUnavailable")}</span>;
}

export function EvaluationRunDetails({ run, orders }: { run: EvaluationRun; orders: Map<string, WorkOrder> }) {
  const { t } = useI18n();
  const [mode, setMode] = useState<EvaluationMode | "all">("all");
  const [outcome, setOutcome] = useState<"all" | "miss" | "hit">("all");
  const [kind, setKind] = useState<EvaluationQueryKind | "all" | "unknown">("all");
  const [dtc, setDtc] = useState<"all" | "with" | "without">("all");
  const [page, setPage] = useState(1);

  const matches = useMemo(() => run.details.filter((detail) =>
    (mode === "all" || mode === detail.mode)
    && (outcome === "all" || (outcome === "hit") === (detail.rank !== null))
    && (kind === "all" || (kind === "unknown" ? detail.query_kind == null : kind === detail.query_kind))
    && (dtc === "all" || (detail.query_text != null && (dtc === "with") === Boolean(detail.dtc_code)))
  ), [run.details, mode, outcome, kind, dtc]);
  const hitCount = matches.filter((row) => row.rank !== null).length;
  const pageCount = Math.max(1, Math.ceil(matches.length / pageSize));

  return <section className="panel evaluation-results" aria-labelledby="evaluation-results-heading">
    <div className="panel-heading">
      <h3 id="evaluation-results-heading">{t("evaluation.runResults")}</h3>
      <a className="ghost-button" href={api.evaluationRunCsvUrl(run.id)}><Download size={16} /> {t("evaluation.exportCsv")}</a>
    </div>
    <div className="evaluation-results-filters">
      <label><span id="evaluation-filter-method">{t("evaluation.method")}</span><select aria-labelledby="evaluation-filter-method" value={mode} onChange={(event) => { setMode(event.target.value as typeof mode); setPage(1); }}>
        <option value="all">{t("common.all")}</option>
        {run.modes.map((value) => <option key={value} value={value}>{t(`evaluation.mode.${value}`)}</option>)}
      </select></label>
      <label><span id="evaluation-filter-outcome">{t("evaluation.outcome")}</span><select aria-labelledby="evaluation-filter-outcome" value={outcome} onChange={(event) => { setOutcome(event.target.value as typeof outcome); setPage(1); }}>
        <option value="all">{t("common.all")}</option>
        <option value="miss">{t("evaluation.missesOnly")}</option>
        <option value="hit">{t("evaluation.hitsOnly")}</option>
      </select></label>
      <label><span id="evaluation-filter-kind">{t("evaluation.queryKind")}</span><select aria-labelledby="evaluation-filter-kind" value={kind} onChange={(event) => { setKind(event.target.value as typeof kind); setPage(1); }}>
        <option value="all">{t("common.all")}</option>
        {evaluationQueryKinds.map((value) => <option key={value} value={value}>{t(`evaluation.kind.${value}`)}</option>)}
        {run.details.some((row) => row.query_kind == null) && <option value="unknown">{t("evaluation.kind.unknown")}</option>}
      </select></label>
      <label><span id="evaluation-filter-dtc">{t("evaluation.dtc")}</span><select aria-labelledby="evaluation-filter-dtc" value={dtc} onChange={(event) => { setDtc(event.target.value as typeof dtc); setPage(1); }}>
        <option value="all">{t("common.all")}</option>
        <option value="with">{t("evaluation.withDtc")}</option>
        <option value="without">{t("evaluation.withoutDtc")}</option>
      </select></label>
    </div>

    <p className="evaluation-results-count" role="status">{t("evaluation.resultCounts", { hit: hitCount, miss: matches.length - hitCount })}</p>
    {matches.length === 0 && <p className="muted-text">{t("evaluation.emptyResults")}</p>}
    <div className="evaluation-result-list">
      {matches.slice((page - 1) * pageSize, page * pageSize).map((detail) => <details key={`${detail.query_id}:${detail.mode}`}>
        <summary>
          <strong>{detail.query_name}</strong>
          <span>{t(`evaluation.mode.${detail.mode}`)}</span>
          <span className={detail.rank !== null ? "rank-hit" : "rank-miss"}>
            {detail.rank !== null ? t("evaluation.foundAt", { rank: detail.rank })
              : t(detail.result_work_order_ids.length ? "evaluation.notFound" : "evaluation.noResults")}
          </span>
          <small>{detail.latency_ms.toFixed(1)} ms</small>
        </summary>
        <div className="evaluation-result-body">
          {detail.query_text != null ? <>
            <p>{detail.query_text}</p>
            <small>{t(`evaluation.kind.${detail.query_kind ?? "unknown"}`)} · {detail.dtc_code ?? t("evaluation.withoutDtc")}</small>
          </> : <small>{t("evaluation.snapshotUnavailable")}</small>}
          <p><strong>{t("evaluation.expectedCase")}</strong> · <CaseLink id={detail.expected_work_order_id} orders={orders} /></p>
          {detail.result_work_order_ids.length > 0 && <div>
            <strong>{t("evaluation.returnedCases")}</strong>
            <ol>{detail.result_work_order_ids.map((id) => <li key={id}><CaseLink id={id} orders={orders} /></li>)}</ol>
          </div>}
        </div>
      </details>)}
    </div>
    {pageCount > 1 && <div className="evaluation-results-pages">
      <button type="button" className="ghost-button" disabled={page <= 1} onClick={() => setPage(page - 1)}>{t("evaluation.previousPage")}</button>
      <span>{t("evaluation.pageNumber", { page, total: pageCount })}</span>
      <button type="button" className="ghost-button" disabled={page >= pageCount} onClick={() => setPage(page + 1)}>{t("evaluation.nextPage")}</button>
    </div>}
  </section>;
}
