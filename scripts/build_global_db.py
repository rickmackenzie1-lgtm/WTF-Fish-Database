import csv
import os
import sqlite3
import time
import urllib.request
import json
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
CSV_PATH = BASE_DIR / "data" / "global_fish_species.csv"
DB_PATH = BASE_DIR / "data" / "wtf_global_fish.db"
IMAGES_DIR = BASE_DIR / "assets" / "images" / "species"

def init_database():
    IMAGES_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS fish_species (
            species_id TEXT PRIMARY KEY,
            common_name TEXT NOT NULL,
            scientific_name TEXT UNIQUE NOT NULL,
            family TEXT,
            region TEXT,
            environment TEXT,
            habitat_zone TEXT,
            min_legal_size_cm REAL DEFAULT 0,
            bag_limit INTEGER DEFAULT 0,
            eating_quality INTEGER DEFAULT 3,
            image_filename TEXT,
            image_source_url TEXT
        )
    """)
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_common_name ON fish_species(common_name)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_scientific_name ON fish_species(scientific_name)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_region ON fish_species(region)")
    conn.commit()
    return conn

def seed_from_csv(conn):
    cursor = conn.cursor()
    with open(CSV_PATH, mode="r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            cursor.execute("""
                INSERT OR REPLACE INTO fish_species (
                    species_id, common_name, scientific_name, family, region,
                    environment, habitat_zone, min_legal_size_cm, bag_limit,
                    eating_quality, image_filename
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                row["species_id"], row["common_name"], row["scientific_name"],
                row["family"], row["region"], row["environment"],
                row["habitat_zone"], float(row["min_legal_size_cm"] or 0),
                int(row["bag_limit"] or 0), int(row["eating_quality"] or 3),
                row["image_filename"]
            ))
    conn.commit()
    print("Seeded foundational CSV records into SQLite.")

def fetch_inaturalist_global_fish(conn, pages=50, per_page=100):
    cursor = conn.cursor()
    count = 11
    for page in range(1, pages + 1):
        url = f"https://api.inaturalist.org/v1/taxa?taxon_id=47178&rank=species&per_page={per_page}&page={page}"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "WTF-Fish-Database-Builder/1.0"})
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                results = data.get("results", [])
                if not results:
                    break
                for item in results:
                    sci_name = item.get("name")
                    common_name = item.get("preferred_common_name") or sci_name
                    photo = (item.get("default_photo") or {}).get("medium_url", "")
                    if not sci_name:
                        continue
                    species_id = f"GLB_{count:05d}"
                    img_file = f"{sci_name.lower().replace(' ', '_')}.webp"
                    cursor.execute("""
                        INSERT OR IGNORE INTO fish_species (
                            species_id, common_name, scientific_name, family,
                            region, environment, habitat_zone, image_filename, image_source_url
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """, (
                        species_id, common_name.title(), sci_name, "Actinopterygii",
                        "Global", "Saltwater / Freshwater", "Wild", img_file, photo
                    ))
                    count += 1
                conn.commit()
                print(f"Page {page}/{pages} processed ({count} species indexed)...")
                time.sleep(1.0)
        except Exception as e:
            print(f"Warning on page {page}: {e}")
            time.sleep(3.0)

if __name__ == "__main__":
    print("Starting WTF Global Fish Database overnight build...")
    db_conn = init_database()
    seed_from_csv(db_conn)
    fetch_inaturalist_global_fish(db_conn, pages=50, per_page=100)
    db_conn.close()
    print(f"Completed! SQLite database saved to: {DB_PATH}")
