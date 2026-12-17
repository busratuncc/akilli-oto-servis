import { FormEvent, useEffect, useMemo, useRef, useState } from "react";
import { Archive, ArchiveRestore, CarFront, Fuel, Gauge, Pencil, Plus, Search, Trash2 } from "lucide-react";
import { Link, useSearchParams } from "react-router-dom";

import { api, ApiError } from "../api";
import { VehicleCatalogInput } from "../components/VehicleCatalogInput";
import { VehicleSpecFields, type VehicleSpecValues } from "../components/VehicleSpecFields";
import catalog from "../data/vehicleCatalog.json";
import { formatVehicleFuel } from "../vehicleSpecs";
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
  canDelete: boolean;
  vehicles: Vehicle[];
  orders: WorkOrder[];
  onChanged: () => Promise<void>;
  notify: (message: string) => void;
  reportError: (message: string) => void;
};

export function VehiclesPage({ canManage, canDelete, vehicles, orders, onChanged, notify, reportError }: Props) {
  const { language, t } = useI18n();
  const [searchParams, setSearchParams] = useSearchParams();
  const [form, setForm] = useState(emptyVehicle);
  const [selection, setSelection] = useState(emptySelection);
  const [manual, setManual] = useState(false);
  const [query, setQuery] = useState("");
  const [showForm, setShowForm] = useState(vehicles.length === 0);
  const [saving, setSaving] = useState(false);
  const archivedOnly = searchParams.get("view") === "archive";
  const [pending, setPending] = useState<{ id: string; action: "delete" | "archive" } | null>(null);
  const [changing, setChanging] = useState(false);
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

  function changeVehicleList(archived: boolean) {
    setSearchParams(archived ? { view: "archive" } : {}, { replace: true });
    setPending(null);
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
    return vehicles.filter((vehicle) => Boolean(vehicle.archived_at) === archivedOnly && (
      !normalized || [vehicle.anonymous_code, vehicle.brand, vehicle.model, vehicle.engine]
        .filter(Boolean)
        .some((value) => value != null && vehicleSearchKey(value).includes(normalized))
    ));
  }, [archivedOnly, query, vehicles]);
  const archivedCount = vehicles.filter((vehicle) => vehicle.archived_at).length;

  async function applyVehicleAction(vehicle: Vehicle, action: "delete" | "archive" | "restore") {
    setChanging(true);
    try {
      if (action === "delete") await api.deleteVehicle(vehicle.id);
      else await api.setVehicleArchived(vehicle.id, action === "archive");
      if (editing?.id === vehicle.id && action !== "restore") closeForm();
      setPending(null);
      await onChanged();
      notify(t(`vehicles.${action}Done`));
    } catch (error) {
      if (error instanceof ApiError && (error.status === 404 || error.status === 409)) {
        setPending(null);
        await onChanged();
      }
      reportError(error instanceof Error ? error.message : t("vehicles.actionError"));
    } finally {
      setChanging(false);
    }
  }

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
        changeVehicleList(false);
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
        {canManage && <button className="primary-button" disabled={saving || changing} onClick={() => {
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
            <fieldset className="clean-fieldset form-grid" disabled={saving || changing}>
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
          <div><h3>{t(archivedOnly ? "vehicles.archivedList" : "vehicles.inventory")}</h3></div>
          <label className="search-input"><Search size={17} /><input value={query} onChange={(event) => setQuery(event.target.value)} placeholder={t("vehicles.search")} /></label>
        </div>
        <div className="vehicle-list-filters" role="group" aria-label={t("vehicles.statusFilter")}>
          <button type="button" className="ghost-button" aria-pressed={!archivedOnly} disabled={changing} onClick={() => changeVehicleList(false)}>{t("vehicles.activeList")} · {vehicles.length - archivedCount}</button>
          <button type="button" className="ghost-button" aria-pressed={archivedOnly} disabled={changing} onClick={() => changeVehicleList(true)}>{t("vehicles.archivedList")} · {archivedCount}</button>
        </div>

        <div className="vehicle-grid">
          {filteredVehicles.map((vehicle) => {
            const serviceCount = orders.filter((order) => order.vehicle_id === vehicle.id).length;
            const confirming = pending?.id === vehicle.id ? pending.action : null;
            return (
              <article className="vehicle-card vehicle-card-linked" key={vehicle.id}>
                <div className="vehicle-card-head"><span className="vehicle-icon"><CarFront size={24} /></span><span className="code-chip">{vehicle.anonymous_code}</span></div>
                <h3><Link className="vehicle-card-history" to={`/vehicles/${vehicle.id}${vehicle.archived_at ? "?from=archive" : ""}`}>{vehicle.brand} {vehicle.model}</Link></h3>
                <p>{vehicle.model_year ?? t("vehicles.noYear")} · {vehicle.engine || t("vehicles.noEngine")}</p>
                <div className="vehicle-meta"><span><Gauge size={15} /> {formatNumber(vehicle.mileage, language)} km</span><span><Fuel size={15} /> {vehicle.fuel_type ? formatVehicleFuel(vehicle.fuel_type, t) : "—"}</span></div>
                <div className="vehicle-footer">
                  <strong>{serviceCount}</strong><span>{t("vehicles.serviceRecord")}</span>
                </div>
                {canManage && <div className="vehicle-card-actions">
                  <button type="button" className="ghost-button" disabled={saving || changing} onClick={() => { setPending(null); editVehicle(vehicle); }}><Pencil size={15} /> {t("vehicles.edit")}</button>
                  {vehicle.archived_at ? <button type="button" className="ghost-button" disabled={saving || changing} onClick={() => void applyVehicleAction(vehicle, "restore")}><ArchiveRestore size={15} /> {t("vehicles.restore")}</button>
                    : vehicle.has_history && <button type="button" className="ghost-button" disabled={saving || changing} onClick={() => setPending({ id: vehicle.id, action: "archive" })}><Archive size={15} /> {t("vehicles.archive")}</button>}
                  {canDelete && !vehicle.has_history && <button type="button" className="ghost-button vehicle-delete-button" disabled={saving || changing} onClick={() => setPending({ id: vehicle.id, action: "delete" })}><Trash2 size={15} /> {t("vehicles.delete")}</button>}
                </div>}
                {confirming && <div className="vehicle-action-confirm" aria-live="polite">
                  <p>{t(`vehicles.${confirming}Prompt`, { code: vehicle.anonymous_code })}</p>
                  <div className="vehicle-card-actions">
                    <button type="button" className="ghost-button" disabled={changing} onClick={() => setPending(null)}>{t("common.cancel")}</button>
                    <button type="button" className={confirming === "delete" ? "ghost-button vehicle-delete-button" : "secondary-button"} disabled={changing || saving} onClick={() => void applyVehicleAction(vehicle, confirming)}>
                      {t(changing ? "common.saving" : `vehicles.${confirming}Confirm`)}
                    </button>
                  </div>
                </div>}
              </article>
            );
          })}
          {filteredVehicles.length === 0 && <div className="empty-state wide-empty"><CarFront size={30} /><p>{t(archivedOnly && !query && !archivedCount ? "vehicles.archiveEmpty" : "vehicles.noMatch")}</p></div>}
        </div>
      </section>
    </div>
  );
}
