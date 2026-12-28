import { Image } from "expo-image";
import { File } from "expo-file-system";
import { ImageManipulator, SaveFormat } from "expo-image-manipulator";
import * as ImagePicker from "expo-image-picker";
import { router, useFocusEffect, useLocalSearchParams } from "expo-router";
import CalendarDays from "lucide-react-native/icons/calendar-days";
import Camera from "lucide-react-native/icons/camera";
import ImagePlus from "lucide-react-native/icons/image-plus";
import ShieldCheck from "lucide-react-native/icons/shield-check";
import { useCallback, useRef, useState } from "react";
import { ActivityIndicator, StyleSheet, Text, View } from "react-native";

import { canOpenPage } from "../../../../frontend/src/access";
import type { PartNotificationStatus } from "../../../../frontend/src/types";
import { formatDate, formatNumber, orderCode } from "../../../../frontend/src/utils";
import { api, errorText, sessionHeaders } from "../../api";
import type { PhotoStage, Vehicle, WorkOrder, WorkOrderPhoto } from "../../api";
import { useAppearance } from "../../appearance";
import { OrderPhotoComparison } from "../../orderPhotoComparison";
import { useSession } from "../../session";
import { WorkOrderCustomerPhoneEditor } from "../../workOrderCustomerPhoneEditor";
import { WorkOrderCustomerNotifications } from "../../workOrderCustomerNotifications";
import { WorkOrderRepairTimer } from "../../workOrderRepairTimer";
import { WorkOrderProfit } from "../../workOrderProfit";
import { Button, Card, Copy, Field, Heading, Kicker, Notice, Screen, StatusBadge, Title } from "../../ui";

const photoLimit = 12;

