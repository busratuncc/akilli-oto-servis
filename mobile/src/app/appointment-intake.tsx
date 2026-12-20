import { router, useFocusEffect, useLocalSearchParams } from "expo-router";
import CalendarDays from "lucide-react-native/icons/calendar-days";
import ClipboardList from "lucide-react-native/icons/clipboard-list";
import { useCallback, useMemo, useRef, useState } from "react";
import { View } from "react-native";

import { canOpenPage } from "../../../frontend/src/access";
import { formatDate, vehicleSearchKey } from "../../../frontend/src/utils";
import { api, ApiError, errorText } from "../api";
import type { IntakeAppointment, IntakeSchedule, IntakeVehicle } from "../api";
import { useAppearance } from "../appearance";
import { appointmentIntakeMessages, intakeDraftMessages } from "../intakeDraftMessages";
import { emptyIntake, intakeStore } from "../offlineIntake";
import type { IntakeSnapshot, SavedIntake } from "../offlineIntake";
import { useSession } from "../session";
import { Button, Card, Copy, Field, Heading, Kicker, Notice, Screen, Title } from "../ui";

export default function AppointmentIntake() {
  const { account, invalidate } = useSession();
  const { appointmentId } = useLocalSearchParams<{ appointmentId?: string }>();
  const { language, t } = useAppearance();
  const copy = appointmentIntakeMessages[language];
  const localCopy = intakeDraftMessages[language];
  const [snapshot, setSnapshot] = useState<IntakeSnapshot<IntakeSchedule>>();
  const [local, setLocal] = useState<Record<string, SavedIntake>>({});
  const [query, setQuery] = useState("");
  const [loading, setLoading] = useState(true);
  const [offline, setOffline] = useState(false);
  const [error, setError] = useState("");
  const refresh = useRef<() => void>(() => {});
  const session = account?.session;
  const userId = account?.user.id;
  const workshopId = account?.user.workshop_id ?? null;
  const allowed = Boolean(account && canOpenPage(account.user.role, "/appointments"));
  const store = useMemo(() => userId ? intakeStore({ id: userId, workshop_id: workshopId }) : null, [userId, workshopId]);

  useFocusEffect(useCallback(() => {
    if (!store || !session || !allowed) return;
    let active = true;
    let attempt = 0;
    const load = () => {
      const request = ++attempt;
      setError("");
      setLoading(true);
      try {
        setLocal(Object.fromEntries(store.drafts.list()));
        const cached = store.schedule.read();
        const linked = appointmentId ? store.appointment(appointmentId).read() : undefined;
        const scheduled = appointmentId && cached?.value.appointments.find((item) => item.id === appointmentId);
        const matching = cached && scheduled ? {
          ...cached, value: { ...cached.value, appointments: [scheduled] },
        } : undefined;
        setSnapshot(appointmentId ? (matching && (!linked || matching.fetchedAt > linked.fetchedAt) ? matching : linked) : cached);
      } catch {
        setError(localCopy.storage);
      }
      const fetchedAt = new Date().toISOString();
      void api.intakeSchedule(session, appointmentId).then((data) => {
        if (!active || attempt !== request) return;
        setOffline(false);
        try {
          if (appointmentId) {
            store.appointment(appointmentId).write({ value: data, fetchedAt });
            for (const history of data.histories) store.cacheHistory(history, fetchedAt);
            setSnapshot({ value: data, fetchedAt });
          } else setSnapshot(store.cacheSchedule(data, fetchedAt));
        } catch {
          setSnapshot({ value: data, fetchedAt });
          setError(localCopy.storage);
        }
      }).catch((failure) => {
        if (!active || attempt !== request) return;
        if (failure instanceof ApiError && failure.status === 401) {
          void invalidate().catch(() => setError(errorText(failure)));
        } else if (failure instanceof ApiError && failure.status === 0) {
          setOffline(true);
        } else {
          if (failure instanceof ApiError && failure.status === 403) setSnapshot(undefined);
          setError(errorText(failure));
        }
      }).finally(() => { if (active && attempt === request) setLoading(false); });
    };
    refresh.current = load;
    load();
    return () => { active = false; };
  }, [store, session, allowed, invalidate, localCopy.storage, appointmentId]));

  if (!allowed) return <Screen><Notice message={t("team.forbidden")} /></Screen>;

  function accept(appointment: IntakeAppointment, vehicle: IntakeVehicle) {
    if (!store) return;
    try {
      const id = appointment.id;
      if (!store.drafts.get(id)) {
        const draft = emptyIntake(vehicle);
        draft.appointment = {
          id, scheduled_start: appointment.scheduled_start, service_type: appointment.service_type,
        };
        draft.values.complaint = appointment.customer_complaint;
        store.drafts.save(id, draft);
      }
      router.push({ pathname: "/new-order", params: { draftId: id } });
    } catch {
      setError(localCopy.storage);
    }
  }

  const vehicles = new Map(snapshot?.value.histories.map(({ vehicle }) => [vehicle.id, vehicle]));
  const term = vehicleSearchKey(query);
  const rows = snapshot?.value.appointments.filter((item) => {
    const vehicle = vehicles.get(item.vehicle_id);
    return !term || vehicleSearchKey([
      vehicle?.anonymous_code, vehicle?.brand, vehicle?.model, item.service_type, item.customer_complaint,
    ].join(" ")).includes(term);
  });
  return <Screen>
    <Heading kicker={t("nav.appointments")} title={copy.title} />
    <Button label={t("common.refresh")} busy={loading} secondary onPress={() => refresh.current()} />
    <Button icon={CalendarDays} label={copy.calendar} secondary
      onPress={() => router.push({ pathname: "/panel", params: { page: "/appointments" } })} />
    <Notice message={error} />
    {offline && <Copy small>{snapshot ? copy.offline : copy.loadFirst}</Copy>}
    {snapshot && <>
      <Copy small>{copy.cachedAt} · {formatDate(snapshot.fetchedAt, language, "Europe/Istanbul")}</Copy>
      {snapshot.value.appointments.length > 0 && <Field label={copy.search} placeholder={copy.search} hiddenLabel
        value={query} onChangeText={setQuery} />}
      {rows?.length === 0 && <Card><Copy>{term ? t("vehicles.noMatch") : appointmentId ? copy.noAppointment : copy.empty}</Copy></Card>}
      {rows?.map((item) => {
        const vehicle = vehicles.get(item.vehicle_id);
        const draft = local[item.id];
        const existing = draft?.existingOrderId ?? item.work_order_id;
        const canResume = draft && !draft.existingOrderId;
        return <Card key={item.id}>
          <View style={{ gap: 4 }}>
            <Kicker>{t(`schedule.status.${item.status}`)}</Kicker>
            <Title small>{item.service_type}</Title>
            <Copy>{vehicle ? `${vehicle.anonymous_code} · ${vehicle.brand} ${vehicle.model}` : t("common.unknownVehicle")}</Copy>
            <Copy small>{formatDate(item.scheduled_start, language, "Europe/Istanbul")}</Copy>
          </View>
          {existing && <Button secondary label={copy.openOrder}
            onPress={() => router.push({ pathname: "/orders/[id]", params: { id: existing } })} />}
          {vehicle && (canResume || !existing) && <Button icon={ClipboardList}
            label={canResume ? copy.resume : copy.accept} onPress={() => accept(item, vehicle)} />}
        </Card>;
      })}
    </>}
  </Screen>;
}
