import csv
import json
import sqlite3
import time
import urllib.parse
import urllib.request
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
CSV_SEED_PATH = BASE_DIR / "data" / "global_fish_species.csv"
CSV_EXPORT_PATH = BASE_DIR / "data" / "global_fish_master_export.csv"
DB_PATH = BASE_DIR / "data" / "wtf_global_fish.db"
STATE_PATH = BASE_DIR / "data" / "harvest_state.json"

HEADERS = {"User-Agent": "WTF-WhatsThatFish-GlobalHarvester/2.0 (https://openwatertrolling.com.au)"}

TAXON_GROUPS = [
    ("47178", "Actinopterygii (Bony Fish)"),
    ("47273", "Elasmobranchii (Sharks & Rays)")
]

def fetch_json(url, timeout=15):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))

def enrich_with_wiki_and_gbif(sci_name):
    description = ""
    habitat_notes = ""
    environment = "Saltwater / Freshwater / Brackish"
    gbif_key = ""
    wiki_image = ""

    try:
        slug = urllib.parse.quote(sci_name.replace(" ", "_"))
        w_data = fetch_json(f"https://en.wikipedia.org/api/rest_v1/page/summary/{slug}", timeout=8)
        description = w_data.get("extract", "")[:1000]
        wiki_image = (w_data.get("thumbnail") or {}).get("source", "")
        low_desc = description.lower()
        envs = []
        if any(k in low_desc for k in ["marine", "ocean", "saltwater", "reef", "pelagic", "coastal", "sea"]):
            envs.append("Saltwater")
        if any(k in low_desc for k in ["freshwater", "river", "lake", "stream", "creek", "basin"]):
            envs.append("Freshwater")
        if any(k in low_desc for k in ["brackish", "estuar", "mangrove", "lagoon"]):
            envs.append("Brackish")
        if envs:
            environment = " / ".join(envs)

        zones = []
        for z in ["pelagic", "reef-associated", "demersal", "benthic", "coastal", "offshore", "estuarine", "deep-water", "tropical", "temperate", "subtropical"]:
            if z in low_desc:
                zones.append(z.title())
        if zones:
            habitat_notes = ", ".join(zones)
    except Exception:
        pass

    try:
        q = urllib.parse.quote(sci_name)
        g_data = fetch_json(f"https://api.gbif.org/v1/species/match?name={q}&kingdom=Animalia", timeout=8)
        gbif_key = str(g_data.get("usageKey", ""))
        family = g_data.get("family", "")
        order_name = g_data.get("order", "")
        genus = g_data.get("genus", "")
        return description, habitat_notes, environment, gbif_key, family, order_name, genus, wiki_image
    except Exception:
        return description, habitat_notes, environment, gbif_key, "", "", "", wiki_image

def init_database():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS fish_species_v2 (
            species_id TEXT PRIMARY KEY,
            common_name TEXT NOT NULL,
            scientific_name TEXT UNIQUE NOT NULL,
            taxonomic_group TEXT,
            order_name TEXT,
            family TEXT,
            genus TEXT,
            region TEXT,
            environment TEXT,
            habitat_zone TEXT,
            biological_description TEXT,
            conservation_status TEXT,
            observations_count INTEGER DEFAULT 0,
            min_legal_size_cm REAL DEFAULT 0,
            bag_limit INTEGER DEFAULT 0,
            eating_quality INTEGER DEFAULT 3,
            image_filename TEXT,
            image_source_url TEXT,
            image_highres_url TEXT,
            wikipedia_url TEXT,
            inaturalist_id INTEGER,
            gbif_usage_key TEXT
        )
    """)
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_v2_common_name ON fish_species_v2(common_name)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_v2_scientific_name ON fish_species_v2(scientific_name)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_v2_family ON fish_species_v2(family)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_v2_environment ON fish_species_v2(environment)")
    conn.commit()
    return conn

def seed_foundational_csv(conn):
    if not CSV_SEED_PATH.exists():
        return
    cursor = conn.cursor()
    with open(CSV_SEED_PATH, mode="r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            sci_name = row["scientific_name"]
            desc, hab, env, gbif_key, fam, ord_name, gen, wiki_img = enrich_with_wiki_and_gbif(sci_name)
            cursor.execute("""
                INSERT OR REPLACE INTO fish_species_v2 (
                    species_id, common_name, scientific_name, taxonomic_group,
                    order_name, family, genus, region, environment, habitat_zone,
                    biological_description, min_legal_size_cm, bag_limit,
                    eating_quality, image_filename, image_source_url, image_highres_url, gbif_usage_key
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                row["species_id"], row["common_name"], sci_name, "Actinopterygii (Bony Fish)",
                ord_name, row["family"] or fam, gen, row["region"],
                row["environment"] or env, row["habitat_zone"] or hab, desc,
                float(row["min_legal_size_cm"] or 0), int(row["bag_limit"] or 0),
                int(row["eating_quality"] or 3), row["image_filename"], wiki_img, wiki_img, gbif_key
            ))
    conn.commit()
    print("Seeded and enriched foundational CSV species.")

