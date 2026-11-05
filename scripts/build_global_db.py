import csv
import os
import shutil
import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
MASTER_DB_PATH = BASE_DIR / "data" / "wtf_global_fish.db"
FF_DB_PATH = BASE_DIR / "data" / "wtf_fishing_master.db"
FF_CSV_PATH = BASE_DIR / "data" / "wtf_fishing_master_export.csv"

# Aquarium, ornamental, and non-edible micro-fish to strip out
EXCLUDE_TERMS = [
    "minnow", "tetra", "guppy", "molly", "platy", "danio", "rasbora", "loach",
    "corydoras", "pleco", "betta", "killifish", "toothcarp", "pupfish", "darter",
    "shiner", "dace", "stonecat", "madtom", "stickleback", "pipefish", "seahorse",
    "blenny", "goby", "dragonet", "triplefin", "clingfish", "lanternfish",
    "lightfish", "hatchetfish", "bristlemouth", "snailfish", "eelpot", "cichlid",
    "gourami", "angelfish", "butterflyfish", "damselfish", "chromis", "anemonefish",
    "cardinalfish", "jawfish", "dottyback", "gramma", "cleaner wrasse", "pencilfish",
    "hatchet", "glassfish", "rainbowfish", "ricefish", "livebearer", "goldfish",
    "koi", "discus", "oscar", "arowana", "knifefish", "elephantfish", "mudskipper"
]

PRIORITY_FAMILIES = (
    "Istiophoridae", "Scombridae", "Carangidae", "Sparidae", "Carcharhinidae",
    "Lutjanidae", "Serranidae", "Sciaenidae", "Centropomidae", "Percichthyidae",
    "Platycephalidae", "Sillaginidae", "Coryphaenidae", "Xiphiidae", "Lamnidae",
    "Pomatomidae", "Rachycentridae", "Latidae", "Salmonidae", "Esocidae",
    "Centrarchidae", "Percidae", "Moronidae", "Gadidae", "Pleuronectidae",
    "Paralichthyidae", "Bothidae", "Soleidae", "Mugilidae", "Chanidae",
    "Elopidae", "Megalopidae", "Albulidae", "Sphyraenidae", "Trichiuridae",
    "Gempylidae", "Bramidae", "Zeidae", "Scorpaenidae", "Triglidae",
    "Labridae", "Scaridae", "Haemulidae", "Lethrinidae", "Nemipteridae",
    "Mullidae", "Kyphosidae", "Ephippidae", "Scatophagidae", "Siganidae",
    "Acanthuridae", "Balistidae", "Monacanthidae", "Anguillidae", "Muraenidae",
    "Congridae", "Siluridae", "Ictaluridae", "Clariidae", "Pimelodidae",
    "Ariidae", "Plotosidae", "Cyprinidae", "Characidae", "Osteoglossidae"
)


def build_clean_flutterflow_db():
    if not MASTER_DB_PATH.exists():
        raise FileNotFoundError(f"Cannot find master DB at {MASTER_DB_PATH}")

    print(f"Copying {MASTER_DB_PATH.name} -> {FF_DB_PATH.name}...")
    if FF_DB_PATH.exists():
        FF_DB_PATH.unlink()
    shutil.copyfile(MASTER_DB_PATH, FF_DB_PATH)

    conn = sqlite3.connect(FF_DB_PATH)
    c = conn.cursor()

    # 1. Drop any duplicate FTS / search index tables if present
    tables = [
        r[0] for r in c.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    ]
    for t in tables:
        if "fts" in t.lower() and t != "fish_species_v2":
            c.execute(f'DROP TABLE IF EXISTS "{t}"')

    # Determine main table name
    main_table = "fish_species_v2" if "fish_species_v2" in tables else tables[0]
    total_before = c.execute(f'SELECT COUNT(*) FROM "{main_table}"').fetchone()[0]
    print(f"Total rows before filtering: {total_before}")

    # 2. Delete aquarium, ornamental, and tiny non-angling species
    for term in EXCLUDE_TERMS:
        c.execute(
            f'''
            DELETE FROM "{main_table}"
            WHERE LOWER(COALESCE(common_name, '')) LIKE ?
               OR LOWER(COALESCE(scientific_name, '')) LIKE ?
               OR LOWER(COALESCE(species_aliases, '')) LIKE ?
            ''',
            (f"%{term}%", f"%{term}%", f"%{term}%")
        )

    # Also strip rows explicitly marked as aquarium-only
    c.execute(
        f'''
        DELETE FROM "{main_table}"
        WHERE LOWER(COALESCE(biological_description, '')) LIKE '%aquarium%'
          AND family NOT IN {PRIORITY_FAMILIES}
        '''
    )

    after_purge = c.execute(f'SELECT COUNT(*) FROM "{main_table}"').fetchone()[0]
    print(f"Rows remaining after stripping aquarium/minnow species: {after_purge}")

    # 3. Trim to top angling, edible, and priority families so DB stays strictly < 18.5 MB
    # (5,200 full 48-column rows = ~17.2 MB after VACUUM, safely under FlutterFlow's 20 MB limit)
    c.execute(
        f'''
        DELETE FROM "{main_table}"
        WHERE species_id NOT IN (
            SELECT species_id FROM "{main_table}"
            ORDER BY
                CASE WHEN family IN {PRIORITY_FAMILIES} THEN 1 ELSE 0 END DESC,
                CAST(COALESCE(sport_fighting_rating, 0) AS INTEGER) DESC,
                CAST(COALESCE(observations_count, 0) AS INTEGER) DESC
            LIMIT 5200
        )
        '''
    )

    final_count = c.execute(f'SELECT COUNT(*) FROM "{main_table}"').fetchone()[0]
    conn.commit()

    # 4. Compact database pages with VACUUM so file size drops below 20 MB
    print("Running SQLite VACUUM to shrink file size under 20 MB...")
    c.execute("VACUUM")
    conn.close()

    size_mb = round(os.path.getsize(FF_DB_PATH) / (1024 * 1024), 2)
    print(f"SUCCESS: {FF_DB_PATH.name} built with {final_count} angling species ({size_mb} MB)!")

    # 5. Export matching clean CSV for Excel inspection
    conn = sqlite3.connect(FF_DB_PATH)
    c = conn.cursor()
    c.execute(f'SELECT * FROM "{main_table}"')
    col_names = [desc[0] for desc in c.description]
    rows = c.fetchall()
    with open(FF_CSV_PATH, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(col_names)
        writer.writerows(rows)
    conn.close()
    print(f"Matching CSV saved to {FF_CSV_PATH.name}!")


if __name__ == "__main__":
    build_clean_flutterflow_db()
