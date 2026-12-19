import { router, useFocusEffect, useLocalSearchParams } from "expo-router";
import ArrowUpRight from "lucide-react-native/icons/arrow-up-right";
import ReceiptText from "lucide-react-native/icons/receipt-text";
import { Fragment, useCallback, useRef, useState } from "react";
import { ActivityIndicator, Pressable, StyleSheet, Text, View } from "react-native";
import type { PropsWithChildren } from "react";

import { canOpenPage } from "../../../frontend/src/access";
import type { Estimate } from "../../../frontend/src/types";
import { formatCurrency, formatDate, orderCode, vehicleSearchKey } from "../../../frontend/src/utils";
import { api, ApiError, errorText } from "../api";
import { useAppearance } from "../appearance";
import { useSession } from "../session";
import { Button, Card, Copy, Field, Heading, Notice, Screen, Title } from "../ui";

const workshopTimeZone = "Europe/Istanbul";

export default function Estimates() {
  const { account, invalidate } = useSession();
  const { color, language, t } = useAppearance();
  const { workOrder } = useLocalSearchParams<{ workOrder?: string }>();
  const session = account?.session;
  const allowed = Boolean(account && canOpenPage(account.user.role, "/estimates"));
  const [records, setRecords] = useState<Estimate[]>();
  const [selectedId, setSelectedId] = useState<string>();
  const [query, setQuery] = useState("");
  const [loadError, setLoadError] = useState("");
  const [loading, setLoading] = useState(true);
  const retry = useRef<(() => void) | null>(null);

  useFocusEffect(useCallback(() => {
    if (!session || !allowed) return;
    let active = true;
    function load(accountSession: string) {
      setLoading(true);
      setLoadError("");
      api.estimates(accountSession).then((estimates) => {
        if (active) setRecords(estimates);
      }).catch(async (error: unknown) => {
        if (!active) return;
        if (error instanceof ApiError && error.status === 401) {
          await invalidate().catch(() => { if (active) setLoadError(errorText(error)); });
        } else {
          setLoadError(errorText(error));
        }
      }).finally(() => { if (active) setLoading(false); });
    }
    retry.current = () => load(session);
    retry.current();
    return () => { active = false; retry.current = null; };
  }, [session, allowed, invalidate]));

  if (!allowed || !session) return <Screen><Notice message={t("team.forbidden")} /></Screen>;

  const estimates = (records ?? []).filter((estimate) => !workOrder || estimate.work_order_id === workOrder);
  const search = vehicleSearchKey(query);
  const visible = estimates.filter((estimate) =>
    vehicleSearchKey(`${estimate.estimate_number} ${orderCode(estimate.work_order_id)}`).includes(search));
  const selected = visible.find((estimate) => estimate.id === selectedId) ?? visible[0];

  return <Screen>
    <Heading kicker={t("estimate.kicker")} title={t("estimate.title")}>
      {workOrder && <Copy>{orderCode(workOrder)}</Copy>}
      <Button icon={ArrowUpRight} label={language === "tr" ? "Teklif panelini aç" : "Open estimate management"}
        secondary onPress={() => router.push({ pathname: "/panel", params: { page: "/estimates" } })} />
    </Heading>
    <Notice message={loadError} />
    {loading && <ActivityIndicator color={color.accent} accessibilityLabel={t("common.loading")} />}
    {loadError && !loading && <Button label={t("common.refresh")} secondary onPress={() => retry.current?.()} />}
    {records && <Card>
      <Title small>{t("estimate.listTitle")}</Title>
      <Field label={language === "tr" ? "Teklif veya iş emri numarası" : "Estimate or work order number"}
        value={query} onChangeText={setQuery} autoCorrect={false} />
      {visible.map((estimate) => <Fragment key={estimate.id}><Pressable accessibilityRole="button"
        accessibilityLabel={estimate.estimate_number} accessibilityState={{ selected: estimate.id === selected?.id }}
        onPress={() => setSelectedId(estimate.id)} style={[styles.listRow, {
          backgroundColor: estimate.id === selected?.id ? color.authIcon : color.input,
          borderColor: estimate.id === selected?.id ? color.accent : color.border,
        }]}>
        <View style={styles.fill}>
          <Text style={[styles.value, { color: color.text }]}>{estimate.estimate_number}</Text>
          <Copy small>{orderCode(estimate.work_order_id)} · {t(`estimate.status.${estimate.status}`)}</Copy>
        </View>
        <Text style={[styles.value, { color: color.text }]}>
          {formatCurrency(estimate.revised_total, language, estimate.currency)}
        </Text>
      </Pressable>
        {selected?.id === estimate.id && <EstimatePayment estimate={estimate}
          canCollect={account?.user.role === "owner"} readOnly={loading || Boolean(loadError)} />}
      </Fragment>)}
      {!visible.length && <Copy>{estimates.length
        ? (language === "tr" ? "Aramana uygun teklif bulunamadı." : "No matching estimates.")
        : t("estimate.empty")}</Copy>}
    </Card>}
  </Screen>;
}

