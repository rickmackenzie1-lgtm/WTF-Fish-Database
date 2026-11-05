import csv
import os
import sqlite3
import time
import urllib.parse
import urllib.request
import json
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)

DB_PATH = DATA_DIR / "wtf_global_fish.db"
CSV_EXPORT_PATH = DATA_DIR / "global_fish_master_export.csv"
STATE_PATH = DATA_DIR / "harvest_state.json"

# Wipe any old database or state file so this is a 100% fresh clean build
if DB_PATH.exists():
    DB_PATH.unlink()
if CSV_EXPORT_PATH.exists():
    CSV_EXPORT_PATH.unlink()
if STATE_PATH.exists():
    STATE_PATH.unlink()
for extra in DATA_DIR.glob("*.db"):
    extra.unlink()

EXCLUDE_TERMS = (
    "minnow", "tetra", "guppy", "molly", "platy", "danio", "rasbora", "loach",
    "corydoras", "pleco", "betta", "killifish", "toothcarp", "pupfish", "darter",
    "shiner", "dace", "stonecat", "madtom", "stickleback", "pipefish", "seahorse",
    "blenny", "goby", "dragonet", "triplefin", "clingfish", "lanternfish",
    "lightfish", "hatchetfish", "bristlemouth", "snailfish", "eelpot", "cichlid",
    "gourami", "angelfish", "butterflyfish", "damselfish", "chromis", "anemonefish",
    "cardinalfish", "jawfish", "dottyback", "gramma", "cleaner wrasse", "pencilfish",
    "glassfish", "rainbowfish", "ricefish", "livebearer", "goldfish", "koi", "discus"
)

# Top global saltwater & freshwater angling families/genera search queries
ANGLING_QUERIES = [
    "Scombridae", "Istiophoridae", "Xiphiidae", "Coryphaenidae", "Carangidae",
    "Sparidae", "Lutjanidae", "Serranidae", "Sciaenidae", "Centropomidae",
    "Platycephalidae", "Sillaginidae", "Latidae", "Pomatomidae", "Rachycentridae",
    "Carcharhinidae", "Lamnidae", "Sphyrnidae", "Alopiidae", "Sphyraenidae",
    "Salmonidae", "Esocidae", "Centrarchidae", "Percidae", "Moronidae",
    "Percichthyidae", "Terapontidae", "glaucosoma", "Arripidae", "Latridae",
    "Cheilodactylidae", "Lethrinidae", "Haemulidae", "Nemipteridae", "Mullidae",
    "Labridae", "Scaridae", "Scorpaenidae", "Triglidae", "Gadidae",
    "Merlucciidae", "Pleuronectidae", "Paralichthyidae", "Bothidae", "Soleidae",
    "Mugilidae", "Chanidae", "Elopidae", "Megalopidae", "Albulidae",
    "Trichiuridae", "Gempylidae", "Bramidae", "Zeidae", "Kyphosidae",
    "Ephippidae", "Siganidae", "Balistidae", "Monacanthidae", "Ictaluridae",
    "Siluridae", "Clariidae", "Pimelodidae", "Ariidae", "Plotosidae",
    "Osteoglossidae", "Channidae", "Anguillidae", "Muraenidae", "Congridae"
]


def fetch_json(url):
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "WTF-Fish-App-Clean-Builder/2.0"}
    )
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception as e:
            if attempt == 2:
                print(f"Skipping URL after error: {e}")
                return None
            time.sleep(1.5)
    return None


def infer_water_type(family_or_query):
    fresh = {
        "Salmonidae", "Esocidae", "Centrarchidae", "Percidae", "Percichthyidae",
        "Terapontidae", "Ictaluridae", "Siluridae", "Clariidae", "Pimelodidae",
        "Osteoglossidae", "Channidae"
    }
    both = {
        "Centropomidae", "Latidae", "Moronidae", "Mugilidae", "Chanidae",
        "Elopidae", "Megalopidae", "Ariidae", "Plotosidae", "Anguillidae"
    }
    if family_or_query in fresh:
        return "Freshwater"
    if family_or_query in both:
        return "Saltwater / Estuarine / Freshwater"
    return "Saltwater"


