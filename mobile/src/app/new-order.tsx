import { randomUUID } from "expo-crypto";
import { router, useLocalSearchParams } from "expo-router";
import { useEffect, useRef, useState } from "react";
import { ActivityIndicator, Pressable, Text, View } from "react-native";

import { WORK_ORDER_STATUSES } from "../../../frontend/src/utils";
import { api, errorText } from "../api";
import type { Vehicle, WorkOrderDraft } from "../api";
import { useAppearance } from "../appearance";
import { useSession } from "../session";
import { Button, Card, ChoiceField, Copy, Field, Heading, Kicker, Notice, Screen, Title } from "../ui";

const empty = { complaint: "", mileage: "", symptoms: "", obd: "", diagnosis: "", actions: "", result: "" };

export default function NewOrder() {
  const { account } = useSession();
  const { color, t } = useAppearance();
  const { vehicleId } = useLocalSearchParams<{ vehicleId: string }>();
  const [vehicles, setVehicles] = useState<Vehicle[]>([]);
  const [selected, setSelected] = useState("");
  const [values, setValues] = useState(empty);
  const [status, setStatus] = useState<WorkOrderDraft["status"]>("draft");
  const [approved, setApproved] = useState(false);
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [reload, setReload] = useState(0);
  const request = useRef<{ id: string; values: string } | null>(null);
  const submitting = useRef(false);
  const session = account?.session;
  const advisor = account?.user.role === "advisor";

  useEffect(() => {
    if (!session) return;
    let active = true;
    void api.vehicles(session).then((rows) => {
      if (!active) return;
      const available = rows.filter((row) => !row.archived_at);
      setVehicles(available);
      const vehicle = available.find((row) => row.id === vehicleId);
      setSelected(vehicle?.id ?? "");
      if (vehicle) setValues((current) => ({ ...current, mileage: vehicle.mileage?.toString() ?? "" }));
    }).catch((requestError) => {
      if (active) setError(errorText(requestError));
    }).finally(() => {
      if (active) setLoading(false);
    });
    return () => { active = false; };
  }, [session, vehicleId, reload]);

  async function save() {
    if (!session || !selected || submitting.current) return;
    const description = values.complaint.trim();
    const distance = values.mileage ? Number(values.mileage) : null;
    const codes = [...new Set(values.obd.toUpperCase().split(/[\s,;]+/).filter(Boolean))];
    if (description.length < 3 || (distance !== null && (!/^\d+$/.test(values.mileage) || distance > 5_000_000))
      || codes.some((code) => !/^[PCBU][0-3][A-F0-9]{3}$/.test(code))) {
      setError(t("orders.createError"));
      return;
    }
    const payload = {
      vehicle_id: selected, customer_complaint: description, mileage: distance,
      symptoms: values.symptoms.trim() || null, status, dtc_codes: codes.map((code) => ({ code })),
      ...(!advisor && {
        diagnosis: values.diagnosis.trim() || null, actions: values.actions.trim() || null,
        result: values.result.trim() || null, approved_by_mechanic: approved,
      }),
    };
    submitting.current = true;
    setBusy(true);
    setError("");
    try {
      const serialized = JSON.stringify(payload);
      if (request.current?.values !== serialized) request.current = { id: randomUUID(), values: serialized };
      const order = await api.createOrder(session, { ...payload, client_request_id: request.current.id });
      router.replace({ pathname: "/orders/[id]", params: { id: order.id } });
    } catch (requestError) {
      setError(errorText(requestError));
    } finally {
      submitting.current = false;
      setBusy(false);
    }
  }

  function edit(key: keyof typeof empty, value: string) {
    setValues((current) => ({ ...current, [key]: value }));
  }

  return <Screen>
    <Heading kicker={t("orders.kicker")} title={t("orders.title")} subtitle={t("orders.subtitle")} />
    <Notice message={error} />
    {loading && <ActivityIndicator color={color.accent} accessibilityLabel={t("common.loading")} />}
    {!loading && vehicles.length === 0 && <Card>
      <Copy>{t("orders.needVehicle")}</Copy>
      {error && <Button label={t("common.refresh")} secondary onPress={() => {
        setLoading(true); setError(""); setReload((value) => value + 1);
      }} />}
    </Card>}
    {!loading && vehicles.length > 0 && <Card form>
      <View><Kicker>{t("orders.intake")}</Kicker><Title small>{t("orders.create")}</Title></View>
      <ChoiceField label={t("orders.vehicle")} value={selected} disabled={busy}
        choices={[{ value: "", label: t("orders.selectVehicle") }, ...vehicles.map((vehicle) => ({
          value: vehicle.id, label: `${vehicle.anonymous_code} · ${vehicle.brand} ${vehicle.model}`,
        }))]} onChange={(value) => { setSelected(value); edit("mileage", vehicles.find(({ id }) => id === value)?.mileage?.toString() ?? ""); }} />
      <ChoiceField label={t("orders.initialStatus")} value={status} disabled={busy}
        choices={WORK_ORDER_STATUSES.filter((value) => value !== "cancelled" && (!advisor || ["draft", "inspection"].includes(value)))
          .map((value) => ({ value, label: t(`status.${value}`) }))} onChange={(value) => setStatus(value as WorkOrderDraft["status"])} />
      <Field label={t("orders.mileage")} value={values.mileage} maxLength={7} keyboardType="number-pad"
        onChangeText={(value) => edit("mileage", value)} editable={!busy} />
      <Field label={t("orders.complaint")} placeholder={t("orders.complaintPlaceholder")} value={values.complaint}
        onChangeText={(value) => edit("complaint", value)} multiline editable={!busy} />
      <Field label={t("orders.symptoms")} placeholder={t("orders.symptomsPlaceholder")} value={values.symptoms}
        onChangeText={(value) => edit("symptoms", value)} multiline editable={!busy} />
      <Field label={t("orders.dtc")} placeholder="P0299, U0100" value={values.obd}
        onChangeText={(value) => edit("obd", value)} autoCapitalize="characters" editable={!busy} />
      {!advisor && <>
        <Field label={t("orders.diagnosis")} placeholder={t("orders.diagnosisPlaceholder")} value={values.diagnosis}
          onChangeText={(value) => edit("diagnosis", value)} multiline editable={!busy} />
        <Field label={t("orders.actions")} value={values.actions} onChangeText={(value) => edit("actions", value)} multiline editable={!busy} />
        <Field label={t("orders.result")} value={values.result} onChangeText={(value) => edit("result", value)} multiline editable={!busy} />
        <Pressable accessibilityRole="checkbox" accessibilityState={{ checked: approved, disabled: busy }} disabled={busy}
          onPress={() => setApproved(!approved)} style={{ gap: 5, padding: 10, borderRadius: 11, borderWidth: 1, borderColor: color.border, backgroundColor: color.input }}>
          <Text style={{ color: color.text, fontWeight: "700" }}>{approved ? "☑" : "☐"} {t("orders.approved")}</Text>
          <Copy small>{t("orders.approvedHelp")}</Copy>
        </Pressable>
      </>}
      <Button label={t("orders.submit")} busy={busy} disabled={!selected || values.complaint.trim().length < 3} onPress={() => void save()} />
    </Card>}
  </Screen>;
}
