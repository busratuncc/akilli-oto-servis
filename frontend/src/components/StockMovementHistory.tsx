import { useEffect, useState } from "react";
import { ArrowUpRight } from "lucide-react";
import { Link } from "react-router-dom";

import { api } from "../api";
import { useI18n } from "../i18n";
import type { StockMovement } from "../types";
import { formatDate, formatNumber, orderCode } from "../utils";

const pageSize = 12;

export function StockMovementHistory({ partId, unit, revision }: { partId: string; unit: string; revision: number }) {
  const { language, t } = useI18n();
  const [movements, setMovements] = useState<StockMovement[] | null>();
  const [limit, setLimit] = useState(pageSize);
  const [attempt, setAttempt] = useState(0);
  const unitLabel = t(`inventory.unit.${unit}`);

  useEffect(() => {
    const controller = new AbortController();
    void api.listStockMovements(partId, controller.signal)
      .then((items) => { if (!controller.signal.aborted) setMovements(items); })
      .catch(() => { if (!controller.signal.aborted) setMovements(null); });
    return () => controller.abort();
  }, [partId, revision, attempt]);

  return <section className="stock-history" aria-labelledby="stock-history-heading">
    <h4 id="stock-history-heading">{t("inventory.history")}</h4>
    {movements === undefined ? <p role="status">{t("common.loading")}</p>
      : movements === null ? <div className="stock-reservations-error" role="alert">
        <p>{t("inventory.historyError")}</p>
        <button type="button" className="ghost-button" onClick={() => {
          setMovements(undefined);
          setAttempt((value) => value + 1);
        }}>{t("common.refresh")}</button>
      </div>
      : movements.length === 0 ? <p>{t("inventory.noMovements")}</p>
      : <>
        <ul>
          {movements.slice(0, limit).map((item) => {
            const change = Number(item.quantity_delta);
            const movementType = item.reference_type === "invoice_refund" ? "invoice_refund" : item.movement_type;
            const note = item.notes === item.reference_number ? null : item.notes;
            return <li key={item.id}>
              <div className="stock-history-main">
                <strong>{t(`inventory.movement.${movementType}`)}</strong>
                <time dateTime={item.created_at}>{formatDate(item.created_at, language, "Europe/Istanbul")}</time>
                {item.work_order_id && <Link to={`/work-orders?order=${item.work_order_id}`}>
                  {orderCode(item.work_order_id)} <ArrowUpRight size={13} aria-hidden="true" />
                </Link>}
                {item.reference_number && <small>{item.reference_number}</small>}
                {note && <small>{note}</small>}
              </div>
              <div className="stock-history-amount">
                <strong className={change >= 0 ? "positive" : "negative"}>
                  {change > 0 ? "+" : ""}{formatNumber(change, language)} {unitLabel}
                </strong>
                <small>{t("inventory.historyBalance", { amount: formatNumber(Number(item.balance_after), language), unit: unitLabel })}</small>
              </div>
            </li>;
          })}
        </ul>
        {movements.length > limit && <button type="button" className="ghost-button" onClick={() => setLimit((count) => count + pageSize)}>
          {t("inventory.historyMore")}
        </button>}
      </>}
  </section>;
}
