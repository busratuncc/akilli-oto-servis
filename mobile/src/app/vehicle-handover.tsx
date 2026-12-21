import { Image } from "expo-image";
import { router, useFocusEffect, useLocalSearchParams } from "expo-router";
import CheckCircle2 from "lucide-react-native/icons/circle-check";
import { useCallback, useRef, useState } from "react";
import { ActivityIndicator, Alert, Share, StyleSheet, View } from "react-native";

import { emptyMaintenance, handoverDetails } from "../../../frontend/src/handoverDetails";
import type { WorkOrderHandover } from "../../../frontend/src/types";
import { formatCurrency, formatDate, formatDateOnly, formatNumber, orderCode } from "../../../frontend/src/utils";
import { api, errorText, sessionHeaders, siteUrl } from "../api";
import { useAppearance } from "../appearance";
import { OrderPhotoComparison } from "../orderPhotoComparison";
import { useSession } from "../session";
import { shareReport } from "../shareReport";
import { Button, Card, Copy, Field, Heading, Kicker, Notice, Screen, Title } from "../ui";

export default function VehicleHandover() {
  const { orderId } = useLocalSearchParams<{ orderId: string }>();
  const { account } = useSession();
  const { language, color, t } = useAppearance();
  const [record, setRecord] = useState<WorkOrderHandover>();
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [summary, setSummary] = useState("");
  const [maintenance, setMaintenance] = useState(emptyMaintenance);
  const [showChecks, setShowChecks] = useState(false);
  const running = useRef(false);
  const refresh = useRef<(() => void) | null>(null);
  const session = account?.session;
  const allowed = Boolean(session && account?.user.role !== "mechanic" && orderId);
  const details = handoverDetails(summary, maintenance);

  useFocusEffect(useCallback(() => {
    if (!allowed || !session) return;
    let active = true;
    refresh.current = () => {
      setLoading(true);
      void api.handover(session, orderId).then((next) => {
        if (active) {
          setRecord(next);
          setError("");
        }
      }).catch((requestError) => {
        if (active) setError(errorText(requestError));
      }).finally(() => {
        if (active) setLoading(false);
      });
    };
    refresh.current();
    return () => { active = false; refresh.current = null; };
  }, [allowed, session, orderId]));

  async function deliver() {
    if (!session || running.current || !details || record?.state !== "ready_for_pickup") return;
    running.current = true;
    setBusy(true);
    setError("");
    try {
      await api.deliverOrder(session, orderId, details);
      setRecord(await api.handover(session, orderId));
    } catch (requestError) {
      refresh.current?.();
      Alert.alert(t("handover.title"), errorText(requestError));
    } finally {
      running.current = false;
      setBusy(false);
    }
  }

  async function runAction(action: () => Promise<void>, fallback: string) {
    if (running.current) return;
    running.current = true;
    setBusy(true);
    try {
      await action();
    } catch {
      Alert.alert(t("handover.title"), t(fallback));
    } finally {
      running.current = false;
      setBusy(false);
    }
  }

  function confirm() {
    Alert.alert(t("handover.title"), t("handover.confirm"), [
      { text: t("common.cancel"), style: "cancel" },
      { text: t("orders.deliver"), onPress: () => void deliver() },
    ]);
  }

  if (!allowed || !session) return <Screen><Notice message={t("team.forbidden")} /></Screen>;
  return <Screen>
    <Heading kicker={record ? orderCode(orderId) : t("orders.title")} title={t("handover.title")}
      subtitle={record ? `${record.vehicle_description} · ${record.vehicle_code}` : undefined} />
    {loading && <ActivityIndicator color={color.accent} accessibilityLabel={t("common.loading")} />}
    <Notice message={error} />
    {error && <Button label={t("common.refresh")} secondary disabled={loading || busy} onPress={() => {
      setError("");
      refresh.current?.();
    }} />}
    {record && <>
      <Card>
        <Title small>{t(`handover.state.${record.state}`)}</Title>
        <Kicker>{t("finance.balance")}</Kicker>
        <Title small>{record.balance_due === null ? t("handover.noInvoice")
          : formatCurrency(record.balance_due, language, record.currency ?? "TRY")}</Title>
        {record.delivered_at && <View style={styles.receipt}>
          <Kicker>{t("handover.timestamp")}</Kicker>
          <Copy>{formatDate(record.delivered_at, language, "Europe/Istanbul")}</Copy>
          <Kicker>{t("handover.actor")}</Kicker>
          <Copy>{record.delivered_by_name ?? t("handover.unknownActor")}</Copy>
        </View>}
        {record.actions && <><Kicker>{t("orders.actions")}</Kicker><Copy>{record.actions}</Copy></>}
        {record.state === "delivered" && <>
          {record.customer_handover?.service_summary && <>
            <Kicker>{t("handover.customerSummary")}</Kicker><Copy>{record.customer_handover.service_summary}</Copy>
          </>}
          {record.customer_handover?.maintenance && <>
            <Kicker>{t("handover.maintenance")}</Kicker><Copy>{record.customer_handover.maintenance.title}</Copy>
            {record.customer_handover.maintenance.due_date &&
              <Copy>{formatDateOnly(record.customer_handover.maintenance.due_date, language)}</Copy>}
            {record.customer_handover.maintenance.due_mileage !== null &&
              <Copy>{formatNumber(record.customer_handover.maintenance.due_mileage, language)} km</Copy>}
          </>}
          <Button label={t("handover.receiptDownload")} secondary disabled={busy} onPress={() => void runAction(
            () => shareReport(new URL(`/api/work-orders/${orderId}/handover/pdf?language=${language}`, siteUrl), session), "pdf.error",
          )} />
          <Button label={t("handover.shareLink")} secondary disabled={busy} onPress={() => void runAction(async () => {
            const link = await api.handoverTrackingLink(session, orderId);
            await Share.share({ message: link.tracking_url });
          }, "handover.linkError")} />
        </>}
        <Button label={t("queue.openOrder")} secondary onPress={() => router.navigate({ pathname: "/orders/[id]", params: { id: orderId } })} />
      </Card>
      <Card>
        <Title small>{t("nav.inspections")}</Title>
        {record.inspection ? <>
          <Copy>{t(`inspection.status.${record.inspection.status}`)} · {record.inspection.checked_count}/{record.inspection.total_count}</Copy>
          {record.inspection.unresolved_critical_count > 0 &&
            <Notice message={t("handover.openCritical", { count: record.inspection.unresolved_critical_count })} />}
          <Button label={t("handover.checkItems")} secondary selected={showChecks} onPress={() => setShowChecks(!showChecks)} />
          {showChecks && record.inspection.items.map((item) => <View key={item.id} style={styles.receipt}>
            <Kicker>{item.label}</Kicker>
            <Copy small>{t(`inspection.condition.${item.condition}`)}{item.resolved ? ` · ${t("inspection.criticalResolved")}` : ""}</Copy>
            {item.measurement && <Copy small>{item.measurement}</Copy>}
          </View>)}
        </> : <Copy small>{t("handover.noInspection")}</Copy>}
      </Card>
      {record.state === "ready_for_pickup" && <Card>
        <Title small>{t("handover.customerDetails")}</Title>
        <Field label={t("handover.customerSummary")} value={summary} onChangeText={setSummary}
          maxLength={2000} multiline editable={!busy} />
        {record.actions && <Button label={t("handover.useActions")} secondary disabled={busy}
          onPress={() => setSummary(record.actions?.slice(0, 2000) ?? "")} />}
        <Field label={t("handover.maintenance")} value={maintenance.title} maxLength={160} editable={!busy}
          onChangeText={(title) => setMaintenance({ ...maintenance, title })} />
        <Field label={t("handover.maintenanceDate")} value={maintenance.date} placeholder={t("handover.maintenanceDateHint")}
          maxLength={10} editable={!busy} onChangeText={(date) => setMaintenance({ ...maintenance, date })} />
        <Field label={t("handover.maintenanceMileage")} value={maintenance.mileage} keyboardType="number-pad"
          maxLength={7} editable={!busy} onChangeText={(mileage) => setMaintenance({ ...maintenance, mileage })} />
        {!details && <Notice message={t("handover.invalidMaintenance")} />}
        <Button label={t("orders.deliver")} icon={CheckCircle2} busy={busy} disabled={loading || Boolean(error) || !details} onPress={confirm} />
      </Card>}
      <Card>
        <Title small>{t("photos.title")}</Title>
        <OrderPhotoComparison orderId={orderId} photos={record.photos} session={session} />
        {record.photos.length === 0 && <Copy small>{t("photos.empty")}</Copy>}
        {record.photos.map((photo) => <View key={photo.id} style={styles.receipt}>
          <Kicker>{t(`photos.${photo.stage}`)}</Kicker>
          <Image accessibilityLabel={photo.caption || t(`photos.${photo.stage}`)} cachePolicy="none"
            source={{ uri: api.photoUrl(orderId, photo.id), headers: sessionHeaders(session) }}
            style={[styles.photo, { backgroundColor: color.input }]} contentFit="contain" />
          {photo.caption && <Copy small>{photo.caption}</Copy>}
          <Copy small>{t(photo.shared_with_customer ? "photos.shared" : "photos.private")}</Copy>
          <Button label={t(photo.shared_with_customer ? "photos.unshare" : "photos.share")} secondary disabled={busy}
            onPress={() => void runAction(async () => {
              await api.setHandoverPhotoVisibility(session, orderId, photo.id, !photo.shared_with_customer);
              const photos = await api.photos(session, orderId);
              setRecord((current) => current && ({ ...current, photos }));
            }, "photos.error")} />
        </View>)}
      </Card>
    </>}
  </Screen>;
}

const styles = StyleSheet.create({
  receipt: { gap: 6 },
  photo: { width: "100%", minHeight: 170, borderRadius: 10 },
});
