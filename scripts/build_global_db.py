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

HEADERS = {"User-Agent": "WTF-WhatsThatFish-GlobalHarvester/3.0 (https://openwatertrolling.com.au)"}

TAXON_GROUPS = [
    ("47178", "Actinopterygii (Bony Fish)"),
    ("47273", "Elasmobranchii (Sharks & Rays)")
]

TACTICAL_PROFILES = {
    "Istiophoridae": {
        "temp": "21.0°C – 28.5°C", "depth": "0m – 200m (Pelagic Shelf & Canyons)",
        "pressure": "1012–1020 hPa (Rising or steady before a front)",
        "bite": "Dawn, Dusk, Solunar Major periods, and tide/current edge changes",
        "rigs": "200–400lb wind-on mono leader, 9/0–11/0 twin stainless Dojo hooks or heavy inline circle hook",
        "baits": "8\"–14\" OWT handcrafted resin slant/cup-face trolling lures (7–9 kn), skipjack tuna, slimy mackerel, rigged garfish",
        "owt_gear": "OWT Offshore Heavy Resin Pusher Series + OWT NMEA Wi-Fi Sounder Bridge",
        "juv_notes": "Juveniles feature elongated dorsal sails and pronounced vertical bars; adults develop heavy bill mass and cobalt/bronze lateral colouration.",
        "maturity_cm": 160.0, "lw_a": 0.0000045, "lw_b": 3.10
    },
    "Scombridae": {
        "temp": "17.0°C – 26.0°C", "depth": "0m – 150m (Pelagic Temperature Breaks)",
        "pressure": "1014–1022 hPa (High or rising pressure)",
        "bite": "First light, late afternoon bust-ups, and top of the run-in tide",
        "rigs": "80–150lb fluorocarbon wind-on leader, 7/0–9/0 heavy single stainless hook or high-speed trolling rig",
        "baits": "5\"–9\" OWT bullet/jethead resin trolling lures (8–12 kn), live slimy mackerel, pilchards, metal stickbaits",
        "owt_gear": "OWT Bullet Resin Tuna Series + OWT Heavy Fluorocarbon Rig Pack",
        "juv_notes": "Juveniles school tightly near surface structure with faint vertical par-marks; adults develop vivid metallic sickles and deep fusiform barrels.",
        "maturity_cm": 75.0, "lw_a": 0.000018, "lw_b": 2.98
    },
    "Carangidae": {
        "temp": "16.0°C – 25.0°C", "depth": "5m – 120m (Reef Pinnacles,FADs & Headlands)",
        "pressure": "1010–1018 hPa (Pre-frontal drop or stable high)",
        "bite": "Peak tidal flow (run-in/run-out push over reef edges) and dawn low-light",
        "rigs": "60–130lb abrasion-resistant leader, live-bait sliding snell rig or heavy jigging assist hooks",
        "baits": "Live yellowtail scad, calamari squid, slimy mackerel, OWT deep-diving skirts, knife jigs & surface poppers",
        "owt_gear": "OWT Reef & Pelagic Skirt Series + OWT Bluetooth Smart Transducer",
        "juv_notes": "Juveniles often display dark vertical banding or golden body tint sheltering under floating weed/FADs; adults elongate into silver-green torpedoes.",
        "maturity_cm": 65.0, "lw_a": 0.000015, "lw_b": 2.95
    },
    "Sparidae": {
        "temp": "14.0°C – 22.0°C", "depth": "2m – 90m (Inshore Reefs, Gravel Beds & Estuaries)",
        "pressure": "1015–1024 hPa (Steady high or falling barometer before rain)",
        "bite": "Dawn/Dusk low light, night rising tide, and 2 hours either side of high water",
        "rigs": "15–40lb fluorocarbon leader, running ball sinker right on the nose or twin-hook paternoster dropper rig (4/0–7/0 octopus/suicide hooks)",
        "baits": "Fresh strip mullet, pilchard tails, whole squid, local prawns, crab, and 4\"–7\" lightly weighted soft plastics",
        "owt_gear": "OWT Bluetooth Smart Castable Sonar Puck + OWT UV Snapper Rig Kit",
        "juv_notes": "Juveniles (Squire/Fry) show vivid iridescent blue spots and dark vertical bars; mature adults develop a pronounced cranial hump/bump and coppery-pink sheen.",
        "maturity_cm": 32.0, "lw_a": 0.000022, "lw_b": 2.96
    },
    "Carcharhinidae": {
        "temp": "18.0°C – 27.0°C", "depth": "2m – 150m (Drop-offs, Channels & Offshore Shelf)",
        "pressure": "1008–1016 hPa (Low or falling pressure triggers active scent feeding)",
        "bite": "Dusk through midnight, slack-to-ebbing tide carrying bait scent offshore",
        "rigs": "400lb nylon-coated multi-strand wire trace (1.5m–2.5m) to 200lb mono rubbing leader, 10/0–14/0 non-offset circle hook",
        "baits": "Fresh bloody bonito/tuna fillets, whole mullet, salmon heads, or butterfly-filleted mackerel under a balloon",
        "owt_gear": "OWT Heavy Wire Game Trace + OWT NMEA Wi-Fi Sounder Bridge",
        "juv_notes": "Neonates/juveniles display sharper black/white fin-tip contrast and slender bodies in shallow estuaries; adults broaden significantly across the head and girth.",
        "maturity_cm": 130.0, "lw_a": 0.000006, "lw_b": 3.08
    }
}