function EstimatePayment({ estimate, canCollect, readOnly }: {
  estimate: Estimate;
  canCollect: boolean;
  readOnly: boolean;
}) {
  const { language, t } = useAppearance();
  const payment = estimate.deposit_payment;
  const refund = estimate.refund;
  const money = (value: string) => formatCurrency(value, language, estimate.currency);
  const date = (value: string) => formatDate(value, language, workshopTimeZone);
  const canRefund = canCollect && estimate.can_refund_deposit && Boolean(payment && payment.method !== "test_card");

  function open(action: "deposit" | "refund") {
    router.push({ pathname: "/estimate-payment", params: { id: estimate.id, action } });
  }

  return <Card form>
    <Title small>{estimate.estimate_number}</Title>
    <Copy>{t(`estimate.status.${estimate.status}`)}</Copy>
    <View style={styles.amounts}>
      <Amount label={t("finance.total")}>{money(estimate.revised_total)}</Amount>
      {Number(estimate.deposit_required) > 0 && <>
        <Amount label={t("estimate.depositRequired")}>{money(estimate.deposit_required)}</Amount>
        <Amount label={t("estimate.depositPaid")}>{money(estimate.deposit_paid)}</Amount>
        <Amount label={t("finance.balance")}>{money(estimate.balance_due)}</Amount>
      </>}
    </View>
    {Number(estimate.deposit_required) > 0 && <Copy>{t(`estimate.depositState.${estimate.deposit_state}`)}</Copy>}
    {estimate.deposit_state === "awaiting_payment" && estimate.deposit_due_at &&
      <Copy small>{t("estimate.depositDeadline", { date: date(estimate.deposit_due_at) })}</Copy>}
    {payment && <Card style={styles.history}>
      <Amount label={t(`finance.method.${payment.method}`)}>{money(payment.amount)}</Amount>
      <Copy small>{[date(payment.received_at), payment.reference].filter(Boolean).join(" · ")}</Copy>
      {payment.notes && <Copy>{payment.notes}</Copy>}
    </Card>}
    {refund && <Card style={styles.history}>
      <Amount label={t("extra.refunded")}>{money(refund.amount)}</Amount>
      <Copy small>{refund.reference} · {date(refund.created_at)}</Copy>
      <Copy>{refund.reason}</Copy>
    </Card>}
    {canCollect && estimate.deposit_state === "awaiting_payment" &&
      <Button icon={ReceiptText} label={t("estimate.recordDeposit")} disabled={readOnly} onPress={() => open("deposit")} />}
    {canRefund && <Button label={t("extra.cancelRefund")} secondary disabled={readOnly} onPress={() => open("refund")} />}
  </Card>;
}

function Amount({ label, children }: PropsWithChildren<{ label: string }>) {
  const { color } = useAppearance();
  return <View style={styles.amount}>
    <View style={styles.fill}><Copy small>{label}</Copy></View>
    <Text style={[styles.value, { color: color.text }]}>{children}</Text>
  </View>;
}

const styles = StyleSheet.create({
  fill: { flex: 1, minWidth: 0, gap: 3 },
  listRow: { padding: 11, minHeight: 48, borderWidth: 1, borderRadius: 11, flexDirection: "row", gap: 8, alignItems: "center" },
  amount: { flexDirection: "row", alignItems: "baseline", gap: 8 },
  amounts: { gap: 7 },
  value: { fontSize: 14, fontWeight: "800" },
  history: { padding: 12 },
});
