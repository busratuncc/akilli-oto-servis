"""Build the offline make/model catalogue from a pinned VehiclesDB snapshot."""

import json
import unicodedata
from pathlib import Path
from urllib.request import urlopen


REVISION = "3014ec614bb8b3dc4f2937558c9cbff5044bdd5a"
SOURCE = f"https://raw.githubusercontent.com/vehiclesdb/vehiclesdb/{REVISION}/"
OUTPUT = Path(__file__).resolve().parents[1] / "frontend/src/data/vehicleCatalog.json"
NAME_ALIASES = {
    "citroen": "Citroën", "ds": "DS Automobiles", "dsautomobiles": "DS Automobiles",
    "mercedes": "Mercedes-Benz", "mercedesbenz": "Mercedes-Benz", "skoda": "Škoda",
    "ssangyong": "SsangYong", "tofas": "Tofaş", "vw": "Volkswagen",
}
TURKEY_MODELS = {
    "Anadol": ["A1", "A2", "A4 STC-16", "A5 SV-1600", "A6 Böcek", "A8", "P2 Otosan 500"],
    "BYD": ["Atto 3", "Atto 2", "Dolphin", "Han", "Seal", "Seal U", "Seal U DM-i", "Sealion 7", "Tang"],
    "Chery": ["Alia", "Chance", "Kimo", "Omoda 5", "Tiggo", "Tiggo 7 Pro", "Tiggo 7 Pro Max", "Tiggo 8 Pro", "Tiggo 8 Pro Max"],
    "Dacia": ["Dokker", "Duster", "Jogger", "Lodgy", "Logan", "Pick-Up", "Sandero", "Sandero Stepway", "Solenza", "Spring"],
    "Fiat": ["Albea", "Doblo", "Ducato", "Egea", "Egea Cross", "Fiorino", "Linea", "Marea", "Palio", "Pratico", "Siena", "Ulysse", "Uno"],
    "Ford": ["Courier", "Escort", "Fiesta", "Focus", "Fusion", "Ranger", "Tourneo Connect", "Tourneo Courier", "Tourneo Custom", "Transit", "Transit Connect", "Transit Courier", "Transit Custom"],
    "Hyundai": ["Accent", "Accent Blue", "Accent Era", "Getz", "H-1", "Starex", "i10", "i20", "i20 Active", "i30", "Bayon", "Kona"],
    "Karsan": ["J9", "J10", "Jest", "e-JEST", "Atak", "e-ATAK"],
    "Kia": ["Besta", "Bongo", "Ceed", "Cerato", "K2500", "Picanto", "Pride", "Rio", "Sephia", "Shuma", "Sportage", "Stonic"],
    "Proton": ["Gen-2", "Persona", "Saga", "Waja", "Wira"],
    "Renault": ["9", "11", "12", "19", "21", "Broadway", "Clio", "Express", "Fluence", "Grand Kangoo", "Kangoo", "Master", "Mégane", "Mégane Sedan", "Symbol", "Toros", "Trafic"],
    "Suzuki": ["Carry", "Jimny", "Maruti", "Samurai", "Swift", "Vitara"],
    "Tofaş": ["Doğan", "Kartal", "Murat 124", "Murat 131", "Serçe", "Şahin"],
    "Togg": ["T10F", "T10X"],
}


def key(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value.casefold().replace("ı", "i"))
    return "".join(char for char in decomposed if char.isalnum())


def download(path: str):
    with urlopen(SOURCE + path, timeout=60) as response:
        return json.load(response)


def main() -> None:
    groups: dict[str, dict[str, str]] = {}

    def add(make: str, model: str) -> None:
        if make.strip() and model.strip() and max(len(make), len(model)) <= 80:
            groups.setdefault(make, {}).setdefault(key(model), model)

    for make, models in TURKEY_MODELS.items():
        for model in models:
            add(make, model)

    for kind in ("car", "van"):
        makes = {
            item["id"]: NAME_ALIASES.get(key(item["name"]), item["name"])
            for item in download(f"catalog/{kind}/makes.json")
        }
        for model in download(f"catalog/{kind}/models.json"):
            add(makes[model["make_id"]], model["name"])

    catalog = {make: sorted(models.values(), key=key) for make, models in sorted(groups.items(), key=lambda item: key(item[0]))}
    entries = [f"  {json.dumps(make, ensure_ascii=False)}: {json.dumps(models, ensure_ascii=False)}" for make, models in catalog.items()]
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text("{\n" + ",\n".join(entries) + "\n}\n", encoding="utf-8", newline="\n")
    print(f"{len(catalog)} makes, {sum(len(models) for models in catalog.values())} make/model pairs")


if __name__ == "__main__":
    main()