DEFAULT_TACTICAL = {
    "temp": "15.0°C – 25.0°C", "depth": "2m – 80m (Structure, Drop-offs & Current Lines)",
    "pressure": "1013–1020 hPa (Stable or slowly rising barometer)",
    "bite": "Dawn and Dusk low-light change, Solunar Major/Minor periods, and moving tide changes",
    "rigs": "20–60lb fluorocarbon leader, running sinker rig, paternoster rig, or heavy leader trolling/casting clip matched to mouth size",
    "baits": "Local live baitfish, fresh squid/pilchard strips, prawn/crab baits, or OWT resin lures & soft plastics",
    "owt_gear": "OWT Universal Tackle & Lure System + OWT Bluetooth Smart Transducer",
    "juv_notes": "Juveniles typically exhibit disruptive camouflage barring, spots, or brighter fin margins in shallow nursery cover before adopting adult colouration.",
    "maturity_cm": 30.0, "lw_a": 0.000014, "lw_b": 3.00
}

def get_tactical_profile(family, group_label):
    if family in TACTICAL_PROFILES:
        return TACTICAL_PROFILES[family]
    if "Elasmobranchii" in group_label:
        return TACTICAL_PROFILES["Carcharhinidae"]
    return DEFAULT_TACTICAL

def fetch_json(url, timeout=15):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))

def fetch_juvenile_photo(taxon_id):
    if not taxon_id:
        return ""
    try:
        url = (
            f"https://api.inaturalist.org/v1/observations?taxon_id={taxon_id}"
            f"&term_id=1&term_value_id=8&photos=true&quality_grade=research&per_page=1&order_by=votes"
        )
        data = fetch_json(url, timeout=6)
        results = data.get("results", [])
        if results and results[0].get("photos"):
            photo_url = results[0]["photos"][0].get("url", "")
            return photo_url.replace("square", "large")
    except Exception:
        pass
    return ""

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

NEW_V3_COLUMNS = [
    ("image_adult_url", "TEXT"),
    ("image_juvenile_url", "TEXT"),
    ("juvenile_vs_adult_notes", "TEXT"),
    ("photo_gallery_json", "TEXT"),
    ("maturity_length_cm", "REAL DEFAULT 30.0"),
    ("water_temp_range_c", "TEXT"),
    ("depth_range_m", "TEXT"),
    ("ideal_barometric_pressure", "TEXT"),
    ("prime_feeding_window", "TEXT"),
    ("recommended_rigs", "TEXT"),
    ("best_baits_and_lures", "TEXT"),
    ("owt_shop_gear", "TEXT"),
    ("lw_constant_a", "REAL DEFAULT 0.000014"),
    ("lw_constant_b", "REAL DEFAULT 3.0")
]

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
    existing_cols = {row[1] for row in cursor.execute("PRAGMA table_info(fish_species_v2)").fetchall()}
    for col_name, col_type in NEW_V3_COLUMNS:
        if col_name not in existing_cols:
            cursor.execute(f"ALTER TABLE fish_species_v2 ADD COLUMN {col_name} {col_type}")

    cursor.execute("CREATE INDEX IF NOT EXISTS idx_v2_common_name ON fish_species_v2(common_name)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_v2_scientific_name ON fish_species_v2(scientific_name)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_v2_family ON fish_species_v2(family)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_v2_environment ON fish_species_v2(environment)")
    conn.commit()
    return conn