def load_state():
    if STATE_PATH.exists():
        try:
            return json.loads(STATE_PATH.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"47178_page": 1, "47273_page": 1, "total_indexed": 10}

def save_state(state):
    STATE_PATH.write_text(json.dumps(state, indent=2), encoding="utf-8")

def harvest_global_species(conn, pages_per_run=25, per_page=200):
    state = load_state()
    cursor = conn.cursor()

    for taxon_id, group_label in TAXON_GROUPS:
        page_key = f"{taxon_id}_page"
        start_page = state.get(page_key, 1)
        end_page = start_page + pages_per_run - 1

        print(f"=== Harvesting {group_label} (Pages {start_page} to {end_page}, {per_page}/page) ===")
        for page in range(start_page, end_page + 1):
            url = (
                f"https://api.inaturalist.org/v1/taxa?taxon_id={taxon_id}"
                f"&rank=species&per_page={per_page}&page={page}&order_by=observations_count&order=desc"
            )
            try:
                data = fetch_json(url, timeout=20)
                results = data.get("results", [])
                if not results:
                    print(f"Reached end of {group_label} at page {page}.")
                    break

                for item in results:
                    sci_name = item.get("name")
                    if not sci_name:
                        continue
                    common_name = item.get("preferred_common_name") or sci_name
                    inat_id = item.get("id") or 0
                    obs_count = item.get("observations_count") or 0
                    wiki_url = item.get("wikipedia_url") or ""
                    cons_status = (item.get("conservation_status") or {}).get("status_name", "Not Evaluated")

                    default_photo = item.get("default_photo") or {}
                    med_url = default_photo.get("medium_url") or ""
                    orig_url = default_photo.get("original_url") or default_photo.get("large_url") or med_url

                    genus = sci_name.split(" ")[0] if " " in sci_name else ""
                    img_file = f"{sci_name.lower().replace(' ', '_')}.webp"

                    state["total_indexed"] += 1
                    species_id = f"GLB_{state['total_indexed']:06d}"

                    cursor.execute("""
                        INSERT OR IGNORE INTO fish_species_v2 (
                            species_id, common_name, scientific_name, taxonomic_group,
                            genus, region, environment, habitat_zone,
                            conservation_status, observations_count,
                            image_filename, image_source_url, image_highres_url,
                            wikipedia_url, inaturalist_id
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """, (
                        species_id, common_name.title(), sci_name, group_label,
                        genus, "Global", "Marine / Freshwater", "Wild",
                        cons_status, obs_count,
                        img_file, med_url, orig_url,
                        wiki_url, inat_id
                    ))

                conn.commit()
                state[page_key] = page + 1
                save_state(state)
                print(f"[{group_label}] Page {page} locked in -> {state['total_indexed']} total species harvested.")
                time.sleep(0.8)
            except Exception as e:
                print(f"Warning on page {page} ({group_label}): {e}")
                time.sleep(3.0)

def export_master_csv(conn):
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM fish_species_v2 ORDER BY observations_count DESC")
    rows = cursor.fetchall()
    col_names = [description[0] for description in cursor.description]
    with open(CSV_EXPORT_PATH, mode="w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(col_names)
        writer.writerows(rows)
    print(f"Exported {len(rows)} species to {CSV_EXPORT_PATH}")

if __name__ == "__main__":
    print("Launching WTF Global Fish Master Harvester...")
    db_conn = init_database()
    seed_foundational_csv(db_conn)
    harvest_global_species(db_conn, pages_per_run=25, per_page=200)
    export_master_csv(db_conn)
    db_conn.close()
    print("Batch complete!")
