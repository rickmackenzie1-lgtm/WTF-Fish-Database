#!/usr/bin/env python3
"""
Fast Offline CSV Exporter for WTF 28 Planetary Databases
Reads each finished .db.gz in data/packs/, strips binary BLOBs, and writes clean UTF-8 .csv files.
"""
import csv
import gzip
import sqlite3
import tempfile
from pathlib import Path

PACKS_ROOT = Path("data/packs")

PRIMARY_TABLES = [
    "species_master",
    "fossil_taxa_master",
    "forensic_media_signatures",
    "geology_minerals_master",
    "spatial_pois_master",
    "curated_discovery_vault_1000",
]

SKIP_BLOB_COLS = {"thumbnail_blob", "embedding_blob"}


def export_pack_csv(db_gz_path: Path) -> None:
    slug = db_gz_path.name.replace(".db.gz", "")
    csv_path = db_gz_path.parent / f"{slug}.csv"

    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as tmp:
        tmp_path = Path(tmp.name)
        with gzip.open(db_gz_path, "rb") as f_in:
            while True:
                chunk = f_in.read(1024 * 1024)
                if not chunk:
                    break
                tmp.write(chunk)

    try:
        conn = sqlite3.connect(str(tmp_path))
        cur = conn.cursor()
        tables = {
            r[0]
            for r in cur.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }

        target_table = next((t for t in PRIMARY_TABLES if t in tables), None)
        if not target_table:
            print(f"[SKIP] No primary table found in {db_gz_path.name}")
            return

        col_info = cur.execute(f"PRAGMA table_info({target_table})").fetchall()
        cols = [c[1] for c in col_info if c[1] not in SKIP_BLOB_COLS]
        col_sql = ", ".join(cols)

        rows = cur.execute(f"SELECT {col_sql} FROM {target_table}").fetchall()
        with open(csv_path, "w", newline="", encoding="utf-8-sig") as f_out:
            writer = csv.writer(f_out)
            writer.writerow(cols)
            writer.writerows(rows)

        print(f"[CSV] {csv_path} -> {len(rows)} rows ({len(cols)} columns)")
        conn.close()
    finally:
        tmp_path.unlink(missing_ok=True)


def main() -> None:
    db_files = sorted(PACKS_ROOT.glob("*/*.db.gz"))
    print(f"Found {len(db_files)} .db.gz packs to export to CSV...")
    for db_gz in db_files:
        export_pack_csv(db_gz)
    print("All CSV exports complete.")


if __name__ == "__main__":
    main()
