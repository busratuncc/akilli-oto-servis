import { vehicleSearchKey } from "./utils";

type Variant = readonly [firstYear: number, lastYear: number, engine: string, fuel: string];
type SpecCatalog = Readonly<Record<string, Readonly<Record<string, readonly Variant[]>>>>;
const noVariants: readonly Variant[] = [];
const specShards = [
  () => import("./data/vehicleSpecs0.json"),
  () => import("./data/vehicleSpecs1.json"),
  () => import("./data/vehicleSpecs2.json"),
  () => import("./data/vehicleSpecs3.json"),
];

export async function getVehicleVariants(brand: string, model: string): Promise<readonly Variant[]> {
  const make = vehicleSearchKey(brand);
  if (!make) return noVariants;
  const shard = make.codePointAt(0)! % specShards.length;
  const { default: data } = await specShards[shard]();
  const catalog = data as unknown as SpecCatalog;
  return catalog[make]?.[vehicleSearchKey(model)] ?? noVariants;
}

export function vehicleSpecOptions(variants: readonly Variant[], year: string, engine: string) {
  const selectedYear = Number(year);
  const engineKey = vehicleSearchKey(engine);
  const years = new Set<number>();
  const engines = new Set<string>();
  const fuels = new Set<string>();
  for (const [first, last, option, fuel] of variants) {
    for (let candidate = first; candidate <= last; candidate++) years.add(candidate);
    if (!year || (first <= selectedYear && selectedYear <= last)) {
      if (option) engines.add(option);
      if (fuel && (!engineKey || vehicleSearchKey(option) === engineKey)) fuels.add(fuel);
    }
  }
  return {
    years: [...years].sort((a, b) => b - a).map(String),
    engines: [...engines],
    fuels: [...fuels],
  };
}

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

export function formatVehicleFuel(fuel: string, translate: (key: string) => string) {
  return fuelLabels[fuel] ? translate(fuelLabels[fuel]) : fuel;
}