export default function OrderDetails() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const { account } = useSession();
  const { color, language, t } = useAppearance();
  const [data, setData] = useState<{ order: WorkOrder; photos: WorkOrderPhoto[]; vehicle?: Vehicle }>();
  const [stage, setStage] = useState<PhotoStage>("before");
  const [caption, setCaption] = useState("");
  const [pending, setPending] = useState<ImagePicker.ImagePickerAsset>();
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [partNotifications, setPartNotifications] = useState<PartNotificationStatus[]>([]);
  const [partNotificationsError, setPartNotificationsError] = useState(false);
  const retry = useRef<(() => void) | null>(null);
  const running = useRef(false);
  const session = account?.session;
  const updateTimerStatus = useCallback((status: WorkOrder["status"]) => {
    setData((current) => current && current.order.id === id && current.order.status !== status
      ? { ...current, order: { ...current.order, status } } : current);
  }, [id]);

  useFocusEffect(useCallback(() => {
    if (!id || !session) return;
    let active = true;
    retry.current = () => {
      setLoading(true);
      void api.workOrderPartNotifications(session, id).then((rows) => {
        if (!active) return;
        setPartNotifications(rows);
        setPartNotificationsError(false);
      }).catch(() => {
        if (active) setPartNotificationsError(true);
      });
      Promise.all([api.order(session, id), api.photos(session, id), api.vehicles(session)]).then(([order, photos, vehicles]) => {
        if (active) setData({ order, photos, vehicle: vehicles.find(({ id }) => id === order.vehicle_id) });
      }).catch((requestError) => {
        if (active) setError(errorText(requestError));
      }).finally(() => {
        if (active) setLoading(false);
      });
    };
    retry.current();
    return () => { active = false; retry.current = null; };
  }, [id, session]));

  async function choose(fromCamera: boolean) {
    if (running.current) return;
    running.current = true;
    setBusy(true);
    setError("");
    try {
      if (fromCamera && !(await ImagePicker.requestCameraPermissionsAsync()).granted) {
        setError(language === "tr"
          ? "Fotoğraf çekmek için kamera izni ver veya galeriden bir fotoğraf seç."
          : "Allow camera access to take a photo, or choose a photo from your gallery.");
        return;
      }
      const options: ImagePicker.ImagePickerOptions = { mediaTypes: ["images"], exif: false };
      const selection = fromCamera ? await ImagePicker.launchCameraAsync(options) :
        await ImagePicker.launchImageLibraryAsync(options);
      if (!selection.canceled) setPending(selection.assets[0]);
    } catch {
      setError(fromCamera
        ? (language === "tr" ? "Kamera açılamadı. Galeriden bir fotoğraf seçebilirsin."
          : "Could not open the camera. You can choose a photo from your gallery.")
        : (language === "tr" ? "Galeri açılamadı. Tekrar dene." : "Could not open the gallery. Try again."));
    } finally {
      running.current = false;
      setBusy(false);
    }
  }

  async function upload() {
    if (!id || !session || !pending || running.current) return;
    running.current = true;
    setBusy(true);
    setError("");
    let file: File | undefined;
    try {
      const editor = ImageManipulator.manipulate(pending.uri);
      if (Math.max(pending.width, pending.height) > 1920) {
        editor.resize(pending.width >= pending.height ? { width: 1920 } : { height: 1920 });
      }
      const photo = await editor.renderAsync();
      const result = await photo.saveAsync({ format: SaveFormat.JPEG, compress: 0.82 });
      file = new File(result.uri);
      const uploaded = await api.uploadPhoto(session, id, file.uri, stage, caption.trim());
      setData((current) => current && { ...current, photos: [uploaded, ...current.photos] });
      setPending(undefined);
      setCaption("");
    } catch (requestError) {
      setError(errorText(requestError));
    } finally {
      if (file) {
        try { file.delete(); } catch { /* The operating system can clear the temporary cache. */ }
      }
      running.current = false;
      setBusy(false);
    }
  }

  const canUpload = account?.user.role !== "advisor";
  return (
    <Screen>
      <Heading kicker={t("orders.kicker")} title={t("orders.title")} subtitle={t("orders.subtitle")} />
      {loading && <ActivityIndicator color={color.accent} accessibilityLabel="İş emri yükleniyor" />}
      <Notice message={error} />
      {!data && !loading && error && <Button label="Tekrar dene" secondary onPress={() => {
        setError("");
        retry.current?.();
      }} />}
      {data && <>
        <Card>
          <View style={styles.details}>
            <View style={styles.action}><Kicker>{orderCode(data.order.id)}</Kicker>
              <Title small>{data.vehicle ? `${data.vehicle.brand} ${data.vehicle.model}` : t("orders.vehicleRecord")}</Title></View>
            <StatusBadge status={data.order.status} />
          </View>
          <View style={styles.actions}><CalendarDays size={15} color={color.muted} />
            <Copy small>{formatDate(data.order.created_at, language, "Europe/Istanbul")}</Copy></View>
          <View style={styles.actions}><ShieldCheck size={15} color={color.muted} />
            <Copy small>{t(data.order.approved_by_mechanic ? "orders.mechanicApproved" : "orders.awaitingApproval")}</Copy></View>
          {([
            ["orders.complaint", data.order.customer_complaint],
            ["orders.mileage", data.order.mileage === null ? null : `${formatNumber(data.order.mileage, language)} km`],
            ["orders.symptomsShort", data.order.symptoms], ["orders.diagnosis", data.order.diagnosis],
            ["orders.actions", data.order.actions], ["orders.resultShort", data.order.result],
            ["orders.dtc", data.order.dtc_codes.map(({ code }) => code).join(" · ")],
          ] as const).map(([key, value]) => value && <View key={key} style={[styles.detailsBlock, { borderColor: color.border }]}>
            <Text style={{ color: color.text, fontWeight: "700", fontSize: 13 }}>{t(key)}</Text><Copy small>{value}</Copy>
          </View>)}
          {account && canOpenPage(account.user.role, "/estimates") && <Button
            label={t("estimate.title")} secondary
            onPress={() => router.push({ pathname: "/estimates", params: { workOrder: data.order.id } })} />}
          {account && account.user.role !== "mechanic" && data.order.status === "completed" &&
            <Button label={t("handover.open")} secondary
              onPress={() => router.push({ pathname: "/vehicle-handover", params: { orderId: data.order.id } })} />}
        </Card>
        {session && data.order.id === id && <WorkOrderRepairTimer key={id}
          session={session} orderId={id} canOperate={canUpload} onStatusChange={updateTimerStatus} />}
        {session && data.order.id === id && account.user.role === "owner" && <WorkOrderProfit
          key={`profit:${id}:${data.order.status}`} session={session} orderId={id} />}
        {(partNotifications.length > 0 || partNotificationsError) && <Card>
          <Title small>{t("partsReady.readHistory")}</Title>
          {partNotificationsError && <Notice message={t("partsReady.historyError")} />}
          {partNotifications.map((item) => <View key={item.receipt_id} style={{ gap: 4 }}>
            <Title small>{t(`partsReady.readStatus.${item.state}`)}</Title>
            <Copy small>{t("partsReady.createdAt")} · {formatDate(item.created_at, language, "Europe/Istanbul")}</Copy>
            {item.read_at && <Copy small>{item.read_by_name ?? t("partsReady.unknownReader")} · {t("partsReady.readAt")} ·{" "}
              {formatDate(item.read_at, language, "Europe/Istanbul")}</Copy>}
            {item.reminders?.map((reminder) => <Copy small key={reminder.id}>
              {t("partsReady.reminder")} · {reminder.actor_name ?? t("partsReady.unknownSender")} ·{" "}
              {formatDate(reminder.reminded_at, language, "Europe/Istanbul")}
            </Copy>)}
          </View>)}
        </Card>}
        {session && account?.user.role !== "mechanic" && <WorkOrderCustomerPhoneEditor key={data.order.id} orderId={data.order.id} session={session} />}
        {session && account?.user.role !== "mechanic" && data.order.delivery_delay_reason &&
          <WorkOrderCustomerNotifications key={`notifications:${data.order.id}:${data.order.delivery_plan_revision}`}
            orderId={data.order.id} session={session} planRevision={data.order.delivery_plan_revision} />}
        <Card>
          <Title small>{t("photos.title")}</Title>
          {session && <OrderPhotoComparison orderId={id} photos={data.photos} session={session} />}
        {canUpload && data.photos.length < photoLimit && (
          <View style={{ gap: 12 }}>
            <View style={styles.actions}>
              {(["before", "after"] as const).map((value) => (
                <View key={value} style={styles.action}>
                  <Button label={t(`photos.${value}`)} secondary selected={stage === value}
                    disabled={busy} onPress={() => setStage(value)} />
                </View>
              ))}
            </View>
            <View style={styles.actions}>
              <View style={styles.action}><Button icon={Camera} label={language === "tr" ? "Fotoğraf çek" : "Take photo"} secondary disabled={busy} onPress={() => void choose(true)} /></View>
              <View style={styles.action}><Button icon={ImagePlus} label={language === "tr" ? "Galeriden seç" : "Choose photo"} secondary disabled={busy} onPress={() => void choose(false)} /></View>
            </View>
            {pending && (
              <>
                <Image accessibilityLabel={t("photos.file")} style={[styles.image, { backgroundColor: color.input }]} source={pending.uri} contentFit="contain" cachePolicy="none" />
                <Field label={t("photos.caption")} maxLength={240} value={caption} onChangeText={setCaption} editable={!busy} />
                <Button label={t("photos.upload")} busy={busy} onPress={() => void upload()} />
                <Button label={t("common.cancel")} secondary disabled={busy} onPress={() => setPending(undefined)} />
              </>
            )}
          </View>
        )}
        {canUpload && data.photos.length >= photoLimit && <Copy>Bu iş emri 12 fotoğraf sınırına ulaştı.</Copy>}
        {data.photos.length === 0 && <Copy small>{t("photos.empty")}</Copy>}
        {data.photos.map((photo) => (
          <Card key={photo.id}>
            <View style={styles.actions}><Kicker>{t(`photos.${photo.stage}`)}</Kicker>
              <Copy small>{t(photo.shared_with_customer ? "photos.shared" : "photos.private")}</Copy></View>
            <Image accessibilityLabel={photo.caption || t(`photos.${photo.stage}`)}
              source={{ uri: api.photoUrl(id, photo.id), headers: sessionHeaders(session) }}
              style={[styles.image, { backgroundColor: color.input }]} contentFit="contain" cachePolicy="none" />
            {photo.caption && <Copy>{photo.caption}</Copy>}
          </Card>
        ))}
        </Card>
      </>}
    </Screen>
  );
}

const styles = StyleSheet.create({
  details: { flexDirection: "row", alignItems: "flex-start", gap: 8 },
  detailsBlock: { borderTopWidth: 1, paddingTop: 12, gap: 5 },
  actions: { flexDirection: "row", alignItems: "center", gap: 10 },
  action: { flex: 1 },
  image: { width: "100%", aspectRatio: 4 / 3, borderRadius: 10 },
});
