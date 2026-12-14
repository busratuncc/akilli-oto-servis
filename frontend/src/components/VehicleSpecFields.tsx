import { useEffect, useState } from "react";

import { getVehicleVariants, vehicleSpecOptions } from "../vehicleSpecs";
import { useI18n } from "../i18n";
import { vehicleSearchKey } from "../utils";
import { VehicleCatalogInput } from "./VehicleCatalogInput";

export type VehicleSpecValues = { model_year: string; engine: string; fuel_type: string };
type SpecField = keyof VehicleSpecValues;

const fuelLabels: Record<string, string> = {
  Gasoline: "vehicles.fuelGasoline",
  Diesel: "vehicles.fuelDiesel",
  LPG: "vehicles.fuelLpg",
  Electric: "vehicles.fuelElectric",
  Hybrid: "vehicles.fuelHybrid",
  "Mild Hybrid": "vehicles.fuelMildHybrid",
  "Plug-in Hybrid": "vehicles.fuelPluginHybrid",
  CNG: "vehicles.fuelCng",
  LNG: "vehicles.fuelLng",
  Hydrogen: "vehicles.fuelHydrogen",
  Ethanol: "vehicles.fuelEthanol",
};

export function VehicleSpecFields({ brand, model, values, onChange, manualVehicle }: {
  brand: string;
  model: string;
  values: VehicleSpecValues;
  onChange: (field: SpecField, value: string) => void;
  manualVehicle: boolean;
}) {
  const { t } = useI18n();
  const [data, setData] = useState<Awaited<ReturnType<typeof getVehicleVariants>> | null>(null);
  const [manual, setManual] = useState<Partial<Record<SpecField, boolean>>>({});
  const hasModel = Boolean(brand && model);

  useEffect(() => {
    if (!brand || !model) return;
    let active = true;
    void getVehicleVariants(brand, model)
      .then((variants) => { if (active) setData(variants); })
      .catch(() => { if (active) setData([]); });
    return () => { active = false; };
  }, [brand, model]);

  const suggestions = vehicleSpecOptions(data ?? [], values.model_year, values.engine);
  const fields = [
    { key: "model_year", label: t("vehicles.year"), placeholder: "2018", options: suggestions.years, max: 4 },
    { key: "engine", label: t("vehicles.engine"), placeholder: "1.5 dCi", options: suggestions.engines, max: 120 },
    { key: "fuel_type", label: t("vehicles.fuel"), placeholder: t("vehicles.fuelExample"), options: suggestions.fuels, max: 40 },
  ] as const;

  return <>
    {fields.map(({ key, label, placeholder, options, max }) => {
      const isManual = !hasModel || manual[key] || options.length === 0;
      const optionLabel = key === "fuel_type" ? (fuel: string) => fuelLabels[fuel] ? t(fuelLabels[fuel]) : fuel : undefined;
      const disabled = !hasModel && !manualVehicle;
      return <div className="vehicle-spec-field" key={key}>
        {isManual ? <label>{label}<input
          type={key === "model_year" ? "number" : "text"}
          min={key === "model_year" ? 1950 : undefined} max={key === "model_year" ? 2100 : undefined}
          maxLength={max} value={values[key]} disabled={disabled}
          placeholder={disabled ? t("vehicles.chooseModelFirst") : placeholder}
          onChange={(event) => onChange(key, event.target.value)}
        /></label> : <VehicleCatalogInput
          label={label} placeholder={t("vehicles.specSearch")} options={options} value={values[key]}
          inputMode={key === "model_year" ? "numeric" : undefined}
          maxLength={max} optionLabel={optionLabel}
          onChange={(value) => onChange(key, value)}
          onSelect={(value) => onChange(key, value)}
        />}
        {hasModel && options.length > 0 && <button type="button" className="vehicle-spec-mode" onClick={() => {
          if (manual[key] && values[key]) {
            const matching = options.find((option) => vehicleSearchKey(option) === vehicleSearchKey(values[key]));
            if (matching) onChange(key, matching);
          }
          setManual((current) => ({ ...current, [key]: !current[key] }));
        }}>{t(manual[key] ? "vehicles.catalogBack" : "vehicles.specManual")}</button>}
      </div>;
    })}
  </>;
}

export function formatVehicleFuel(fuel: string, translate: ReturnType<typeof useI18n>["t"]) {
  return fuelLabels[fuel] ? translate(fuelLabels[fuel]) : fuel;
}
