import { FormEvent, useEffect, useMemo, useRef, useState } from "react";
import { CarFront, Fuel, Gauge, Pencil, Plus, Search } from "lucide-react";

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

function catalogSelection(brandName: string, modelName: string) {
  const brand = brands.find((option) => vehicleSearchKey(option) === vehicleSearchKey(brandName)) ?? "";
  const model = modelsByBrand[brand]?.find((option) => vehicleSearchKey(option) === vehicleSearchKey(modelName)) ?? "";
  return { brand, model };
}

function vehicleDraft(vehicle: Vehicle) {
  return {
    anonymous_code: vehicle.anonymous_code,
    brand: vehicle.brand,
    model: vehicle.model,
    model_year: vehicle.model_year?.toString() ?? "",
    engine: vehicle.engine ?? "",
    fuel_type: vehicle.fuel_type ?? "",
    mileage: vehicle.mileage?.toString() ?? "",
  };
}

type Props = {
  canManage: boolean;
  vehicles: Vehicle[];
  orders: WorkOrder[];
  onChanged: () => Promise<void>;
  notify: (message: string) => void;
  reportError: (message: string) => void;
};

export function VehiclesPage({ canManage, vehicles, orders, onChanged, notify, reportError }: Props) {
  const { language, t } = useI18n();
  const [form, setForm] = useState(emptyVehicle);
  const [selection, setSelection] = useState(emptySelection);
  const [manual, setManual] = useState(false);
  const [query, setQuery] = useState("");
  const [showForm, setShowForm] = useState(vehicles.length === 0);
  const [saving, setSaving] = useState(false);
  const [editing, setEditing] = useState<Vehicle | null>(null);
  const formHeading = useRef<HTMLHeadingElement>(null);
  const selectedBrand = vehicleSearchKey(form.brand) === vehicleSearchKey(selection.brand) ? selection.brand : "";
  const selectedModel = selectedBrand && vehicleSearchKey(form.model) === vehicleSearchKey(selection.model)
    ? selection.model : "";

  function focusForm() {
    formHeading.current?.focus();
    formHeading.current?.scrollIntoView({ block: "start" });
  }

  useEffect(() => {
    if (editing && showForm) focusForm();
  }, [editing, showForm]);

  function editVehicle(vehicle: Vehicle) {
    if (editing?.id === vehicle.id && showForm) {
      focusForm();
      return;
    }
    const match = catalogSelection(vehicle.brand, vehicle.model);
    setForm(vehicleDraft(vehicle));
    setSelection(match);
    setManual(!match.brand || !match.model);
    setEditing(vehicle);
    setShowForm(true);
  }

  function closeForm() {
    setForm(emptyVehicle);
    setSelection(emptySelection);
    setManual(false);
    setEditing(null);
    setShowForm(false);
  }

  function toggleManual() {
    if (manual) {
      setSelection(catalogSelection(form.brand, form.model));
    } else if (selection.brand && !selectedBrand) {
      setForm((current) => ({ ...current, ...emptySpecs, model: "" }));
      setSelection(emptySelection);
    } else if (selection.model && !selectedModel) {
      setForm((current) => ({ ...current, ...emptySpecs }));
    }
    setManual(!manual);
  }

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
    const brand = form.brand.trim();
    const model = form.model.trim();
    if (!brand || !model || (!manual && (!selectedBrand || !selectedModel))) {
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
      const details = {
        brand,
        model,
        model_year: year ? Number(year) : null,
        engine: form.engine.trim() || null,
        fuel_type: form.fuel_type.trim() || null,
        mileage: form.mileage ? Number(form.mileage) : null,
      };
      if (editing) {
        const original = vehicleDraft(editing);
        const changes = Object.fromEntries(
          (Object.keys(details) as (keyof typeof details)[])
            .filter((field) => form[field] !== original[field])
            .map((field) => [field, details[field]]),
        );
        if (Object.keys(changes).length) await api.updateVehicle(editing.id, changes);
      } else {
        await api.createVehicle({ anonymous_code: form.anonymous_code, ...details });
      }
      closeForm();
      notify(t(editing ? "vehicles.updated" : "vehicles.saved"));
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
        {canManage && <button className="primary-button" disabled={saving} onClick={() => {
          if (showForm && !editing) closeForm();
          else {
            closeForm();
            setShowForm(true);
          }
        }}><Plus size={18} /> {t("vehicles.add")}</button>}
      </section>

      {canManage && showForm && (
        <section className="panel form-panel">
          <div className="panel-heading"><div><span className="section-kicker">{editing?.anonymous_code ?? t("vehicles.new")}</span><h3 ref={formHeading} className="vehicle-form-heading" tabIndex={-1}>{t(editing ? "vehicles.editTitle" : "vehicles.info")}</h3></div></div>
          <form onSubmit={submit} aria-busy={saving}>
            <fieldset className="clean-fieldset form-grid" disabled={saving}>
            <div className="vehicle-catalog-actions span-2">
              <button type="button" className="ghost-button" onClick={toggleManual}>{t(manual ? "vehicles.catalogBack" : "vehicles.enterManually")}</button>
              <a href="https://vehiclesdb.com" target="_blank" rel="noreferrer">{t("vehicles.catalogSource")}</a>
              <a href="https://github.com/gor3a/vehicle-makes-models" target="_blank" rel="noreferrer">{t("vehicles.specSource")}</a>
            </div>
            <label>{t("vehicles.code")}<input required minLength={3} maxLength={32} readOnly={Boolean(editing)} value={form.anonymous_code} onChange={(event) => setForm({ ...form, anonymous_code: event.target.value.toUpperCase() })} placeholder="ARAC-001" /></label>
            {manual ? <>
              <label>{t("vehicles.brand")}<input required maxLength={80} value={form.brand} onChange={(event) => setForm({ ...form, ...emptySpecs, brand: event.target.value })} placeholder="Renault" /></label>
              <label>{t("vehicles.model")}<input required maxLength={80} value={form.model} onChange={(event) => setForm({ ...form, ...emptySpecs, model: event.target.value })} placeholder="Clio" /></label>
            </> : <>
              <VehicleCatalogInput
                label={t("vehicles.brand")} placeholder={t("vehicles.searchBrand")} options={brands}
                value={form.brand} selected={selectedBrand} invalidMessage={t("vehicles.catalogRequired")}
                onChange={(brand) => setForm((current) => ({ ...current, brand }))}
                onSelect={(brand) => {
                  const brandChanged = brand !== selection.brand;
                  setSelection((current) => ({ brand, model: brandChanged ? "" : current.model }));
                  setForm((current) => brandChanged ? { ...current, ...emptySpecs, brand, model: "" } : { ...current, brand });
                }}
              />
              <VehicleCatalogInput
                label={t("vehicles.model")} placeholder={t(selectedBrand ? "vehicles.searchModel" : "vehicles.chooseBrandFirst")}
                options={modelsByBrand[selectedBrand] ?? []} disabled={!selectedBrand}
                value={selectedBrand ? form.model : ""} selected={selectedModel} invalidMessage={t("vehicles.catalogRequired")}
                onChange={(model) => setForm((current) => ({ ...current, model }))}
                onSelect={(model) => {
                  setSelection((current) => ({ ...current, model }));
                  setForm((current) => model === selection.model ? { ...current, model } : { ...current, ...emptySpecs, model });
                }}
              />
            </>}
            <VehicleSpecFields key={manual ? "manual" : `${selectedBrand}:${selectedModel}`}
              brand={manual ? "" : selectedBrand} model={manual ? "" : selectedModel}
              values={form} onChange={changeSpec} manualVehicle={manual} />
            <label>{t("vehicles.mileage")}<input type="number" min="0" max="5000000" value={form.mileage} onChange={(event) => setForm({ ...form, mileage: event.target.value })} placeholder="182000" /></label>
            <div className="form-actions"><button type="button" className="ghost-button" onClick={closeForm}>{t("common.cancel")}</button><button className="primary-button">{t(saving ? "common.saving" : editing ? "vehicles.saveChanges" : "vehicles.save")}</button></div>
            </fieldset>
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
                <div className="vehicle-footer">
                  <strong>{serviceCount}</strong><span>{t("vehicles.serviceRecord")}</span>
                  {canManage && <button type="button" className="ghost-button vehicle-edit-button" disabled={saving} onClick={() => editVehicle(vehicle)}><Pencil size={15} /> {t("vehicles.edit")}</button>}
                </div>
              </article>
            );
          })}
          {filteredVehicles.length === 0 && <div className="empty-state wide-empty"><CarFront size={30} /><p>{t("vehicles.noMatch")}</p></div>}
        </div>
      </section>
    </div>
  );
}
