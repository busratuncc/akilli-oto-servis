import { useEffect, useState, type FormEvent } from "react";
import { ArrowLeft, Banknote, CreditCard, Landmark, RefreshCw, Wallet } from "lucide-react";
import { Link } from "react-router-dom";

import { api, ApiError } from "../api";
import { useI18n } from "../i18n";
import type { DailyCollections, DailyCollectionTotals } from "../types";
import { formatCurrency, formatDate, formatDateOnly, orderCode } from "../utils";

const methods = [
  { id: "cash", icon: Banknote },
  { id: "bank_transfer", icon: Landmark },
  { id: "card_pos", icon: CreditCard },
  { id: "other", icon: Wallet },
] as const;
const workshopTimeZone = "Europe/Istanbul";

function Totals({ amounts }: { amounts: DailyCollectionTotals }) {
  const { language, t } = useI18n();
  return <dl className="daily-totals">
    <div><dt>{t("collections.collected")}</dt><dd>{formatCurrency(amounts.collected, language)}</dd></div>
    <div><dt>{t("collections.refunded")}</dt><dd>{formatCurrency(amounts.refunded, language)}</dd></div>
    <div><dt>{t("collections.net")}</dt><dd>{formatCurrency(amounts.net, language)}</dd></div>
  </dl>;
}

function CashCount({ report, canSave }: { report: DailyCollections; canSave: boolean }) {
  const { language, t } = useI18n();
  const [record, setRecord] = useState(report.cash_count);
  const [opening, setOpening] = useState(report.cash_count?.opening_cash ?? "0.00");
  const [counted, setCounted] = useState(report.cash_count?.counted_cash ?? "");
  const [note, setNote] = useState(report.cash_count?.note ?? "");
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState<{ text: string; error: boolean }>();
  const net = report.by_method.cash.net;
  const money = (value: string | number) => formatCurrency(value, language);
  const expected = (Math.round(Number(opening) * 100) + Math.round(Number(net) * 100)) / 100;
  const difference = counted === "" ? null : (Math.round(Number(counted) * 100) - Math.round(expected * 100)) / 100;
  const needsRecount = record && Number(record.net_cash) !== Number(net);

  async function save(event: FormEvent) {
    event.preventDefault();
    setSaving(true);
    setMessage(undefined);
    try {
      const saved = await api.saveDailyCashCount(report.day, {
        opening_cash: opening, counted_cash: counted, note: note.trim() || null,
        observed_net_cash: net, version: record?.updated_at ?? null,
      });
      setRecord(saved);
      setOpening(saved.opening_cash);
      setCounted(saved.counted_cash);
      setNote(saved.note ?? "");
      setMessage({ text: t("collections.saved"), error: false });
    } catch (error) {
      setMessage({
        text: t(error instanceof ApiError && error.status === 409 ? "collections.conflict" : "collections.saveError"),
        error: true,
      });
    } finally {
      setSaving(false);
    }
  }

  return <section className="panel daily-panel">
    <div className="daily-heading"><Banknote size={21} aria-hidden="true" /><h3>{t("collections.cashCount")}</h3></div>
    {record && <div className="daily-saved">
      <strong>{t("collections.savedDifference")} {money(record.difference)}</strong>
      <small>{formatDate(record.updated_at, language, workshopTimeZone)}</small>
      {record.note && <p>{record.note}</p>}
    </div>}
    {needsRecount && <p className="inline-warning">{t("collections.recount")}</p>}
    {canSave ? <form className="daily-cash-form" onSubmit={save}>
      <p className="daily-help">{t("collections.cashHelp")}</p>
      <div className="daily-cash-inputs">
        <label>{t("collections.openingCash")}<input type="number" inputMode="decimal" min="0" max="9999999999.99" step="0.01"
          required value={opening} onChange={(event) => setOpening(event.target.value)} disabled={saving} /></label>
        <label>{t("collections.countedCash")}<input type="number" inputMode="decimal" min="0" max="9999999999.99" step="0.01"
          required value={counted} onChange={(event) => setCounted(event.target.value)} disabled={saving} /></label>
      </div>
      <dl className="daily-totals">
        <div><dt>{t("collections.netCash")}</dt><dd>{money(net)}</dd></div>
        <div><dt>{t("collections.expectedCash")}</dt><dd>{money(expected)}</dd></div>
        <div><dt>{t("collections.difference")}</dt><dd>{difference === null ? "—" : money(difference)}</dd></div>
      </dl>
      <label>{t("collections.note")}<textarea rows={2} maxLength={1000} value={note}
        onChange={(event) => setNote(event.target.value)} disabled={saving} /></label>
      <button className="primary-button" disabled={saving}>{t(saving ? "common.saving" : "collections.save")}</button>
      {message && <p className={message.error ? "inline-warning" : "daily-help"} role={message.error ? "alert" : "status"}>{message.text}</p>}
    </form> : record ? <dl className="daily-totals">
      <div><dt>{t("collections.openingCash")}</dt><dd>{money(record.opening_cash)}</dd></div>
      <div><dt>{t("collections.expectedCash")}</dt><dd>{money(record.expected_cash)}</dd></div>
      <div><dt>{t("collections.countedCash")}</dt><dd>{money(record.counted_cash)}</dd></div>
    </dl> : <p className="daily-help">{t("collections.noCount")}</p>}
  </section>;
}

