import { useEffect, useState } from "react";
import { ArrowUpRight } from "lucide-react";
import { Link } from "react-router-dom";

import { api } from "../api";
import { useI18n } from "../i18n";
import type { ReservedWorkOrderPart } from "../types";
import { formatNumber } from "../utils";

export function WorkOrderReservedParts({ orderId, canOpenStock }: { orderId: string; canOpenStock: boolean }) {
  const { language, t } = useI18n();
  const [parts, setParts] = useState<ReservedWorkOrderPart[] | null>();
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let pending: AbortController | undefined;
    function load() {
      pending?.abort();
      const controller = new AbortController();
      pending = controller;
      void api.listWorkOrderReservedParts(orderId, controller.signal)
        .then((items) => { if (!controller.signal.aborted) setParts(items); })
        .catch(() => { if (!controller.signal.aborted) setParts(null); });
    }
    load();
    window.addEventListener("focus", load);
    return () => {
      pending?.abort();
      window.removeEventListener("focus", load);
    };
  }, [orderId, attempt]);

  return <section className="stock-reservations order-reservations" aria-labelledby="order-reserved-parts">
    <h4 id="order-reserved-parts">{t("orders.reservedParts")}</h4>
    {parts === undefined ? <p role="status">{t("common.loading")}</p>
      : parts === null ? <div className="stock-reservations-error" role="alert">
        <p>{t("inventory.reservationsError")}</p>
        <button type="button" className="ghost-button" onClick={() => {
          setParts(undefined);
          setAttempt((value) => value + 1);
        }}>{t("common.refresh")}</button>
      </div>
      : parts.length === 0 ? <p>{t("orders.noReservedParts")}</p>
      : <ul>{parts.map((item) => {
        const content = <>
          <span className="stock-reservation-record"><strong>{item.name}</strong><small>{item.sku}</small></span>
          <span className="stock-reservation-quantity">
            {formatNumber(Number(item.quantity), language)} {t(`inventory.unit.${item.unit}`)}
            {canOpenStock && <ArrowUpRight size={15} aria-hidden="true" />}
          </span>
        </>;
        return <li key={item.part_id}>{canOpenStock ? <Link to={`/inventory?part=${item.part_id}`}>{content}</Link>
          : <div className="stock-reservation-static">{content}</div>}</li>;
      })}</ul>}
  </section>;
}
