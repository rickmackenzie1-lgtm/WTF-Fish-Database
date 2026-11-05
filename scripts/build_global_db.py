import csv
import os
import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DB_PATH = BASE_DIR / "data" / "wtf_global_fish.db"
CSV_EXPORT_PATH = BASE_DIR / "data" / "global_fish_master_export.csv"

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


def strip_database_in_place():
    if not DB_PATH.exists():
        raise FileNotFoundError(f"Cannot find {DB_PATH}")

    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()

    tables = [
        r[0] for r in c.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    ]
    for t in tables:
        if "fts" in t.lower() and t != "fish_species_v2":
            c.execute(f'DROP TABLE IF EXISTS "{t}"')

    main_table = "fish_species_v2" if "fish_species_v2" in tables else tables[0]
    total_before = c.execute(f'SELECT COUNT(*) FROM "{main_table}"').fetchone()[0]
    print(f"Starting rows in {DB_PATH.name}: {total_before}")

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

    c.execute(
        f'''
        DELETE FROM "{main_table}"
        WHERE LOWER(COALESCE(biological_description, '')) LIKE '%aquarium%'
          AND family NOT IN {PRIORITY_FAMILIES}
        '''
    )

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

    print("Shrinking wtf_global_fish.db under 20 MB with VACUUM...")
    c.execute("VACUUM")
    conn.close()

    size_mb = round(os.path.getsize(DB_PATH) / (1024 * 1024), 2)
    print(f"SUCCESS: {DB_PATH.name} stripped to {final_count} species ({size_mb} MB)!")

    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute(f'SELECT * FROM "{main_table}"')
    col_names = [desc[0] for desc in c.description]
    rows = c.fetchall()
    with open(CSV_EXPORT_PATH, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(col_names)
        writer.writerows(rows)
    conn.close()
    print(f"Updated {CSV_EXPORT_PATH.name} to match!")


if __name__ == "__main__":
    strip_database_in_place()