def build_clean_database():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()

    c.execute("""
        CREATE TABLE fish_species_v2 (
            species_id INTEGER PRIMARY KEY,
            taxon_id INTEGER UNIQUE,
            common_name TEXT,
            scientific_name TEXT,
            species_aliases TEXT,
            family TEXT,
            water_type TEXT,
            habitat_zone TEXT,
            primary_image_url TEXT,
            wikipedia_url TEXT,
            observations_count INTEGER,
            sport_fighting_rating INTEGER,
            edibility_rating INTEGER
        )
    """)

    seen_taxon_ids = set()
    rows_to_insert = []
    target_max = 4500

    print("Starting clean angling-only harvest from iNaturalist...")
    for query in ANGLING_QUERIES:
        if len(rows_to_insert) >= target_max:
            break

        for page in (1, 2):
            params = urllib.parse.urlencode({
                "q": query,
                "rank": "species",
                "iconic_taxa": "Actinopterygii,Elasmobranchii",
                "per_page": 200,
                "page": page
            })
            url = f"https://api.inaturalist.org/v1/taxa?{params}"
            data = fetch_json(url)
            if not data or not data.get("results"):
                break

            for item in data["results"]:
                tid = item.get("id")
                if not tid or tid in seen_taxon_ids:
                    continue

                sci_name = (item.get("name") or "").strip()
                common_name = (item.get("preferred_common_name") or sci_name).strip()
                eng_name = (item.get("english_common_name") or "").strip()
                aliases = eng_name if eng_name and eng_name.lower() != common_name.lower() else ""

                combined_lower = f"{common_name} {sci_name} {aliases}".lower()
                if any(bad in combined_lower for bad in EXCLUDE_TERMS):
                    continue

                photo = item.get("default_photo") or {}
                img_url = photo.get("medium_url") or photo.get("url") or ""
                wiki_url = item.get("wikipedia_url") or ""
                obs_count = int(item.get("observations_count") or 0)

                seen_taxon_ids.add(tid)
                species_id = len(rows_to_insert) + 1
                water_type = infer_water_type(query)
                habitat = "Pelagic / Coastal / Reef" if "Saltwater" in water_type else "River / Lake / Impoundment"

                rows_to_insert.append((
                    species_id,
                    tid,
                    common_name.title(),
                    sci_name,
                    aliases,
                    query,
                    water_type,
                    habitat,
                    img_url,
                    wiki_url,
                    obs_count,
                    8,
                    8
                ))

                if len(rows_to_insert) >= target_max:
                    break

            if len(data["results"]) < 200:
                break
            time.sleep(0.35)

        print(f"After '{query}': {len(rows_to_insert)} clean angling species collected")

    c.executemany("""
        INSERT INTO fish_species_v2 (
            species_id, taxon_id, common_name, scientific_name, species_aliases,
            family, water_type, habitat_zone, primary_image_url, wikipedia_url,
            observations_count, sport_fighting_rating, edibility_rating
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, rows_to_insert)

    c.execute("CREATE INDEX idx_fish_common ON fish_species_v2(common_name)")
    c.execute("CREATE INDEX idx_fish_sci ON fish_species_v2(scientific_name)")
    c.execute("CREATE INDEX idx_fish_family ON fish_species_v2(family)")

    conn.commit()
    conn.isolation_level = None
    c.execute("VACUUM")
    conn.close()

    size_mb = round(os.path.getsize(DB_PATH) / (1024 * 1024), 2)
    print(f"SUCCESS: Built clean {DB_PATH.name} with {len(rows_to_insert)} angling species ({size_mb} MB)!")

    # Write clean CSV export
    col_headers = [
        "species_id", "taxon_id", "common_name", "scientific_name", "species_aliases",
        "family", "water_type", "habitat_zone", "primary_image_url", "wikipedia_url",
        "observations_count", "sport_fighting_rating", "edibility_rating"
    ]
    with open(CSV_EXPORT_PATH, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(col_headers)
        writer.writerows(rows_to_insert)

    print(f"SUCCESS: Exported {CSV_EXPORT_PATH.name}!")


if __name__ == "__main__":
    build_clean_database()
