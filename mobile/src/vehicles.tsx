import { LinearGradient } from "expo-linear-gradient";
import { router } from "expo-router";
import Archive from "lucide-react-native/icons/archive";
import ArchiveRestore from "lucide-react-native/icons/archive-restore";
import CarFront from "lucide-react-native/icons/car-front";
import Fuel from "lucide-react-native/icons/fuel";
import Gauge from "lucide-react-native/icons/gauge";
import Pencil from "lucide-react-native/icons/pencil";
import Plus from "lucide-react-native/icons/plus";
import Search from "lucide-react-native/icons/search";
import Trash2 from "lucide-react-native/icons/trash-2";
import { useEffect, useRef, useState } from "react";
import { Alert, Pressable, StyleSheet, Text, View } from "react-native";

import catalog from "../../frontend/src/data/vehicleCatalog.json";
import { formatNumber, vehicleSearchKey } from "../../frontend/src/utils";
import { formatVehicleFuel, getVehicleVariants, vehicleSpecOptions } from "../../frontend/src/vehicleSpecs";
import { api, errorText } from "./api";
import type { AuthUser, Vehicle, VehiclePayload, WorkOrder } from "./api";
import { useAppearance } from "./appearance";
import { Button, Card, Copy, Field, Heading, Kicker, Notice, TintIcon, Title } from "./ui";

const models: Readonly<Record<string, readonly string[]>> = catalog;
const brands = Object.keys(models);
const empty = { anonymous_code: "", brand: "", model: "", model_year: "", engine: "", fuel_type: "", mileage: "" };

function SuggestionField({ label, placeholder, value, options, onChange, disabled, limit, numeric, format }: {
  label: string; placeholder?: string; value: string; options: readonly string[]; onChange: (value: string) => void;
  disabled: boolean; limit: number; numeric?: boolean; format?: (value: string) => string;
}) {
  const { color } = useAppearance();
  const [focused, setFocused] = useState(false);
  const query = options.includes(value) ? "" : vehicleSearchKey(value);
  const suggestions = focused && !disabled ? options.filter((option) =>
    vehicleSearchKey(option).includes(query) || (format && vehicleSearchKey(format(option)).includes(query))).slice(0, 7) : [];
  return <View style={{ gap: 5 }}>
    <Field label={label} placeholder={placeholder} value={format ? format(value) : value} onChangeText={onChange}
      maxLength={limit} keyboardType={numeric ? "number-pad" : "default"} editable={!disabled}
      onFocus={() => setFocused(true)} onBlur={() => setFocused(false)} />
    {suggestions.length > 0 && <View style={[styles.suggestions, { borderColor: color.border, backgroundColor: color.input }]}>
      {suggestions.map((option) => <Pressable key={option} accessibilityRole="button" style={styles.suggestion}
        onPress={() => { onChange(option); setFocused(false); }}>
        <Text style={{ color: color.text, fontSize: 14 }}>{format ? format(option) : option}</Text>
      </Pressable>)}
    </View>}
  </View>;
}

