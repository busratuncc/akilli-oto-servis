import { useFocusEffect } from "expo-router";
import { useCallback, useRef, useState } from "react";
import { Alert, View } from "react-native";

import type { RepairTimer, RepairTimerChange, RepairWaitReason, WorkOrderStatus } from "../../frontend/src/types";
import { formatRepairDuration } from "../../frontend/src/utils";
import { api, errorText } from "./api";
import { useAppearance } from "./appearance";
import { Button, Card, ChoiceField, Copy, Notice, Title } from "./ui";

const waitReasons: RepairWaitReason[] = ["parts", "customer_approval", "other_job", "other"];
type TimerSnapshot = { timer: RepairTimer; receivedAt: number };

export function WorkOrderRepairTimer({ session, orderId, canOperate, onStatusChange }: {
  session: string;
  orderId: string;
  canOperate: boolean;
  onStatusChange: (status: WorkOrderStatus) => void;
}) {
  const { t, language } = useAppearance();
  const [snapshot, setSnapshot] = useState<TimerSnapshot>();
  const [clock, setClock] = useState(0);
  const [choosingReason, setChoosingReason] = useState(false);
  const [reason, setReason] = useState<RepairWaitReason>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [loadError, setLoadError] = useState(false);
  const visible = useRef(false);
  const saving = useRef(false);
  const requestVersion = useRef(0);

  const show = useCallback((timer: RepairTimer) => {
    const receivedAt = performance.now();
    setSnapshot({ timer, receivedAt });
    setClock(receivedAt);
    if (timer.state !== "active") setChoosingReason(false);
    onStatusChange(timer.work_order_status);
  }, [onStatusChange]);

  const load = useCallback(async () => {
    if (saving.current) return;
    const version = ++requestVersion.current;
    try {
      const timer = await api.repairTimer(session, orderId);
      if (visible.current && requestVersion.current === version) {
        show(timer);
        setLoadError(false);
      }
    } catch {
      if (visible.current && requestVersion.current === version) setLoadError(true);
    }
  }, [orderId, session, show]);

  useFocusEffect(useCallback(() => {
    visible.current = true;
    void load();
    const sync = setInterval(() => void load(), 30_000);
    const tick = setInterval(() => setClock(performance.now()), 1_000);
    return () => {
      visible.current = false;
      requestVersion.current += 1;
      clearInterval(sync);
      clearInterval(tick);
    };
  }, [load]));

  async function change(payload: RepairTimerChange) {
    if (saving.current) return;
    saving.current = true;
    requestVersion.current += 1;
    setBusy(true);
    setError("");
    try {
      const timer = await api.changeRepairTimer(session, orderId, payload);
      if (visible.current) {
        show(timer);
        setLoadError(false);
      }
    } catch (requestError) {
      if (visible.current) setError(errorText(requestError));
    } finally {
      saving.current = false;
      setBusy(false);
      if (visible.current) void load();
    }
  }

  if (!snapshot) {
    return loadError && canOperate ? <Card>
      <Notice message={t("repairTimer.loadError")} />
      <Button label={t("repairTimer.retry")} secondary onPress={() => void load()} />
    </Card> : null;
  }
  const { timer, receivedAt } = snapshot;
  const elapsed = Math.max(0, Math.floor((clock - receivedAt) / 1000));
  const repairTime = timer.active_seconds + (timer.state === "active" ? elapsed : 0);
  const waitingTime = timer.waiting_seconds + (timer.state === "waiting" ? elapsed : 0);
  const canChange = canOperate && timer.can_change;
  if (!canChange && timer.revision === 0) return null;

  return <Card>
    <Title small>{t("repairTimer.title")}</Title>
    <Copy small>{t(`repairTimer.state.${timer.state}`)}</Copy>
    <View style={{ flexDirection: "row", gap: 12 }}>
      <View style={{ flex: 1 }}>
        <Copy small>{t("repairTimer.active")}</Copy>
        <Title small>{formatRepairDuration(repairTime, language)}</Title>
      </View>
      <View style={{ flex: 1 }}>
        <Copy small>{t("repairTimer.waiting")}</Copy>
        <Title small>{formatRepairDuration(waitingTime, language)}</Title>
      </View>
    </View>
    {timer.wait_reason && <Copy small>{t("repairTimer.reason")} · {t(`repairTimer.reason.${timer.wait_reason}`)}</Copy>}
    <Notice message={error || (loadError ? t("repairTimer.loadError") : "")} />
    {canChange && <>
      {timer.state === "idle" && <Button label={t("repairTimer.start")} busy={busy}
        onPress={() => void change({ action: "start", revision: timer.revision })} />}
      {timer.state === "active" && (choosingReason ? <>
        <ChoiceField label={t("repairTimer.reason")} disabled={busy} value={reason ?? ""}
          choices={waitReasons.map((value) => ({ value, label: t(`repairTimer.reason.${value}`) }))}
          onChange={(value) => setReason(waitReasons.find((entry) => entry === value))} />
        <Button label={t("repairTimer.pause")} busy={busy} disabled={!reason}
          onPress={() => reason && void change({ action: "pause", revision: timer.revision, reason })} />
        <Button label={t("common.cancel")} secondary disabled={busy} onPress={() => setChoosingReason(false)} />
      </> : <Button label={t("repairTimer.pause")} secondary disabled={busy} onPress={() => {
        setReason(undefined);
        setChoosingReason(true);
      }} />)}
      {timer.state === "waiting" && <Button label={t("repairTimer.resume")} busy={busy}
        onPress={() => void change({ action: "resume", revision: timer.revision })} />}
      {timer.state !== "idle" && !choosingReason && <Button label={t("repairTimer.finish")} secondary disabled={busy}
        onPress={() => Alert.alert(t("repairTimer.finish"), t("repairTimer.finishPrompt"), [
          { text: t("common.cancel"), style: "cancel" },
          { text: t("repairTimer.finish"), onPress: () => void change({ action: "finish", revision: timer.revision }) },
        ])} />}
    </>}
  </Card>;
}