export default function DailyCollectionsPage({ canSave }: { canSave: boolean }) {
  const { language, t } = useI18n();
  const [day, setDay] = useState("");
  const [revision, setRevision] = useState(0);
  const [report, setReport] = useState<DailyCollections | null>(null);
  const [failed, setFailed] = useState(false);
  const money = (value: string) => formatCurrency(value, language);
  const today = new Intl.DateTimeFormat("sv-SE", { timeZone: workshopTimeZone }).format(new Date());

  useEffect(() => {
    const controller = new AbortController();
    void api.dailyCollections(day, controller.signal)
      .then((data) => { if (!controller.signal.aborted) setReport(data); })
      .catch(() => { if (!controller.signal.aborted) setFailed(true); });
    return () => controller.abort();
  }, [day, revision]);

  function reload(nextDay: string) {
    setFailed(false);
    setReport(null);
    setDay(nextDay);
    setRevision((value) => value + 1);
  }

  return <div className="page-stack">
    <section className="page-title-row">
      <div>
        <Link to="/finance" className="text-button daily-back"><ArrowLeft size={16} aria-hidden="true" />{t("nav.finance")}</Link>
        <h2>{t("collections.title")}</h2>
      </div>
      <div className="daily-collections-actions">
        <label>{t("collections.day")}<input type="date" min="1900-01-01" max={today} value={day || today}
          onChange={(event) => { if (event.target.value) reload(event.target.value); }} /></label>
        <button type="button" className="ghost-button" onClick={() => reload(day)}>
          <RefreshCw size={16} aria-hidden="true" />{t("common.refresh")}
        </button>
      </div>
    </section>
    {failed ? <p className="inline-warning" role="alert">{t("collections.loadError")}</p> : !report ? (
      <p className="loading-card" role="status">{t("common.loading")}</p>
    ) : <>
      <section className="daily-overview" aria-label={t("collections.overview")}>
        <div className="panel daily-panel daily-overview-total">
          <h3>{t("collections.overview")}</h3><Totals amounts={report.totals} />
        </div>
        {methods.filter(({ id }) => id !== "other" ||
          Number(report.by_method.other.collected) !== 0 || Number(report.by_method.other.refunded) !== 0
        ).map(({ id, icon: Icon }) => <div className="panel daily-panel" key={id}>
          <div className="daily-heading"><Icon size={20} aria-hidden="true" /><h3>{t(`finance.method.${id}`)}</h3></div>
          <Totals amounts={report.by_method[id]} />
        </div>)}
      </section>
      <CashCount key={report.day} report={report} canSave={canSave} />
      <section className="panel daily-panel">
        <div className="daily-section-title">
          <h3>{t("collections.openBalances")}</h3><strong>{money(report.outstanding_total)}</strong>
        </div>
        <p className="daily-help">{t("collections.balanceHelp")}</p>
        {report.open_balances.length ? <ul className="daily-rows">
          {report.open_balances.map((item) => <li key={item.invoice_id ?? item.work_order_id}>
            <div className="daily-row-main">
              <Link to={item.invoice_id ? `/finance?invoice=${item.invoice_id}` : `/estimates?workOrder=${item.work_order_id}`}>{item.document_number}</Link>
              <div className="daily-row-links">
                <Link to={`/vehicles/${item.vehicle_id}`}>{item.vehicle_code}</Link>
                <Link to={`/work-orders?order=${item.work_order_id}`}>{orderCode(item.work_order_id)}</Link>
              </div>
            </div>
            <div className="daily-row-amount"><strong>{money(item.amount)}</strong>
              {item.due_date && <small>{t("finance.dueDate")} · {formatDateOnly(item.due_date, language)}</small>}
            </div>
          </li>)}
        </ul> : <p className="daily-help">{t("collections.noBalances")}</p>}
      </section>
      <section className="panel daily-panel">
        <h3>{t("collections.movements")}</h3>
        {report.movements.length ? <ul className="daily-rows">
          {report.movements.map((item) => <li key={item.id}>
            <div className="daily-row-main">
              <strong>{t(`collections.kind.${item.kind}`)} · {t(`finance.method.${item.method}`)}</strong>
              <div className="daily-row-links">
                <Link to={`/vehicles/${item.vehicle_id}`}>{item.vehicle_code}</Link>
                <Link to={`/work-orders?order=${item.work_order_id}`}>{orderCode(item.work_order_id)}</Link>
                {item.invoice_id ? <Link to={`/finance?invoice=${item.invoice_id}`}>{item.invoice_number}</Link> : item.estimate_number}
              </div>
              {item.reference && <small>{item.reference}</small>}
            </div>
            <div className="daily-row-amount">
              <strong>{item.kind === "refund" ? "−" : ""}{money(item.amount)}</strong>
              <small>{formatDate(item.occurred_at, language, workshopTimeZone)}</small>
            </div>
          </li>)}
        </ul> : <p className="daily-help">{t("collections.noMovements")}</p>}
      </section>
    </>}
  </div>;
}
