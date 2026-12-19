import { router, useLocalSearchParams } from "expo-router";
import ReceiptText from "lucide-react-native/icons/receipt-text";
import { useEffect, useRef, useState } from "react";
import { ActivityIndicator, Pressable, StyleSheet, Text, View } from "react-native";

import type { Estimate, ManualDepositMethod } from "../../../frontend/src/types";
import { formatCurrency } from "../../../frontend/src/utils";
import { api, ApiError, errorText } from "../api";
import { useAppearance } from "../appearance";
import { useSession } from "../session";
import { Button, Card, ChoiceField, Copy, Field, Kicker, Notice, Screen, Title } from "../ui";

const depositMethods = ["cash", "bank_transfer", "card_pos"] as const;

function canRecord(estimate: Estimate, action: string | undefined) {
  if (action === "deposit") return estimate.deposit_state === "awaiting_payment";
  return action === "refund" && estimate.can_refund_deposit && Boolean(estimate.deposit_payment && estimate.deposit_payment.method !== "test_card");
}

export default function EstimatePaymentScreen() {
  const { id, action } = useLocalSearchParams<{ id: string; action: string }>();
  const { account, invalidate } = useSession();
  const { language, color, t } = useAppearance();
  const [estimate, setEstimate] = useState<Estimate>();
  const [loadError, setLoadError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const session = account?.user.role === "owner" ? account.session : undefined;
  const title = action === "refund" ? "extra.cancelRefund" : "estimate.recordDeposit";

  useEffect(() => {
    if (!session || !id) return;
    let active = true;
    void api.estimates(session).then((items) => {
      if (!active) return;
      const match = items.find((item) => item.id === id);
      if (match) setEstimate(match);
      else setLoadError(t("estimate.empty"));
    }).catch(async (error: unknown) => {
      if (!active) return;
      if (error instanceof ApiError && error.status === 401) {
        await invalidate().catch(() => { if (active) setLoadError(errorText(error)); });
      } else setLoadError(errorText(error));
    });
    return () => { active = false; };
  }, [session, id, invalidate, attempt, t]);

  if (!session) return <Screen><Notice message={t("team.forbidden")} /></Screen>;
  if (loadError) return <Screen>
    <Notice message={loadError} />
    <Button label={t("common.refresh")} secondary onPress={() => { setLoadError(""); setAttempt((value) => value + 1); }} />
  </Screen>;
  if (!estimate) return <Screen><ActivityIndicator color={color.accent} accessibilityLabel={t("common.loading")} /></Screen>;
  if (!canRecord(estimate, action)) return <Screen>
    <Notice message={language === "tr" ? "Teklifin güncel durumu bu işleme izin vermiyor." : "The current estimate status doesn't allow this action."} />
    <Button label={t("common.cancel")} secondary onPress={() => router.back()} />
  </Screen>;

  return <Screen><Card form>
    <View><Kicker>{estimate.estimate_number}</Kicker><Title small>{t(title)}</Title></View>
    <PaymentForm estimate={estimate} session={session} refund={action === "refund"} invalidate={invalidate} />
  </Card></Screen>;
}

function PaymentForm({ estimate, session, refund, invalidate }: {
  estimate: Estimate; session: string; refund: boolean; invalidate: () => Promise<void>;
}) {
  const { language, t } = useAppearance();
  const [method, setMethod] = useState<ManualDepositMethod>("cash");
  const [reference, setReference] = useState("");
  const [note, setNote] = useState("");
  const [reason, setReason] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const [returnParts, setReturnParts] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [unavailable, setUnavailable] = useState(false);
  const running = useRef(false);
  const money = (value: string) => formatCurrency(value, language, estimate.currency);
  const requiresReference = method === "bank_transfer";
  const validDeposit = note.trim().length >= 3 && (!requiresReference || Boolean(reference.trim()));
  const validRefund = confirmed && reason.trim().length >= 3;

  async function save(operation: () => Promise<Estimate>) {
    if (running.current || unavailable) return;
    running.current = true;
    setBusy(true);
    setError("");
    try {
      await operation();
      router.back();
    } catch (requestError) {
      if (requestError instanceof ApiError && requestError.status === 401) {
        await invalidate().catch(() => setError(errorText(requestError)));
      } else {
        setError(errorText(requestError));
        if (requestError instanceof ApiError && [0, 409].includes(requestError.status)) {
          const current = await api.estimates(session).then((items) => items.find((item) => item.id === estimate.id)).catch(() => null);
          if (current && !canRecord(current, refund ? "refund" : "deposit")) setUnavailable(true);
        }
      }
    } finally {
      running.current = false;
      setBusy(false);
    }
  }

  return <>
    <Notice message={error} />
    {refund ? <View style={styles.controls}>
      <Copy>{t("extra.manualRefundHelp", { amount: money(estimate.deposit_paid) })}</Copy>
      <Field label={t("extra.refundReason")} multiline maxLength={1000} value={reason}
        onChangeText={setReason} editable={!busy} />
      <Confirmation label={t("extra.manualRefundConfirmed")} checked={confirmed}
        disabled={busy} onPress={() => setConfirmed(!confirmed)} />
      {estimate.converted_invoice_id && <Confirmation label={t("extra.returnParts")} checked={returnParts}
        disabled={busy} onPress={() => setReturnParts(!returnParts)} />}
      <Button label={t("extra.confirmRefund")} busy={busy} disabled={unavailable || !validRefund}
        onPress={() => {
          if (validRefund) void save(() => api.refundDeposit(session, estimate.id, reason.trim(), returnParts));
        }} />
      <Button label={t("common.cancel")} secondary disabled={busy} onPress={() => router.back()} />
    </View> : <View style={styles.controls}>
      <Copy>{t("estimate.depositRequired")} · {money(estimate.deposit_required)}</Copy>
      <ChoiceField label={t("finance.method")} value={method} disabled={busy}
        choices={depositMethods.map((value) => ({ value, label: t(`finance.method.${value}`) }))}
        onChange={(value) => setMethod(value as ManualDepositMethod)} />
      <Field label={t(requiresReference ? "estimate.transferReference" : "finance.reference")}
        value={reference} onChangeText={setReference} maxLength={120} editable={!busy} />
      <Field label={t("estimate.depositReceiptNote")} value={note} onChangeText={setNote}
        multiline maxLength={1000} editable={!busy} />
      {requiresReference && <Copy small>{t("estimate.verifyTransfer")}</Copy>}
      <Button icon={ReceiptText} label={t("estimate.recordDeposit")} busy={busy} disabled={unavailable || !validDeposit}
        onPress={() => {
          if (validDeposit) void save(() => api.recordDeposit(session, estimate.id, {
            amount: estimate.deposit_required, method, reference: reference.trim() || null, note: note.trim(),
          }));
        }} />
      <Button label={t("common.cancel")} secondary disabled={busy} onPress={() => router.back()} />
    </View>}
  </>;
}

function Confirmation({ label, checked, disabled, onPress }: {
  label: string; checked: boolean; disabled: boolean; onPress: () => void;
}) {
  const { color } = useAppearance();
  return <Pressable accessibilityRole="checkbox" accessibilityLabel={label} accessibilityState={{ checked, disabled }}
    disabled={disabled} onPress={onPress} style={[styles.confirmation, { backgroundColor: color.input, borderColor: color.border }]}>
    <Text importantForAccessibility="no" style={[styles.box, {
      color: color.accentInk, backgroundColor: checked ? color.accent : color.input, borderColor: checked ? color.accent : color.inputBorder,
    }]}>{checked ? "✓" : ""}</Text>
    <View style={styles.fill}><Copy>{label}</Copy></View>
  </Pressable>;
}

const styles = StyleSheet.create({
  fill: { flex: 1, minWidth: 0, gap: 3 },
  confirmation: { padding: 11, minHeight: 48, borderWidth: 1, borderRadius: 11, flexDirection: "row", gap: 8, alignItems: "center" },
  box: { width: 23, height: 23, borderWidth: 1, borderRadius: 5, textAlign: "center", fontWeight: "900" },
  controls: { gap: 10 },
});