def backfill_existing_tactical_rows(conn):
    cursor = conn.cursor()
    rows = cursor.execute(
        "SELECT species_id, family, taxonomic_group, image_highres_url, image_source_url FROM fish_species_v2 WHERE recommended_rigs IS NULL OR recommended_rigs = ''"
    ).fetchall()
    if not rows:
        return
    for sp_id, fam, grp, high_url, med_url in rows:
        prof = get_tactical_profile(fam or "", grp or "")
        adult_img = high_url or med_url or ""
        cursor.execute("""
            UPDATE fish_species_v2
            SET image_adult_url = COALESCE(NULLIF(image_adult_url, ''), ?),
                image_juvenile_url = COALESCE(NULLIF(image_juvenile_url, ''), ?),
                juvenile_vs_adult_notes = ?,
                maturity_length_cm = ?,
                water_temp_range_c = ?,
                depth_range_m = ?,
                ideal_barometric_pressure = ?,
                prime_feeding_window = ?,
                recommended_rigs = ?,
                best_baits_and_lures = ?,
                owt_shop_gear = ?,
                lw_constant_a = ?,
                lw_constant_b = ?
            WHERE species_id = ?
        """, (
            adult_img, adult_img, prof["juv_notes"], prof["maturity_cm"],
            prof["temp"], prof["depth"], prof["pressure"], prof["bite"],
            prof["rigs"], prof["baits"], prof["owt_gear"],
            prof["lw_a"], prof["lw_b"], sp_id
        ))
    conn.commit()
    print(f"Backfilled V3 tactical, rig, lure, and life-stage columns for {len(rows)} existing species!")

