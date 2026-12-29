import { randomUUID } from "expo-crypto";
import { File } from "expo-file-system";
import { Image } from "expo-image";
import { ImageManipulator, SaveFormat } from "expo-image-manipulator";
import * as ImagePicker from "expo-image-picker";
import { router, useLocalSearchParams } from "expo-router";
import { usePreventRemove } from "expo-router/react-navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Pressable, Text, View } from "react-native";

import { normalizeCustomerPhone } from "../../../frontend/src/customerPhone";
import { parseDeliveryMinutes, useDeliverySuggestion } from "../../../frontend/src/deliverySuggestion";
import type { DeliverySuggestionInput } from "../../../frontend/src/types";
import { formatDate, formatNumber, WORK_ORDER_STATUSES } from "../../../frontend/src/utils";
import { api, ApiError, errorText } from "../api";
import type { WorkOrderDraft } from "../api";
import { useAppearance } from "../appearance";
import { appointmentIntakeMessages, intakeDraftMessages } from "../intakeDraftMessages";
import { IntakeHistoryCard } from "../intakeHistory";
import { emptyIntake, emptyIntakeFields, intakeStore } from "../offlineIntake";
import type { IntakeDraft, IntakeVehicle } from "../offlineIntake";
import { useSession } from "../session";
import { Button, Card, ChoiceField, Copy, Field, Heading, Kicker, Notice, Screen, Title } from "../ui";

const intakeCopy = {
  tr: {
    saved: "Taslak ve eklediğin fotoğraflar bu cihazda saklanır. İnternet geldiğinde gönder.",
    pending: "Gönderim tamamlanmadı. Bağlanınca kaldığı yerden yeniden dene.",
    offline: "Bağlantı yok. Daha önce yüklenen araçları kullanabilirsin.",
    loadVehicles: "Bağlantı geldiğinde araç listesini yenile.",
    storage: "Cihazdaki taslak kaydedilemedi veya okunamadı. Tekrar dene.",
    send: "İş emrini gönder",
    retry: "Gönderimi yeniden dene",
    sending: "İş emri ve fotoğraflar gönderiliyor…",
    sent: "İş emri gönderildi",
    openOrder: "İş emrini aç",
    photos: "Araç kabul fotoğrafları",
    photo: "Fotoğraf",
    gallery: "Galeriden seç",
    camera: "Fotoğraf çek",
    remove: "Kaldır",
    cameraPermission: "Fotoğraf çekmek için kamera izni ver veya galeriden seç.",
    photoError: "Fotoğraf eklenemedi. Tekrar dene.",
    missingPhoto: "Yerel fotoğraf açılamadı.",
    missingDraft: "Taslak bu cihazda bulunamadı.",
    permission: "Bu hesabın iş emrine fotoğraf ekleme yetkisi yok.",
  },
  en: {
    saved: "Your draft and photos are saved on this device. Send them when you reconnect.",
    pending: "Sending is incomplete. Retry after reconnecting to resume.",
    offline: "You're offline. You can use previously loaded vehicles.",
    loadVehicles: "Refresh the vehicle list when you reconnect.",
    storage: "Couldn't read or save the draft on this device. Try again.",
    send: "Send work order",
    retry: "Retry sending",
    sending: "Sending the work order and photos…",
    sent: "Work order sent",
    openOrder: "Open work order",
    photos: "Vehicle intake photos",
    photo: "Photo",
    gallery: "Choose from gallery",
    camera: "Take photo",
    remove: "Remove",
    cameraPermission: "Allow camera access or choose a photo from your gallery.",
    photoError: "Couldn't attach the photo. Try again.",
    missingPhoto: "Couldn't open the local photo.",
    missingDraft: "This draft could not be found on this device.",
    permission: "This account does not have permission to add work order photos.",
  },
};

