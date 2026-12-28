import { useEffect, useState } from "react";
import type { FormEvent } from "react";

import { api } from "../api";
import { useI18n } from "../i18n";
import type { WorkOrderCostsUpdate, WorkOrderProfit as Profit } from "../types";
import { formatCurrency, formatNumber, formatRepairDuration } from "../utils";

export function WorkOrderProfit({ orderId, notify }: { orderId: string; notify: (message: string) => void }) {
  const { language, t } = useI18n();
  const [record, setRecord] = useState<Profit>();
  const [rateDraft, setRateDraft] = useState<string>();
  const [partDrafts, setPartDrafts] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [loadError, setLoadError] = useState(false);
  const [saveError, setSaveError] = useState("");
  const [refresh, setRefresh] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    api.getWorkOrderProfit(orderId, controller.signal)
      .then((result) => {
        if (!controller.signal.aborted) {
          setRecord(result);
          setLoadError(false);
        }
      })
      .catch(() => { if (!controller.signal.aborted) setLoadError(true); });
    return () => controller.abort();
  }, [orderId, refresh]);

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!record || busy) return;
    const payload: WorkOrderCostsUpdate = {
      part_costs: record.parts
        .filter(({ line_id }) => Boolean(partDrafts[line_id]))
        .map(({ line_id, unit_cost }) => ({ line_id, unit_cost: partDrafts[line_id], previous_unit_cost: unit_cost })),
    };
    if (rateDraft !== undefined) {
      payload.hourly_labor_cost = rateDraft || null;
      payload.previous_hourly_labor_cost = record.hourly_labor_cost;
    }
    setBusy(true);
    setSaveError("");
    try {
      setRecord(await api.updateWorkOrderCosts(orderId, payload));
      setRateDraft(undefined);
      setPartDrafts({});
      notify(t("orderProfit.saved"));
    } catch (error) {
      setSaveError(error instanceof Error ? error.message : t("orderProfit.saveFailed"));
    } finally {
      setBusy(false);
    }
  }

  const missingParts = record?.parts.filter(({ unit_cost }) => unit_cost === null) ?? [];
  const amount = (value: string | null) => value === null ? "—" : formatCurrency(value, language, record?.currency);

  return <section className="queue-timing order-profit" aria-label={t("orderProfit.title")}>
    <h4>{t("orderProfit.title")}</h4>
    {!record && !loadError && <p role="status">{t("common.loading")}</p>}
    {loadError && <p role="alert">{t("orderProfit.loadFailed")}</p>}
    {record && <>
      <dl className="queue-timing-grid order-profit-grid">
        <div><dt>{t("orderProfit.invoiceNet")}</dt><dd>{amount(record.invoice_net)}</dd></div>
        <div><dt>{t("orderProfit.parts")}</dt><dd>{amount(record.part_cost)}</dd></div>
        <div><dt>{t("orderProfit.labor")}</dt><dd>{amount(record.labor_cost)}
          {record.active_seconds !== null && <small>{t("repairTimer.active")} · {formatRepairDuration(record.active_seconds, language)}</small>}
        </dd></div>
        <div><dt>{t("orderProfit.title")}</dt>
          <dd className={record.gross_profit === null ? undefined : Number(record.gross_profit) < 0 ? "queue-overdue" : "queue-timing-on-time"}>
            {amount(record.gross_profit)}
          </dd>
        </div>
      </dl>
      {record.invoice_state !== "issued" && <small>{t(record.invoice_state === "missing" ? "orderProfit.noInvoice" : "orderProfit.cancelled")}</small>}
      {record.active_seconds === null && <small>{t("orderProfit.noTimer")}</small>}
      {record.hourly_labor_cost === null && <small>{t("orderProfit.noRate")}</small>}
      {missingParts.length > 0 && <small>{t("orderProfit.noPartsCost")}</small>}
      {record.provisional && record.gross_profit !== null && <small>{t("orderProfit.provisional")}</small>}
      <form className="order-profit-form" onSubmit={save}>
        <label>{t("orderProfit.hourlyRate")} ({record.currency})
          <input type="number" min="0" max="100000000" step="0.01" inputMode="decimal" disabled={busy}
            value={rateDraft ?? record.hourly_labor_cost ?? ""} onChange={(event) => setRateDraft(event.target.value)} />
        </label>
        {record.parts.length > 0 && <details open={missingParts.length > 0}>
          <summary>{t("orderProfit.partCosts")}</summary>
          {record.parts.map(({ line_id, description, quantity, unit_cost }) => <label key={line_id}>
            <span>{description} · {formatNumber(Number(quantity), language)}</span>
            <span>{t("orderProfit.unitCost")} ({record.currency})</span>
            <input type="number" min="0" max="100000000" step="0.01" inputMode="decimal" disabled={busy}
              value={partDrafts[line_id] ?? unit_cost ?? ""} onChange={(event) => {
                const value = event.target.value;
                setPartDrafts((current) => ({ ...current, [line_id]: value }));
              }} />
          </label>)}
        </details>}
        <div className="queue-timing-actions">
          <button type="submit" className="secondary-button" disabled={busy || (rateDraft === undefined && !Object.values(partDrafts).some(Boolean))}>
            {t(busy ? "common.saving" : "orderProfit.save")}
          </button>
          <button type="button" className="ghost-button" disabled={busy} onClick={() => {
            setRateDraft(undefined);
            setPartDrafts({});
            setSaveError("");
            setRefresh((value) => value + 1);
          }}>{t("common.refresh")}</button>
        </div>
        {saveError && <p role="alert" className="inline-warning">{saveError}</p>}
      </form>
    </>}
    {!record && loadError && <button type="button" className="ghost-button" onClick={() => setRefresh((value) => value + 1)}>
      {t("common.refresh")}
    </button>}
  </section>;
}
