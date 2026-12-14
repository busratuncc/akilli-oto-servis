"""Generate year, engine and fuel suggestions from a pinned open dataset."""

import csv
import io
import json
import re
from collections import defaultdict
from pathlib import Path
from runpy import run_path
from urllib.request import urlopen


CATALOG_SCRIPT = Path(__file__).with_name("update-vehicle-catalog.py")
catalog_config = run_path(str(CATALOG_SCRIPT))
key = catalog_config["key"]

REVISION = "ad1d97654d7ac50b393bfeafad3b8b21f5f15657"
SNAPSHOT_YEAR = 2026
SOURCE = f"https://raw.githubusercontent.com/gor3a/vehicle-makes-models/{REVISION}/data/csv/engines.csv"
CATALOG = catalog_config["OUTPUT"]
SHARD_COUNT = 4
FUEL_ALIASES = {
    "Gasoline": "Gasoline", "Petrol": "Gasoline", "Regular Gasoline": "Gasoline", "Premium Gasoline": "Gasoline",
    "Diesel": "Diesel", "Electric": "Electric", "Lpg": "LPG", "Liquefied Petroleum Gas (LPG)": "LPG",
    "Hybrid": "Hybrid", "Hybrid Gasoline": "Hybrid", "Hybrid Diesel": "Hybrid",
    "Mild Hybrid": "Mild Hybrid", "Mild Hybrid Diesel": "Mild Hybrid", "Plug-in Hybrid": "Plug-in Hybrid",
    "Natural Gas": "CNG", "Ng-biomethane": "CNG", "Gnl": "LNG", "Hydrogen Fuel Cell": "Hydrogen", "Ethanol": "Ethanol",
}
# This shows documented options for selected years or generation periods.
# Missing versions can be entered manually.
TURKEY_SPECS = {
    ("Fiat", "Egea"): [
        (2016, 2024, "1.3 MultiJet II 95 HP", "Diesel"),
        (2016, 2025, "1.4 FIRE 95 HP", "Gasoline"),
        (2016, 2020, "1.6 E-Torq 110 HP", "Gasoline"),
        (2016, 2020, "1.6 MultiJet II 120 HP", "Diesel"),
        (2024, 2024, "1.5 T4 Hybrid 130 HP", "Hybrid"),
        (2021, 2026, "1.6 MultiJet II 130 HP", "Diesel"),
    ],
    ("Fiat", "Egea Cross"): [
        (2021, 2025, "1.4 FIRE 95 HP", "Gasoline"),
        (2024, 2024, "1.5 T4 Hybrid 130 HP", "Hybrid"),
        (2021, 2026, "1.6 MultiJet II 130 HP", "Diesel"),
    ],
    ("Ford", "Transit Courier"): [
        (2024, 2024, "1.0 EcoBoost 100 PS", "Gasoline"),
        (2024, 2024, "1.5 EcoBlue 100 PS", "Diesel"),
    ],
    ("Renault", "Clio"): [
        (2012, 2020, "1.5 dCi", "Diesel"),
        (2019, 2023, "1.0 SCe", "Gasoline"),
        (2019, 2025, "1.0 TCe", "Gasoline"),
        (2019, 2023, "1.5 Blue dCi", "Diesel"),
        (2023, 2025, "1.0 TCe ECO-G", "LPG"),
        (2023, 2025, "1.6 E-Tech Hybrid", "Hybrid"),
    ],
    ("Tofaş", "Şahin"): [
        (1988, 2002, "1.4", "Gasoline"),
        (1988, 2002, "1.6", "Gasoline"),
    ],
    ("Tofaş", "Doğan"): [(1988, 2002, "1.6", "Gasoline")],
    ("Tofaş", "Kartal"): [(1988, 2002, "1.6", "Gasoline")],
    ("Togg", "T10F"): [(2025, 2026, "160 kW RWD", "Electric"), (2026, 2026, "320 kW 4More", "Electric")],
    ("Togg", "T10X"): [(2023, 2026, "160 kW RWD", "Electric"), (2026, 2026, "320 kW 4More", "Electric")],
    ("Toyota", "Corolla"): [(2026, 2026, "1.5", "Gasoline"), (2026, 2026, "1.8 Hybrid 140", "Hybrid")],
}


def engine_name(label: str) -> str:
    label = re.sub(r"\b\d+(?:MT|AT|DCT|AMT|CVT)\b|\b(?:CVT|eCVT|FWD|RWD|AWD|4WD|2WD)\b", "", label, flags=re.IGNORECASE)
    label = re.sub(r"(?<=\d)L\b", "", label, flags=re.IGNORECASE)
    return " ".join(label.split())


def main() -> None:
    catalog = json.loads(CATALOG.read_text(encoding="utf-8"))
    allowed = {key(make): {key(model) for model in models} for make, models in catalog.items()}
    entries: dict[tuple[str, str], dict[tuple[str, str], set[int]]] = defaultdict(lambda: defaultdict(set))

    def add(make: str, model: str, first: int, last: int, engine: str, fuel: str) -> None:
        if model in allowed.get(make, ()) and first <= last and len(engine) <= 120:
            entries[make, model][engine, fuel].update(range(max(first, 1950), min(last, SNAPSHOT_YEAR) + 1))

    with urlopen(SOURCE, timeout=60) as response:
        for row in csv.DictReader(io.TextIOWrapper(response, encoding="utf-8")):
            if not row["gen_year_start"].isdigit():
                continue
            first = int(row["gen_year_start"])
            last = int(row["gen_year_end"] or SNAPSHOT_YEAR)
            make = key(catalog_config["NAME_ALIASES"].get(key(row["make"]), row["make"]))
            model = key(row["model"])
            # Use the documented Turkish configurations for Togg. Egea and Egea Cross
            # also have their own entries and do not inherit foreign-market Tipo engines.
            if make == "togg" or (make == "fiat" and model in {"egea", "egeacross"}):
                continue
            engine = engine_name(row["engine_label"])
            fuel = FUEL_ALIASES.get(row["fuel_type"], "")
            add(make, model, first, last, engine, fuel)
            if make == "renault" and model == "cliosymbolthalia":
                add(make, "symbol", first, last, engine, fuel)

    for (make, model), variants in TURKEY_SPECS.items():
        for first, last, engine, fuel in variants:
            add(key(make), key(model), first, last, engine, fuel)

    # Store contiguous ranges to keep the browser download small.
    grouped: dict[str, dict[str, list[list]]] = defaultdict(dict)
    for (make, model), variants in sorted(entries.items()):
        rows = []
        for (engine, fuel), years in sorted(variants.items(), key=lambda item: (key(item[0][0]), item[0])):
            if not years:
                continue
            start = end = min(years)
            for year in sorted(years - {start}):
                if year != end + 1:
                    rows.append([start, end, engine, fuel])
                    start = year
                end = year
            rows.append([start, end, engine, fuel])
        if rows:
            grouped[make][model] = rows

    shards = [[] for _ in range(SHARD_COUNT)]
    for make, models in grouped.items():
        line = f"  {json.dumps(make)}: {json.dumps(models, ensure_ascii=False, separators=(',', ':'))}"
        shards[ord(make[0]) % SHARD_COUNT].append(line)
    for index, lines in enumerate(shards):
        output = CATALOG.with_name(f"vehicleSpecs{index}.json")
        output.write_text("{\n" + ",\n".join(lines) + "\n}\n", encoding="utf-8", newline="\n")
    print(f"{len(grouped)} makes, {sum(map(len, grouped.values()))} models with technical suggestions")


if __name__ == "__main__":
    main()
