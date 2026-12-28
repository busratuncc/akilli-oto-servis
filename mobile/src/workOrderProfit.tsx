import { useFocusEffect } from "expo-router";
import { useCallback, useRef, useState } from "react";
import { View } from "react-native";

import type { WorkOrderProfit as Profit } from "../../frontend/src/types";
import { formatCurrency, formatRepairDuration } from "../../frontend/src/utils";
import { api } from "./api";
import { useAppearance } from "./appearance";
import { Button, Card, Copy, Notice, Title } from "./ui";

export function WorkOrderProfit({ session, orderId }: {
  session: string;
  orderId: string;
}) {
  const { t, language } = useAppearance();
  const [record, setRecord] = useState<Profit>();
  const [failed, setFailed] = useState(false);
  const reload = useRef<(() => void) | null>(null);

  useFocusEffect(useCallback(() => {
    let current = true;
    let revision = 0;
    const load = () => {
      const request = ++revision;
      void api.orderProfit(session, orderId).then((result) => {
        if (current && request === revision) {
          setRecord(result);
          setFailed(false);
        }
      }).catch(() => {
        if (current && request === revision) setFailed(true);
      });
    };
    reload.current = load;
    load();
    return () => { current = false; reload.current = null; };
  }, [session, orderId]));

  const amount = (value: string | null) => value === null ? "—" : formatCurrency(value, language, record?.currency);

  return <Card>
    <Title small>{t("orderProfit.title")}</Title>
    {failed && <Notice message={t("orderProfit.loadFailed")} />}
    {!record && !failed && <Copy small>{t("common.loading")}</Copy>}
    {record && <>
      {([
        ["orderProfit.invoiceNet", record.invoice_net],
        ["orderProfit.parts", record.part_cost],
        ["orderProfit.labor", record.labor_cost],
        ["orderProfit.title", record.gross_profit],
      ] as const).map(([label, value]) => <View key={label} style={{ gap: 3 }}>
        <Copy small>{t(label)}</Copy>
        <Title small>{amount(value)}</Title>
      </View>)}
      {record.active_seconds !== null &&
        <Copy small>{t("repairTimer.active")} · {formatRepairDuration(record.active_seconds, language)}</Copy>}
      {record.invoice_state !== "issued" &&
        <Copy small>{t(record.invoice_state === "missing" ? "orderProfit.noInvoice" : "orderProfit.cancelled")}</Copy>}
      {record.active_seconds === null && <Copy small>{t("orderProfit.noTimer")}</Copy>}
      {record.parts.some(({ unit_cost }) => unit_cost === null) && <Copy small>{t("orderProfit.noPartsCost")}</Copy>}
      {record.hourly_labor_cost === null && <Copy small>{t("orderProfit.mobileRateHelp")}</Copy>}
      {record.provisional && record.gross_profit !== null && <Copy small>{t("orderProfit.provisional")}</Copy>}
    </>}
    <Button label={t("common.refresh")} secondary onPress={() => reload.current?.()} />
  </Card>;
}