export default function NewOrder() {
  const { account, invalidate } = useSession();
  const { color, language, t } = useAppearance();
  const copy = intakeCopy[language];
  const draftCopy = intakeDraftMessages[language];
  const appointmentCopy = appointmentIntakeMessages[language];
  const { vehicleId, draftId } = useLocalSearchParams<{ vehicleId?: string; draftId?: string }>();
  const localId = useMemo(() => draftId ?? randomUUID(), [draftId]);
  const [vehicles, setVehicles] = useState<IntakeVehicle[]>([]);
  const [draft, setDraft] = useState<IntakeDraft>();
  const [busy, setBusy] = useState(false);
  const [offline, setOffline] = useState(false);
  const [error, setError] = useState("");
  const [reload, setReload] = useState(0);
  const [completedId, setCompletedId] = useState<string>();
  const running = useRef(false);
  const session = account?.session;
  const userId = account?.user.id;
  const workshopId = account?.user.workshop_id ?? null;
  const advisor = account?.user.role === "advisor";
  const canPlanDelivery = Boolean(account && account.user.role !== "mechanic" && draft?.status !== "completed" && draft?.status !== "cancelled");
  const getSuggestion = useCallback((input: DeliverySuggestionInput) => session
    ? api.deliverySuggestion(session, input) : Promise.reject(new Error()), [session]);
  const suggestion = useDeliverySuggestion(
    getSuggestion, Boolean(session && canPlanDelivery && !offline && !draft?.pending && !draft?.existingOrderId && !completedId),
    draft?.vehicle?.id ?? "", draft?.values.complaint ?? "", draft?.values.symptoms ?? "", draft?.values.obd ?? "",
  );
  const suggestedMinutes = suggestion?.median_minutes;
  const store = useMemo(() => userId ? intakeStore({ id: userId, workshop_id: workshopId }) : null, [userId, workshopId]);

  usePreventRemove(busy, () => {});

  useEffect(() => {
    if (!store || !session) return;
    let active = true;
    let saved: IntakeDraft | null | undefined;
    let cached: IntakeVehicle[] = [];
    try {
      saved = store.drafts.get(localId);
      cached = store.vehicles.read() ?? [];
    } catch {
      setError(copy.storage);
      return;
    }
    if (draftId && !saved) {
      setDraft(undefined);
      setError(copy.missingDraft);
      return;
    }
    const preferred = cached.find((row) => row.id === vehicleId);
    setVehicles(cached);
    setDraft(saved ?? emptyIntake(preferred));
    if (saved?.appointment) return;
    void api.vehicles(session, 5_000).then((rows) => {
      if (!active) return;
      const available = store.cacheVehicles(rows);
      setVehicles(available);
      setOffline(false);
      if (!saved && !preferred && vehicleId) {
        const selected = available.find((row) => row.id === vehicleId);
        if (selected) {
          const latest = store.drafts.get(localId);
          setDraft((current) => current && !current.vehicle && !latest ? emptyIntake(selected) : current);
        }
      }
    }).catch((failure) => {
      if (!active) return;
      if (failure instanceof ApiError && failure.status === 401) {
        void invalidate().catch(() => setError(errorText(failure)));
      } else if (failure instanceof ApiError && failure.status === 0) {
        setOffline(true);
      } else {
        setError(failure instanceof ApiError ? errorText(failure) : copy.storage);
      }
    });
    return () => { active = false; };
  }, [session, store, vehicleId, draftId, localId, reload, invalidate, copy.storage, copy.missingDraft]);

  if (completedId) return <Screen>
    <Heading kicker={t("orders.intake")} title={copy.sent} />
    <Button label={copy.openOrder}
      onPress={() => router.push({ pathname: "/orders/[id]", params: { id: completedId } })} />
    <Button label={draftCopy.title} secondary onPress={() => router.navigate("/intake-drafts")} />
  </Screen>;

  if (!store || !session || !draft) return <Screen>
    <Notice message={error} />
    {error && <Button label={t("common.refresh")} secondary onPress={() => { setError(""); setReload((value) => value + 1); }} />}
  </Screen>;

  const { vehicle, values, status, approved, photos, pending, appointment, existingOrderId } = draft;
  const canRecordCustomerPhone = account?.user.role !== "mechanic";
  const customerPhone = canRecordCustomerPhone ? normalizeCustomerPhone(values.customerPhone) : null;
  const invalidCustomerPhone = canRecordCustomerPhone && Boolean(values.customerPhone.trim()) && customerPhone === null;
  const customerEmail = canRecordCustomerPhone ? values.customerEmail.trim() : "";
  const invalidCustomerEmail = Boolean(customerEmail && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(customerEmail));
  const plannedMinutes = canPlanDelivery ? parseDeliveryMinutes(values.plannedDeliveryMinutes) : null;
  const invalidPlannedMinutes = canPlanDelivery && Boolean(values.plannedDeliveryMinutes) && plannedMinutes === null;
  const attached = photos.filter(Boolean).length;
  const uploaded = photos.filter((photo) => photo?.uploaded).length;
  const locked = busy || Boolean(pending || existingOrderId);
  const choices = vehicle && !vehicles.some(({ id }) => id === vehicle.id) ? [...vehicles, vehicle] : vehicles;

  function persist(next: IntakeDraft) {
    try {
      store!.drafts.save(localId, next);
    } catch {
      throw new Error(copy.storage);
    }
    setDraft(next);
    return next;
  }

  function change(next: IntakeDraft) {
    try {
      persist(next);
      setError("");
    } catch {
      setError(copy.storage);
    }
  }

  function removePhoto(index: number) {
    if (running.current || locked) return;
    const revised: IntakeDraft["photos"] = [...photos];
    revised[index] = null;
    const next = { ...draft!, photos: revised };
    change(next);
    try { store!.clearOrphanPhotos(); } catch { /* The draft remains intact. */ }
  }

  async function choosePhoto(index: number, camera: boolean) {
    if (running.current || locked) return;
    running.current = true;
    setBusy(true);
    setError("");
    let temporary: File | undefined;
    try {
      if (camera && !(await ImagePicker.requestCameraPermissionsAsync()).granted) {
        setError(copy.cameraPermission);
        return;
      }
      const options: ImagePicker.ImagePickerOptions = { mediaTypes: ["images"], exif: false };
      const selection = camera ? await ImagePicker.launchCameraAsync(options) : await ImagePicker.launchImageLibraryAsync(options);
      if (selection.canceled) return;
      const asset = selection.assets[0];
      const editor = ImageManipulator.manipulate(asset.uri);
      if (Math.max(asset.width, asset.height) > 1920) {
        editor.resize(asset.width >= asset.height ? { width: 1920 } : { height: 1920 });
      }
      const image = await editor.renderAsync();
      const result = await image.saveAsync({ format: SaveFormat.JPEG, compress: 0.82 });
      temporary = new File(result.uri);
      const id = randomUUID();
      const photoFile = store!.photo(id);
      photoFile.parentDirectory.create({ intermediates: true, idempotent: true });
      temporary.copySync(photoFile);
      const revised: IntakeDraft["photos"] = [...photos];
      revised[index] = { id };
      persist({ ...draft!, photos: revised });
    } catch {
      setError(copy.photoError);
    } finally {
      try {
        if (temporary?.exists) temporary.delete();
        store!.clearOrphanPhotos();
      } catch { /* Keep the committed draft if removing a temporary file fails. */ }
      running.current = false;
      setBusy(false);
    }
  }

  async function send() {
    if (!vehicle || existingOrderId || running.current) return;
    if (!pending && (invalidCustomerPhone || invalidCustomerEmail || invalidPlannedMinutes)) return;
    const complaint = values.complaint.trim();
    const mileage = values.mileage ? Number(values.mileage) : null;
    const codes = [...new Set(values.obd.toUpperCase().split(/[\s,;]+/).filter(Boolean))];
    if (!pending && (complaint.length < 3 || (mileage !== null && (!/^\d+$/.test(values.mileage) || mileage > 5_000_000))
      || codes.some((code) => !/^[PCBU][0-3][A-F0-9]{3}$/.test(code)))) {
      setError(t("orders.createError"));
      return;
    }

    running.current = true;
    setBusy(true);
    setError("");
    let current = draft!;
    let creating = false;
    try {
      const { user } = await api.me(session!, 5_000);
      if ((user.workshop_id ?? user.id) !== (workshopId ?? userId) || user.id !== userId) {
        await invalidate();
        return;
      }
      if (appointment && user.role === "mechanic") {
        setError(t("team.forbidden"));
        return;
      }
      if (user.role === "advisor" && photos.some((photo) => photo && !photo.uploaded)) {
        setError(copy.permission);
        return;
      }
      setOffline(false);
      let submission = current.pending;
      if (!submission) {
        const payload = {
          client_request_id: randomUUID(), vehicle_id: vehicle.id, customer_complaint: complaint, mileage,
          ...(customerPhone && { customer_phone: customerPhone }),
          ...(customerEmail && { customer_email: customerEmail }),
          ...(plannedMinutes !== null && { planned_delivery_minutes: plannedMinutes }),
          symptoms: values.symptoms.trim() || null, status, dtc_codes: codes.map((code) => ({ code })),
          ...(!advisor && {
            diagnosis: values.diagnosis.trim() || null, actions: values.actions.trim() || null,
            result: values.result.trim() || null, approved_by_mechanic: approved,
          }),
        };
        submission = { payload };
        current = persist({ ...current, pending: submission });
      }
      let orderId = submission.orderId;
      if (!orderId) {
        creating = true;
        const result = appointment ? await api.createAppointmentOrder(session!, appointment.id, submission.payload)
          : { order: await api.createOrder(session!, submission.payload), already_linked: false };
        creating = false;
        if (result.already_linked) {
          persist({ ...current, pending: undefined, existingOrderId: result.order.id });
          return;
        }
        orderId = result.order.id;
        current = persist({ ...current, pending: { ...submission, orderId } });
      }
      for (const [index, photo] of current.photos.entries()) {
        if (!photo || photo.uploaded) continue;
        const file = store!.photo(photo.id);
        if (!file.exists) throw new Error(copy.missingPhoto);
        await api.uploadPhoto(session!, orderId, file.uri, "before", "", photo.id);
        const revised: IntakeDraft["photos"] = [...current.photos];
        revised[index] = { ...photo, uploaded: true };
        current = persist({ ...current, photos: revised });
      }
      store!.drafts.finish(localId);
      try { store!.clearOrphanPhotos(); } catch { /* The submission is already complete. */ }
      setCompletedId(orderId);
    } catch (failure) {
      if (failure instanceof ApiError && failure.status === 401) {
        await invalidate().catch(() => setError(errorText(failure)));
      } else {
        if (failure instanceof ApiError && failure.status === 0) setOffline(true);
        setError(failure instanceof Error ? failure.message : errorText(failure));
        // These validation failures happen before creation. Timeouts and conflicts retain the request.
        if (creating && failure instanceof ApiError && [403, 404, 422].includes(failure.status)) {
          try { persist({ ...current, pending: undefined }); } catch { setError(copy.storage); }
        }
      }
    } finally {
      running.current = false;
      setBusy(false);
    }
  }

  function edit(key: keyof typeof emptyIntakeFields, value: string) {
    change({ ...draft!, values: { ...values, [key]: value } });
  }

  return <Screen>
    <Heading kicker={t("orders.kicker")} title={t("orders.title")} subtitle={t("orders.subtitle")} />
    {appointment && <Card>
      <Kicker>{appointmentCopy.source}</Kicker>
      <Title small>{appointment.service_type}</Title>
      <Copy small>{formatDate(appointment.scheduled_start, language, "Europe/Istanbul")}</Copy>
    </Card>}
    {existingOrderId && <Card>
      <Title small>{appointmentCopy.linked}</Title>
      <Copy>{appointmentCopy.kept}</Copy>
      <Button label={appointmentCopy.openOrder}
        onPress={() => router.push({ pathname: "/orders/[id]", params: { id: existingOrderId } })} />
      <Button label={draftCopy.title} secondary onPress={() => router.navigate("/intake-drafts")} />
    </Card>}
    {vehicle && <IntakeHistoryCard key={vehicle.id} vehicleId={vehicle.id} store={store} reload={reload} />}
    <Card form>
      <View><Kicker>{t("orders.intake")}</Kicker><Title small>{t("orders.create")}</Title></View>
      <Copy small>{busy && pending ? copy.sending : pending ? copy.pending : copy.saved}</Copy>
      {pending?.orderId && <Copy small>
        {draftCopy.orderCreated}{attached > 0 ? ` · ${draftCopy.summary(uploaded, attached)}` : ""}
      </Copy>}
      {offline && <Copy small>{copy.offline}</Copy>}
      {!choices.length && <Copy small>{copy.loadVehicles}</Copy>}
      {(Boolean(appointment) || offline || !choices.length) && <Button label={t("common.refresh")} secondary disabled={busy} onPress={() => {
        setError(""); setReload((value) => value + 1);
      }} />}
      <ChoiceField label={t("orders.vehicle")} value={vehicle?.id ?? ""} disabled={locked || Boolean(appointment)}
        searchPlaceholder={t("vehicles.search")}
        choices={[{ value: "", label: t("orders.selectVehicle") }, ...choices.map((row) => ({
          value: row.id, label: `${row.anonymous_code} · ${row.brand} ${row.model}`,
        }))]} onChange={(value) => {
          const selected = choices.find(({ id }) => id === value) ?? null;
          change({ ...draft, vehicle: selected, values: {
            ...values, mileage: selected?.mileage?.toString() ?? "",
            customerPhone: vehicle && vehicle.id !== selected?.id ? "" : values.customerPhone,
            customerEmail: vehicle && vehicle.id !== selected?.id ? "" : values.customerEmail,
          } });
        }} />
      <ChoiceField label={t("orders.initialStatus")} value={status} disabled={locked}
        choices={WORK_ORDER_STATUSES.filter((value) => value !== "cancelled" && (!advisor || ["draft", "inspection"].includes(value)))
          .map((value) => ({ value, label: t(`status.${value}`) }))}
        onChange={(value) => change({ ...draft, status: value as WorkOrderDraft["status"] })} />
      <Field label={t("orders.mileage")} value={values.mileage} maxLength={7} keyboardType="number-pad"
        onChangeText={(value) => edit("mileage", value)} editable={!locked} />
      {canRecordCustomerPhone && <View style={{ gap: 5 }}>
        <Field label={t("orders.customerPhoneOptional")} value={values.customerPhone} maxLength={40} keyboardType="phone-pad"
          placeholder="+90 5XX XXX XX XX" onChangeText={(value) => edit("customerPhone", value)} editable={!locked} />
        {invalidCustomerPhone ? <Notice message={t("orders.customerPhoneInvalid")} /> : <Copy small>{t("orders.customerPhoneHelp")}</Copy>}
        <Field label={t("orders.customerEmailOptional")} value={values.customerEmail} maxLength={254} keyboardType="email-address"
          autoCapitalize="none" autoCorrect={false} autoComplete="off" onChangeText={(value) => edit("customerEmail", value)} editable={!locked} />
        {invalidCustomerEmail ? <Notice message={t("orders.customerEmailInvalid")} /> : <Copy small>{t("orders.customerEmailHelp")}</Copy>}
      </View>}
      <Field label={t("orders.complaint")} placeholder={t("orders.complaintPlaceholder")} value={values.complaint}
        onChangeText={(value) => edit("complaint", value)} multiline editable={!locked} />
      <Field label={t("orders.symptoms")} placeholder={t("orders.symptomsPlaceholder")} value={values.symptoms}
        onChangeText={(value) => edit("symptoms", value)} multiline editable={!locked} />
      <Field label={t("orders.dtc")} placeholder="P0299, U0100" value={values.obd}
        onChangeText={(value) => edit("obd", value)} autoCapitalize="characters" editable={!locked} />
      {canPlanDelivery && <View style={{ gap: 6 }}>
        <Field label={t("orders.deliveryMinutes")} value={values.plannedDeliveryMinutes} maxLength={6} keyboardType="number-pad"
          onChangeText={(value) => edit("plannedDeliveryMinutes", value)} editable={!locked} />
        {invalidPlannedMinutes ? <Notice message={t("orders.invalidDeliveryMinutes")} />
          : <Copy small>{t("orders.deliveryEstimateHelp")}</Copy>}
        {offline && <Copy small>{t("orders.deliverySuggestionOffline")}</Copy>}
        {suggestion !== undefined && <Copy small>{suggestion && suggestedMinutes != null ? t("orders.deliverySuggestion", {
          count: formatNumber(suggestion.sample_count, language), minutes: formatNumber(suggestedMinutes, language),
        }) : t(suggestion ? "orders.noDeliverySuggestion" : "orders.deliverySuggestionError")}</Copy>}
        {suggestedMinutes != null && <Button label={t("orders.useDeliverySuggestion")} secondary
          disabled={locked || plannedMinutes === suggestedMinutes} onPress={() => edit("plannedDeliveryMinutes", String(suggestedMinutes))} />}
      </View>}
      {!advisor && <>
        <Field label={t("orders.diagnosis")} placeholder={t("orders.diagnosisPlaceholder")} value={values.diagnosis}
          onChangeText={(value) => edit("diagnosis", value)} multiline editable={!locked} />
        <Field label={t("orders.actions")} value={values.actions} onChangeText={(value) => edit("actions", value)} multiline editable={!locked} />
        <Field label={t("orders.result")} value={values.result} onChangeText={(value) => edit("result", value)} multiline editable={!locked} />
        <Pressable accessibilityRole="checkbox" accessibilityState={{ checked: approved, disabled: locked }} disabled={locked}
          onPress={() => change({ ...draft, approved: !approved })}
          style={{ gap: 5, padding: 10, borderRadius: 11, borderWidth: 1, borderColor: color.border, backgroundColor: color.input }}>
          <Text style={{ color: color.text, fontWeight: "700" }}>{approved ? "☑" : "☐"} {t("orders.approved")}</Text>
          <Copy small>{t("orders.approvedHelp")}</Copy>
        </Pressable>
      </>}
      {(!advisor || photos.some(Boolean)) && <>
        <Title small>{copy.photos}</Title>
        {photos.map((photo, index) => <View key={index} style={{ gap: 8 }}>
          <Copy>{copy.photo} {index + 1}</Copy>
          {photo && <Image source={store.photo(photo.id).uri} contentFit="cover" accessibilityLabel={`${copy.photo} ${index + 1}`}
            style={{ height: 145, borderRadius: 10, backgroundColor: color.input }} />}
          {!locked && <>
            {!advisor && <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 8 }}>
              <Button label={`${copy.gallery} · ${index + 1}`} secondary onPress={() => void choosePhoto(index, false)} />
              <Button label={`${copy.camera} · ${index + 1}`} secondary onPress={() => void choosePhoto(index, true)} />
            </View>}
            {photo && <Button label={`${copy.remove} · ${index + 1}`} secondary onPress={() => removePhoto(index)} />}
          </>}
        </View>)}
      </>}
      {!existingOrderId && <Button label={pending ? copy.retry : copy.send} busy={busy}
        disabled={!vehicle || values.complaint.trim().length < 3 || (!pending && (invalidCustomerPhone || invalidCustomerEmail || invalidPlannedMinutes))}
        onPress={() => void send()} />}
      <Notice message={error} />
    </Card>
  </Screen>;
}
