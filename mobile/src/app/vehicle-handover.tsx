import { Image } from "expo-image";
import { router, useFocusEffect, useLocalSearchParams } from "expo-router";
import CheckCircle2 from "lucide-react-native/icons/circle-check";
import { useCallback, useRef, useState } from "react";
import { ActivityIndicator, Alert, StyleSheet, View } from "react-native";

import type { WorkOrderHandover } from "../../../frontend/src/types";
import { formatCurrency, formatDate, orderCode } from "../../../frontend/src/utils";
import { api, errorText, sessionHeaders } from "../api";
import { useAppearance } from "../appearance";
import { OrderPhotoComparison } from "../orderPhotoComparison";
import { useSession } from "../session";
import { Button, Card, Copy, Heading, Kicker, Notice, Screen, Title } from "../ui";

export default function VehicleHandover() {
  const { orderId } = useLocalSearchParams<{ orderId: string }>();
  const { account } = useSession();
  const { language, color, t } = useAppearance();
  const [record, setRecord] = useState<WorkOrderHandover>();
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const running = useRef(false);
  const refresh = useRef<(() => void) | null>(null);
  const session = account?.session;
  const allowed = Boolean(session && account?.user.role !== "mechanic" && orderId);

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
    if (!session || running.current || record?.state !== "ready_for_pickup") return;
    running.current = true;
    setBusy(true);
    setError("");
    try {
      const order = await api.deliverOrder(session, orderId);
      setRecord({ ...record, state: "delivered", delivered_at: order.delivered_at, delivered_by_name: order.delivered_by_name });
    } catch (requestError) {
      setError(errorText(requestError));
      refresh.current?.();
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
        {record.state === "ready_for_pickup" &&
          <Button label={t("orders.deliver")} icon={CheckCircle2} busy={busy} disabled={loading || Boolean(error)} onPress={confirm} />}
        {record.actions && <><Kicker>{t("orders.actions")}</Kicker><Copy>{record.actions}</Copy></>}
        <Button label={t("queue.openOrder")} secondary onPress={() => router.navigate({ pathname: "/orders/[id]", params: { id: orderId } })} />
      </Card>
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
        </View>)}
      </Card>
    </>}
  </Screen>;
}

const styles = StyleSheet.create({
  receipt: { gap: 6 },
  photo: { width: "100%", minHeight: 170, borderRadius: 10 },
});
