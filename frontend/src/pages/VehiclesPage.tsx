import { FormEvent, useMemo, useState } from "react";
import { CarFront, Fuel, Gauge, Plus, Search } from "lucide-react";

import { api } from "../api";
import { VehicleCatalogInput } from "../components/VehicleCatalogInput";
import { VehicleSpecFields, formatVehicleFuel, type VehicleSpecValues } from "../components/VehicleSpecFields";
import catalog from "../data/vehicleCatalog.json";
import { useI18n } from "../i18n";
import type { Vehicle, WorkOrder } from "../types";
import { formatNumber, vehicleSearchKey } from "../utils";

const emptySpecs: VehicleSpecValues = { model_year: "", engine: "", fuel_type: "" };
const emptyVehicle = {
  anonymous_code: "",
  brand: "",
  model: "",
  ...emptySpecs,
  mileage: "",
};

const modelsByBrand: Readonly<Record<string, readonly string[]>> = catalog;
const brands = Object.keys(catalog);
const emptySelection = { brand: "", model: "" };

type Props = {
  canCreate: boolean;
  vehicles: Vehicle[];
  orders: WorkOrder[];
  onChanged: () => Promise<void>;
  notify: (message: string) => void;
  reportError: (message: string) => void;
};

export function VehiclesPage({ canCreate, vehicles, orders, onChanged, notify, reportError }: Props) {
  const { language, t } = useI18n();
  const [form, setForm] = useState(emptyVehicle);
  const [selection, setSelection] = useState(emptySelection);
  const [manual, setManual] = useState(false);
  const [query, setQuery] = useState("");
  const [showForm, setShowForm] = useState(vehicles.length === 0);
  const [saving, setSaving] = useState(false);

  function changeSpec(field: keyof VehicleSpecValues, value: string) {
    setForm((current) => {
      if (current[field] === value) return current;
      if (field === "model_year") return { ...current, model_year: value, engine: "", fuel_type: "" };
      if (field === "engine") return { ...current, engine: value, fuel_type: "" };
      return { ...current, fuel_type: value };
    });
  }

  const filteredVehicles = useMemo(() => {
    const normalized = vehicleSearchKey(query);
    if (!normalized) return vehicles;
    return vehicles.filter((vehicle) =>
      [vehicle.anonymous_code, vehicle.brand, vehicle.model, vehicle.engine]
        .filter(Boolean)
        .some((value) => value != null && vehicleSearchKey(value).includes(normalized)),
    );
  }, [query, vehicles]);

  async function submit(event: FormEvent) {
    event.preventDefault();
    const brand = manual ? form.brand.trim() : selection.brand;
    const model = manual ? form.model.trim() : selection.model;
    if (!brand || !model) {
      reportError(t("vehicles.catalogRequired"));
      return;
    }
    const year = form.model_year.trim();
    if (year && (!/^\d{4}$/.test(year) || Number(year) < 1950 || Number(year) > 2100)) {
      reportError(t("vehicles.specInvalidYear"));
      return;
    }
    setSaving(true);
    try {
      await api.createVehicle({
        ...form,
        brand,
        model,
        model_year: year ? Number(year) : null,
        engine: form.engine.trim() || null,
        fuel_type: form.fuel_type.trim() || null,
        mileage: form.mileage ? Number(form.mileage) : null,
      });
      setForm(emptyVehicle);
      setSelection(emptySelection);
      setManual(false);
      setShowForm(false);
      notify(t("vehicles.saved"));
      await onChanged();
    } catch (error) {
      reportError(error instanceof Error ? error.message : t("vehicles.saveError"));
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="page-stack">
      <section className="page-title-row">
        <div><span className="section-kicker">{t("vehicles.kicker")}</span><h2>{t("vehicles.title")}</h2><p>{t("vehicles.subtitle")}</p></div>
        {canCreate && <button className="primary-button" onClick={() => setShowForm((value) => !value)}><Plus size={18} /> {t("vehicles.add")}</button>}
      </section>

      {canCreate && showForm && (
        <section className="panel form-panel">
          <div className="panel-heading"><div><span className="section-kicker">{t("vehicles.new")}</span><h3>{t("vehicles.info")}</h3></div></div>
          <form className="form-grid" onSubmit={submit}>
            <div className="vehicle-catalog-actions span-2">
              <button type="button" className="ghost-button" onClick={() => {
                if (manual) setForm((current) => ({ ...current, ...selection, ...emptySpecs }));
                setManual(!manual);
              }}>{t(manual ? "vehicles.catalogBack" : "vehicles.enterManually")}</button>
              <a href="https://vehiclesdb.com" target="_blank" rel="noreferrer">{t("vehicles.catalogSource")}</a>
              <a href="https://github.com/gor3a/vehicle-makes-models" target="_blank" rel="noreferrer">{t("vehicles.specSource")}</a>
            </div>
            <label>{t("vehicles.code")}<input required minLength={3} value={form.anonymous_code} onChange={(event) => setForm({ ...form, anonymous_code: event.target.value.toUpperCase() })} placeholder="ARAC-001" /></label>
            {manual ? <>
              <label>{t("vehicles.brand")}<input required maxLength={80} value={form.brand} onChange={(event) => setForm({ ...form, ...emptySpecs, brand: event.target.value })} placeholder="Renault" /></label>
              <label>{t("vehicles.model")}<input required maxLength={80} value={form.model} onChange={(event) => setForm({ ...form, ...emptySpecs, model: event.target.value })} placeholder="Clio" /></label>
            </> : <>
              <VehicleCatalogInput
                label={t("vehicles.brand")} placeholder={t("vehicles.searchBrand")} options={brands}
                value={form.brand} selected={selection.brand} invalidMessage={t("vehicles.catalogRequired")}
                onChange={(brand) => {
                  setSelection(emptySelection);
                  setForm((current) => ({ ...current, ...emptySpecs, brand, model: "" }));
                }}
                onSelect={(brand) => {
                  const brandChanged = brand !== selection.brand;
                  setSelection((current) => ({ brand, model: brandChanged ? "" : current.model }));
                  setForm((current) => brandChanged ? { ...current, ...emptySpecs, brand, model: "" } : current);
                }}
              />
              <VehicleCatalogInput
                label={t("vehicles.model")} placeholder={t(selection.brand ? "vehicles.searchModel" : "vehicles.chooseBrandFirst")}
                options={modelsByBrand[selection.brand] ?? []} disabled={!selection.brand}
                value={form.model} selected={selection.model} invalidMessage={t("vehicles.catalogRequired")}
                onChange={(model) => {
                  setSelection((current) => ({ ...current, model: "" }));
                  setForm((current) => ({ ...current, ...emptySpecs, model }));
                }}
                onSelect={(model) => {
                  setSelection((current) => ({ ...current, model }));
                  setForm((current) => model === selection.model ? current : { ...current, ...emptySpecs, model });
                }}
              />
            </>}
            <VehicleSpecFields key={manual ? "manual" : `${selection.brand}:${selection.model}`}
              brand={manual ? "" : selection.brand} model={manual ? "" : selection.model}
              values={form} onChange={changeSpec} manualVehicle={manual} />
            <label>{t("vehicles.mileage")}<input type="number" min="0" value={form.mileage} onChange={(event) => setForm({ ...form, mileage: event.target.value })} placeholder="182000" /></label>
            <div className="form-actions"><button type="button" className="ghost-button" onClick={() => setShowForm(false)}>{t("common.cancel")}</button><button className="primary-button" disabled={saving}>{saving ? t("common.saving") : t("vehicles.save")}</button></div>
          </form>
        </section>
      )}

      <section className="panel">
        <div className="list-toolbar">
          <div><span className="section-kicker">{t("vehicles.records", { count: vehicles.length })}</span><h3>{t("vehicles.inventory")}</h3></div>
          <label className="search-input"><Search size={17} /><input value={query} onChange={(event) => setQuery(event.target.value)} placeholder={t("vehicles.search")} /></label>
        </div>

        <div className="vehicle-grid">
          {filteredVehicles.map((vehicle) => {
            const serviceCount = orders.filter((order) => order.vehicle_id === vehicle.id).length;
            return (
              <article className="vehicle-card" key={vehicle.id}>
                <div className="vehicle-card-head"><span className="vehicle-icon"><CarFront size={24} /></span><span className="code-chip">{vehicle.anonymous_code}</span></div>
                <h3>{vehicle.brand} {vehicle.model}</h3>
                <p>{vehicle.model_year ?? t("vehicles.noYear")} · {vehicle.engine || t("vehicles.noEngine")}</p>
                <div className="vehicle-meta"><span><Gauge size={15} /> {formatNumber(vehicle.mileage, language)} km</span><span><Fuel size={15} /> {vehicle.fuel_type ? formatVehicleFuel(vehicle.fuel_type, t) : "—"}</span></div>
                <div className="vehicle-footer"><strong>{serviceCount}</strong><span>{t("vehicles.serviceRecord")}</span></div>
              </article>
            );
          })}
          {filteredVehicles.length === 0 && <div className="empty-state wide-empty"><CarFront size={30} /><p>{t("vehicles.noMatch")}</p></div>}
        </div>
      </section>
    </div>
  );
}