export function VehicleForm({ editing, busy, onSave, onCancel, onError }: {
  editing?: Vehicle; busy: boolean; onSave: (payload: VehiclePayload) => void; onCancel: () => void; onError: (message: string) => void;
}) {
  const { t } = useAppearance();
  const [form, setForm] = useState(() => editing ? {
    anonymous_code: editing.anonymous_code, brand: editing.brand, model: editing.model,
    engine: editing.engine ?? "", fuel_type: editing.fuel_type ?? "",
    model_year: editing.model_year?.toString() ?? "", mileage: editing.mileage?.toString() ?? "",
  } : empty);
  const [variants, setVariants] = useState<{ key: string; data: Awaited<ReturnType<typeof getVehicleVariants>> }>();
  const brand = brands.find((name) => vehicleSearchKey(name) === vehicleSearchKey(form.brand)) ?? "";
  const model = models[brand]?.find((name) => vehicleSearchKey(name) === vehicleSearchKey(form.model)) ?? "";
  const modelKey = `${brand}:${model}`;

  useEffect(() => {
    if (!brand || !model) return;
    let active = true;
    void getVehicleVariants(brand, model).then((data) => { if (active) setVariants({ key: modelKey, data }); }).catch(() => {});
    return () => { active = false; };
  }, [brand, model, modelKey]);

  const specs = vehicleSpecOptions(variants?.key === modelKey ? variants.data : [], form.model_year, form.engine);

  function save() {
    const year = form.model_year ? Number(form.model_year) : null;
    const mileage = form.mileage ? Number(form.mileage) : null;
    if ((year !== null && (!Number.isInteger(year) || year < 1950 || year > 2100)) ||
      (mileage !== null && (!Number.isInteger(mileage) || mileage < 0 || mileage > 5_000_000))) {
      onError(t("vehicles.saveError"));
      return;
    }
    const payload = {
      brand: form.brand.trim(), model: form.model.trim(), model_year: year, mileage,
      engine: form.engine.trim() || null, fuel_type: form.fuel_type.trim() || null,
    };
    onSave({ anonymous_code: form.anonymous_code.trim(), ...payload });
  }

  return <Card form>
    <View><Kicker>{editing?.anonymous_code ?? t("vehicles.new")}</Kicker><Title small>{t(editing ? "vehicles.editTitle" : "vehicles.info")}</Title></View>
    <Field label={t("vehicles.code")} placeholder="ARAC-01" value={form.anonymous_code} editable={!editing && !busy}
      autoCapitalize="characters" maxLength={32} onChangeText={(anonymous_code) => setForm({ ...form, anonymous_code })} />
    <SuggestionField label={t("vehicles.brand")} placeholder={t("vehicles.searchBrand")} value={form.brand} options={brands}
      limit={80} disabled={busy} onChange={(value) => setForm((current) => vehicleSearchKey(value) === vehicleSearchKey(current.brand) ?
        { ...current, brand: value } : { ...current, brand: value, model: "", model_year: "", engine: "", fuel_type: "" })} />
    <SuggestionField label={t("vehicles.model")} placeholder={t("vehicles.searchModel")} value={form.model} options={models[brand] ?? []}
      limit={80} disabled={busy} onChange={(value) => setForm((current) => vehicleSearchKey(value) === vehicleSearchKey(current.model) ?
        { ...current, model: value } : { ...current, model: value, model_year: "", engine: "", fuel_type: "" })} />
    <SuggestionField label={t("vehicles.year")} placeholder="2018" value={form.model_year} options={specs.years}
      limit={4} numeric disabled={busy} onChange={(model_year) => setForm({ ...form, model_year })} />
    <SuggestionField label={t("vehicles.engine")} placeholder="1.5 dCi" value={form.engine} options={specs.engines}
      limit={120} disabled={busy} onChange={(engine) => setForm({ ...form, engine })} />
    <SuggestionField label={t("vehicles.fuel")} placeholder={t("vehicles.fuelExample")} value={form.fuel_type} options={specs.fuels}
      limit={40} format={(fuel) => formatVehicleFuel(fuel, t)} disabled={busy} onChange={(fuel_type) => setForm({ ...form, fuel_type })} />
    <Field label={t("vehicles.mileage")} placeholder="182000" value={form.mileage} maxLength={7} keyboardType="number-pad"
      editable={!busy} onChangeText={(mileage) => setForm({ ...form, mileage })} />
    <View style={styles.actions}>
      <Button label={t("common.cancel")} secondary disabled={busy} onPress={onCancel} />
      <Button label={t(editing ? "vehicles.saveChanges" : "vehicles.save")} busy={busy}
        disabled={!form.brand.trim() || !form.model.trim() || (!editing && form.anonymous_code.trim().length < 3)} onPress={save} />
    </View>
  </Card>;
}