def seed_foundational_csv(conn):
    if not CSV_SEED_PATH.exists():
        return
    cursor = conn.cursor()
    with open(CSV_SEED_PATH, mode="r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            sci_name = row["scientific_name"]
            desc, hab, env, gbif_key, fam, ord_name, gen, wiki_img = enrich_with_wiki_and_gbif(sci_name)
            final_fam = row["family"] or fam
            prof = get_tactical_profile(final_fam, "Actinopterygii (Bony Fish)")
            cursor.execute("""
                INSERT OR REPLACE INTO fish_species_v2 (
                    species_id, common_name, scientific_name, taxonomic_group,
                    order_name, family, genus, region, environment, habitat_zone,
                    biological_description, min_legal_size_cm, bag_limit,
                    eating_quality, image_filename, image_source_url, image_highres_url,
                    gbif_usage_key, image_adult_url, image_juvenile_url,
                    juvenile_vs_adult_notes, maturity_length_cm, water_temp_range_c,
                    depth_range_m, ideal_barometric_pressure, prime_feeding_window,
                    recommended_rigs, best_baits_and_lures, owt_shop_gear,
                    lw_constant_a, lw_constant_b
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                row["species_id"], row["common_name"], sci_name, "Actinopterygii (Bony Fish)",
                ord_name, final_fam, gen, row["region"],
                row["environment"] or env, row["habitat_zone"] or hab, desc,
                float(row["min_legal_size_cm"] or 0), int(row["bag_limit"] or 0),
                int(row["eating_quality"] or 3), row["image_filename"], wiki_img, wiki_img,
                gbif_key, wiki_img, wiki_img,
                prof["juv_notes"], prof["maturity_cm"], prof["temp"],
                prof["depth"], prof["pressure"], prof["bite"],
                prof["rigs"], prof["baits"], prof["owt_gear"],
                prof["lw_a"], prof["lw_b"]
            ))
    conn.commit()

def load_state():
    if STATE_PATH.exists():
        try:
            return json.loads(STATE_PATH.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"47178_page": 1, "47273_page": 1, "total_indexed": 10}

def save_state(state):
    total = state.get("total_indexed", 0)
    state["estimated_global_completion_pct"] = f"{min(100.0, round((total / 35000.0) * 100, 2))}%"
    STATE_PATH.write_text(json.dumps(state, indent=2), encoding="utf-8")

def harvest_global_species(conn, pages_per_run=25, per_page=200):
    state = load_state()
    cursor = conn.cursor()

    for taxon_id, group_label in TAXON_GROUPS:
        page_key = f"{taxon_id}_page"
        start_page = state.get(page_key, 1)
        if start_page > 50:
            print(f"{group_label} standard pagination complete at page {start_page}.")
            continue
        end_page = min(50, start_page + pages_per_run - 1)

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
                    state[page_key] = 51
                    save_state(state)
                    break

                for idx, item in enumerate(results):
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

                    gallery_urls = [orig_url] if orig_url else []
                    for tp in (item.get("taxon_photos") or [])[:5]:
                        p_obj = tp.get("photo") or {}
                        u = p_obj.get("large_url") or p_obj.get("medium_url")
                        if u and u not in gallery_urls:
                            gallery_urls.append(u)

                    juv_url = gallery_urls[1] if len(gallery_urls) > 1 else orig_url
                    if idx < 5 and inat_id:
                        fetched_juv = fetch_juvenile_photo(inat_id)
                        if fetched_juv:
                            juv_url = fetched_juv

                    genus = sci_name.split(" ")[0] if " " in sci_name else ""
                    img_file = f"{sci_name.lower().replace(' ', '_')}.webp"
                    prof = get_tactical_profile("", group_label)

                    state["total_indexed"] += 1
                    species_id = f"GLB_{state['total_indexed']:06d}"

                    cursor.execute("""
                        INSERT OR IGNORE INTO fish_species_v2 (
                            species_id, common_name, scientific_name, taxonomic_group,
                            genus, region, environment, habitat_zone,
                            conservation_status, observations_count,
                            image_filename, image_source_url, image_highres_url,
                            wikipedia_url, inaturalist_id,
                            image_adult_url, image_juvenile_url, juvenile_vs_adult_notes,
                            photo_gallery_json, maturity_length_cm, water_temp_range_c,
                            depth_range_m, ideal_barometric_pressure, prime_feeding_window,
                            recommended_rigs, best_baits_and_lures, owt_shop_gear,
                            lw_constant_a, lw_constant_b
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """, (
                        species_id, common_name.title(), sci_name, group_label,
                        genus, "Global", "Marine / Freshwater", "Wild",
                        cons_status, obs_count,
                        img_file, med_url, orig_url,
                        wiki_url, inat_id,
                        orig_url, juv_url, prof["juv_notes"],
                        json.dumps(gallery_urls), prof["maturity_cm"], prof["temp"],
                        prof["depth"], prof["pressure"], prof["bite"],
                        prof["rigs"], prof["baits"], prof["owt_gear"],
                        prof["lw_a"], prof["lw_b"]
                    ))

                conn.commit()
                state[page_key] = page + 1
                save_state(state)
                print(f"[{group_label}] Page {page} locked in -> {state['total_indexed']} total species ({state.get('estimated_global_completion_pct')}).")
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
    print(f"Exported {len(rows)} species with full V3 tactical & life-stage columns to {CSV_EXPORT_PATH}")

if __name__ == "__main__":
    print("Launching WTF Global Fish Master Harvester V3 (Tactical + Life-Stage Edition)...")
    db_conn = init_database()
    seed_foundational_csv(db_conn)
    backfill_existing_tactical_rows(db_conn)
    harvest_global_species(db_conn, pages_per_run=25, per_page=200)
    export_master_csv(db_conn)
    db_conn.close()
    print("V3 Batch complete!")
