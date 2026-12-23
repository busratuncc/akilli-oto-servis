import { RefreshCw, ShieldCheck } from "lucide-react";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";

import { api } from "../api";
import { useI18n } from "../i18n";
import type { RepeatRepairQualityPage, RepeatRepairQualityRow } from "../types";
import { formatDate, formatNumber, orderCode } from "../utils";

const PAGE_SIZE = 25;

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
        </dl>
      </section>
    </div>
  </li>;
}

export default function QualityPage() {
  const { language, t } = useI18n();
  const [offset, setOffset] = useState(0);
  const [revision, setRevision] = useState(0);
  const [loaded, setLoaded] = useState<{ offset: number; revision: number; result: RepeatRepairQualityPage | null }>();
  const result = loaded?.offset === offset && loaded.revision === revision ? loaded.result : undefined;

  useEffect(() => {
    const controller = new AbortController();
    void api.repeatRepairQuality(offset, PAGE_SIZE, controller.signal)
      .then((result) => { if (!controller.signal.aborted) setLoaded({ offset, revision, result }); })
      .catch(() => { if (!controller.signal.aborted) setLoaded({ offset, revision, result: null }); });
    return () => controller.abort();
  }, [offset, revision]);

  return <div className="page-stack">
    <section className="page-title-row">
      <div><h2>{t("quality.title")}</h2><p>{t("quality.subtitle")}</p></div>
      <button type="button" className="ghost-button" disabled={result === undefined} onClick={() => setRevision((current) => current + 1)}>
        <RefreshCw size={16} aria-hidden="true" /> {t("common.refresh")}
      </button>
    </section>
    {result === undefined ? <p className="loading-card" role="status">{t("common.loading")}</p>
      : result === null ? <p className="inline-warning" role="alert">{t("quality.loadError")}</p>
        : result.rows.length ? <ul className="quality-records">{result.rows.map((row) => <RepairRecord key={row.work_order_id} row={row} />)}</ul>
          : <div className="panel empty-state"><ShieldCheck size={26} aria-hidden="true" /><p>{t("quality.empty")}</p></div>}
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