export function Vehicles({ vehicles, orders, user, session, refresh }: {
  vehicles: Vehicle[]; orders: WorkOrder[]; user: Pick<AuthUser, "role">; session: string; refresh: () => void;
}) {
  const { color, t, language } = useAppearance();
  const [archived, setArchived] = useState(false);
  const [search, setSearch] = useState("");
  const [editing, setEditing] = useState<Vehicle | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const saving = useRef(false);
  const canManage = user.role !== "mechanic";
  const code = vehicleSearchKey(search);
  const archivedCount = vehicles.filter((vehicle) => vehicle.archived_at).length;
  const shown = vehicles.filter((vehicle) => Boolean(vehicle.archived_at) === archived &&
    vehicleSearchKey(`${vehicle.anonymous_code} ${vehicle.brand} ${vehicle.model}`).includes(code));
  async function change(operation: () => Promise<unknown>, message: string, close?: boolean) {
    if (saving.current) return;
    saving.current = true;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await operation();
      if (close) setEditing(null);
      setNotice(t(message));
      refresh();
    } catch (requestError) {
      setError(errorText(requestError));
    } finally {
      saving.current = false;
      setBusy(false);
    }
  }

  function confirm(vehicle: Vehicle, action: "archive" | "delete") {
    Alert.alert(t(`vehicles.${action}`), t(`vehicles.${action}Prompt`, { code: vehicle.anonymous_code }), [
      { text: t("common.cancel"), style: "cancel" },
      { text: t(`vehicles.${action}Confirm`), style: action === "delete" ? "destructive" : "default",
        onPress: () => void change(() => action === "archive" ? api.archiveVehicle(session, vehicle.id, true) : api.deleteVehicle(session, vehicle.id),
          action === "archive" ? "vehicles.archiveDone" : "vehicles.deleteDone") },
    ]);
  }

  return <>
    <Heading kicker={t("vehicles.kicker")} title={t("vehicles.title")} subtitle={t("vehicles.subtitle")}>
      {canManage && <Button icon={Plus} label={t("vehicles.add")} disabled={busy} onPress={() => router.push("/new-vehicle")} />}
    </Heading>
    <Notice message={error} />
    {notice && <Copy small>{notice}</Copy>}
    {canManage && editing && <VehicleForm key={editing.id} editing={editing} busy={busy}
      onCancel={() => { setEditing(null); setError(""); }} onError={setError}
      onSave={({ brand, model, model_year, mileage, engine, fuel_type }) => void change(
        () => api.updateVehicle(session, editing.id, { brand, model, model_year, mileage, engine, fuel_type }), "vehicles.updated", true,
      )} />}
    <Card>
      <Title small>{t(archived ? "vehicles.archivedList" : "vehicles.inventory")}</Title>
      <Field label={t("vehicles.search")} placeholder={t("vehicles.search")} icon={Search} hiddenLabel value={search} onChangeText={setSearch} />
      <View style={styles.actions}>
        <Button label={`${t("vehicles.activeList")} · ${vehicles.length - archivedCount}`} secondary selected={!archived} onPress={() => setArchived(false)} />
        <Button label={`${t("vehicles.archivedList")} · ${archivedCount}`} secondary selected={archived} onPress={() => setArchived(true)} />
      </View>
      {shown.map((vehicle) => <LinearGradient key={vehicle.id} colors={color.vehicle} style={[styles.vehicle, { borderColor: color.border }]}>
        <Pressable accessibilityRole="button" onPress={() => router.push({ pathname: "/vehicles/[id]", params: { id: vehicle.id } })} style={{ gap: 6 }}>
          <View style={styles.between}>
            <TintIcon icon={CarFront} tone="blue" size={45} />
            <Text style={[styles.chip, { color: color.chipText, backgroundColor: color.chip }]}>{vehicle.anonymous_code}</Text>
          </View>
          <Text style={[styles.model, { color: color.text }]}>{vehicle.brand} {vehicle.model}</Text>
          <Copy small>{vehicle.model_year ?? t("vehicles.noYear")} · {vehicle.engine || t("vehicles.noEngine")}</Copy>
          <View style={styles.meta}>
            <View style={styles.inline}><Gauge size={15} color={color.muted} /><Copy small>{formatNumber(vehicle.mileage, language)} km</Copy></View>
            <View style={styles.inline}><Fuel size={15} color={color.muted} /><Copy small>{vehicle.fuel_type ? formatVehicleFuel(vehicle.fuel_type, t) : "—"}</Copy></View>
          </View>
          <View style={[styles.service, { borderColor: color.border }]}>
            <Text style={{ color: color.accent, fontWeight: "800" }}>{orders.filter((order) => order.vehicle_id === vehicle.id).length}</Text>
            <Copy small>{t("vehicles.serviceRecord")}</Copy>
          </View>
        </Pressable>
        {canManage && <View style={styles.actions}>
          <Button icon={Pencil} label={t("vehicles.edit")} secondary disabled={busy} onPress={() => { setEditing(vehicle); setError(""); setNotice(""); }} />
          {vehicle.archived_at ? <Button icon={ArchiveRestore} label={t("vehicles.restore")} secondary disabled={busy}
            onPress={() => void change(() => api.archiveVehicle(session, vehicle.id, false), "vehicles.restoreDone")} /> :
            vehicle.has_history ? <Button icon={Archive} label={t("vehicles.archive")} secondary disabled={busy} onPress={() => confirm(vehicle, "archive")} /> :
            user.role === "owner" && <Button icon={Trash2} label={t("vehicles.delete")} secondary disabled={busy} onPress={() => confirm(vehicle, "delete")} />}
        </View>}
      </LinearGradient>)}
      {shown.length === 0 && <Copy small>{t(archived && !code && !archivedCount ? "vehicles.archiveEmpty" : "vehicles.noMatch")}</Copy>}
    </Card>
  </>;
}

const styles = StyleSheet.create({
  actions: { flexDirection: "row", flexWrap: "wrap", gap: 8 },
  between: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", gap: 6, marginBottom: 11 },
  vehicle: { borderWidth: 1, borderRadius: 15, padding: 18, gap: 13 },
  chip: { paddingHorizontal: 9, paddingVertical: 6, borderRadius: 99, fontSize: 11, fontWeight: "800" },
  model: { fontSize: 16, fontWeight: "800" },
  meta: { gap: 8, marginVertical: 9 },
  inline: { flexDirection: "row", alignItems: "center", gap: 5 },
  service: { borderTopWidth: 1, paddingTop: 11, flexDirection: "row", alignItems: "center", gap: 5 },
  suggestions: { borderWidth: 1, borderRadius: 10, paddingHorizontal: 10 },
  suggestion: { minHeight: 36, justifyContent: "center" },
});
