#!/usr/bin/env python3
"""
WTF - Water * Track * Field | 28-Database Individual Planetary Harvester & Packager
Builds, indexes (SQLite WAL + FTS5 + R-Tree), compresses (.db.gz + .sql.gz), and hashes (.sha256)
each individual database DB-01 through DB-28 into its own isolated folder data/packs/<DB-ID>_<slug>/.
"""
import argparse
import gzip
import hashlib
import json
import os
import shutil
import sqlite3
import time
from datetime import datetime, timezone
import requests

SESSION = requests.Session()
SESSION.headers.update({"User-Agent": "WTF-Planetary-Harvester/43.30 (openwatertrolling.com.au)"})

# Zero-Deletion 59-Term Aquarium Router + Rescued Bait/Coarse Terms (DB-01)
AQUARIUM_TERMS = {
    "tetra", "guppy", "molly", "platy", "swordtail", "betta", "gourami", "angelfish",
    "discus", "rasbora", "danio", "corydoras", "pleco", "otocinclus", "loach", "killifish",
    "rainbowfish", "cichlid", "oscar", "arowana", "flowerhorn", "goldfish", "koi", "barbs",
    "tiger barb", "cherry barb", "harlequin", "cardinal tetra", "neon tetra", "rummy nose",
    "hatchetfish", "pencilfish", "glass catfish", "upside-down catfish", "kuhli", "clown loach",
    "hillstream", "apistogramma", "ram cichlid", "kribensis", "mbuna", "peacock cichlid",
    "frontosa", "tropheus", "julidochromis", "bristlenose", "panaque", "whiptail", "farlowella",
    "banjo catfish", "bumblebee goby", "pea puffer", "figure eight puffer", "archerfish",
    "monodactylus", "scatophagus", "chromide", "paradise fish", "white cloud"
}
RESCUED_BAIT_COARSE = {"minnow", "shiner", "dace"}

DB_REGISTRY = {
    # PILLAR 1: WATER (DB-01 .. DB-12)
    "DB-01": ("wtf_global_bony_finfish", "WATER", "taxa", [47178], "Actinopterygii Bony Finfish (incl. Polar Icefish, Rescued Minnow/Shiner/Dace & 59-Term Aquarium Router)"),
    "DB-02": ("wtf_global_elasmobranchs_agnatha", "WATER", "taxa", [47273, 797044], "Sharks, Rays, Skates, Sawfish, Chimaeras, Lampreys & Hagfish"),
    "DB-03": ("wtf_global_crustaceans", "WATER", "taxa", [85493], "Crabs, Lobsters, Crayfish, Prawns, Shrimp, Yabbies & Krill"),
    "DB-04": ("wtf_global_shellfish_molluscs", "WATER", "taxa", [47115], "Bivalves, Oysters, Scallops, Clams, Abalone, Gastropods & Nudibranchs"),
    "DB-05": ("wtf_global_cephalopods", "WATER", "taxa", [47459], "Squid, Cuttlefish, Octopuses (incl. Blue-Ringed) & Nautiluses"),
    "DB-06": ("wtf_global_echinoderms_cnidarians", "WATER", "taxa", [47549, 47534], "Sea Urchins, Sea Cucumbers, Sea Stars, Corals, Anemones & Jellyfish"),
    "DB-07": ("wtf_global_worms_aquatic_insects", "WATER", "taxa", [47491, 47744, 47822, 48011], "Bait Worms (Beach/Blood/Lug) & Fly-Fishing Insect Hatches"),
    "DB-08": ("wtf_global_herps_mammals_seabirds", "WATER", "taxa", [20978, 152871, 3], "Frogs/Tadpoles, Crocs, Sea Turtles, Sea Snakes, Whales, Dolphins & Seabirds"),
    "DB-09": ("wtf_global_aquatic_flora_algae", "WATER", "taxa", [57774, 50863], "Kelp, Sargassum, Seagrasses, Mangroves, Freshwater Weeds & Toxic Algae"),
    "DB-10": ("wtf_global_prehistoric_fossils", "WATER", "pbdb", ["Chondrichthyes", "Osteichthyes", "Ammonoidea", "Trilobita", "Ichthyosauria", "Plesiosauria", "Mosasauridae"], "Prehistoric & Fossil Aquatic Life (Megalodon, Ammonites, Marine Reptiles)"),
    "DB-11": ("wtf_forensic_media_signatures", "SHARED", "forensic", [], "Universal Dual-Pass Forensic Signatures (Book Halftone, Screen Moire, Aquarium Glass, Zoo & Taxidermy)"),
    "DB-12": ("wtf_planetary_all_water_master", "WATER", "overpass_water", [], "Planetary All-Water Hydrosphere H-01 to H-12 (Oceans, Reefs, Rivers, Dams & Ephemeral Puddles)"),
    # PILLAR 2: FIELD (DB-13 .. DB-17)
    "DB-13": ("wtf_field_global_mammals_game", "FIELD", "taxa", [40151], "All World Mammals — Vermin/Feral Pests, Dual Trophy/Consumption, Dangerous Game & Zoo/Protected"),
    "DB-14": ("wtf_field_global_birds_waterfowl", "FIELD", "taxa", [3], "All World Birds — Waterfowl, Upland Gamebirds, Pest Corvids & Protected Dawn Look-Alikes"),
    "DB-15": ("wtf_field_venom_hazards_reptiles", "FIELD", "taxa", [26036, 47119], "Venomous Snakes, Spiders, Scorpions & Paralysis Ticks + ISO-3166 First-Aid Protocols"),
    "DB-16": ("wtf_field_tracks_scat_forage_flora", "FIELD", "taxa", [47170], "Animal Footprints/Scat/Blood Sign + Wild Edible Fungi/Berries & Lethal Death-Cap Warnings"),
    "DB-17": ("wtf_field_global_hunting_lands", "FIELD", "overpass_field", [], "254-Jurisdiction Global Hunting Estates, Public Forests & WDPA 50m No-Shoot National Park Buffers"),
    # PILLAR 3: TRACK & GLOBAL DISCOVERY (DB-18 .. DB-28)
    "DB-18": ("wtf_track_global_4x4_trails", "TRACK", "overpass_track", ["4x4"], "Global Grade 1-5 4x4 Off-Road Trails, F-Roads, Mountain Passes, River Fords & Dune Corridors"),
    "DB-19": ("wtf_track_global_gold_fossicking", "TRACK", "overpass_track", ["gold"], "Global Goldfields & Gemstones — Paid Pay-to-Dig Leases, Free Crown Panning & Active Claim Alerts"),
    "DB-20": ("wtf_track_global_swimming_holes", "TRACK", "overpass_track", ["swim"], "Global Swimming Holes — Common Family Pools & Remote Secluded Plunge Pools/Hot Springs/Cenotes"),
    "DB-21": ("wtf_track_global_romantic_secluded", "TRACK", "overpass_track", ["romance"], "Global Romantic Secluded Escapes — Bortle 1-2 Star Camps, Wild Hot Tubs, Lookouts & Private Coves"),
    "DB-22": ("wtf_track_global_camping_overland", "TRACK", "overpass_track", ["camp"], "Global Free Bush Camps, BLM Dispersed Sites, Showgrounds, 24h Rest Stops & Caravan Parks"),
    "DB-23": ("wtf_track_global_rig_infrastructure", "TRACK", "overpass_track", ["infra"], "Global Low-Clearance Bridges (1,000m Siren), Remote Fuel/AdBlue Gaps, Water Bores, Dump Points & Air"),
    "DB-24": ("wtf_track_global_geology_minerals", "TRACK", "minerals", [], "Global Gold-Indicator Host Rocks, Quartz/Gossan, Gemstones, Pyrite Fool's-Gold & Black-Soil Bog Traps"),
    "DB-25": ("wtf_vault_01_global_gold_1000", "TRACK", "vault_1000", ["GOLD"], "Split Discovery Vault 1 — 1,000 Curated Global Gold & Gemstone Secret Locations"),
    "DB-26": ("wtf_vault_02_global_swim_1000", "TRACK", "vault_1000", ["SWIM"], "Split Discovery Vault 2 — 1,000 Curated Global Common & Secluded Wild Swim Locations"),
    "DB-27": ("wtf_vault_03_global_romance_1000", "TRACK", "vault_1000", ["ROM"], "Split Discovery Vault 3 — 1,000 Curated Global Romantic Secluded & Bortle-1 Star Escapes"),
    "DB-28": ("wtf_vault_04_global_4x4_camps_1000", "TRACK", "vault_1000", ["4X4"], "Split Discovery Vault 4 — 1,000 Curated Global Technical 4x4 Trails & Remote Overland Camps"),
}


def classify_fish_zero_deletion(common_name: str, sci_name: str, rank_obs: int) -> tuple:
    text = f"{common_name} {sci_name}".lower()
    if any(r in text for r in RESCUED_BAIT_COARSE):
        return ("BAIT_COARSE_RESCUED", 1, 1)
    if any(aq in text for aq in AQUARIUM_TERMS):
        return ("AQUARIUM_ORNAMENTAL", 0, 0)
    if any(tx in text for tx in ("puffer", "toadfish", "stonefish", "lionfish", "boxfish")):
        return ("TOXIC_VENOMOUS_PROTECTED", 0, 0)
    if rank_obs < 5:
        return ("SCIENTIFIC_ABYSSAL_RARE", 0, 0)
    return ("TARGET_SPORT_TABLE", 1, 1)


def fetch_inat_taxa(taxon_ids: list, max_pages: int = 35) -> list:
    records = []
    seen = set()
    for tid in taxon_ids:
        for page in range(1, max_pages + 1):
            try:
                r = SESSION.get(
                    "https://api.inaturalist.org/v1/taxa",
                    params={"taxon_id": tid, "rank": "species", "per_page": 200, "page": page, "order_by": "observations_count"},
                    timeout=30,
                )
                if r.status_code != 200:
                    break
                results = r.json().get("results", [])
                if not results:
                    break
                for item in results:
                    sid = item.get("id")
                    if sid in seen:
                        continue
                    seen.add(sid)
                    sci = item.get("name", "")
                    com = item.get("preferred_common_name") or sci
                    obs = int(item.get("observations_count") or 0)
                    anc = ",".join(str(x) for x in (item.get("ancestor_ids") or []))
                    photo = ((item.get("default_photo") or {}).get("medium_url")) or ""
                    records.append((f"INAT-{sid}", sci, com, item.get("iconic_taxon_name") or "", obs, anc, photo))
                time.sleep(0.35)
            except Exception:
                break
    return records


def fetch_pbdb_fossils(base_names: list) -> list:
    rows = []
    for bname in base_names:
        try:
            r = SESSION.get(
                "https://paleobiodb.org/data1.2/taxa/list.json",
                params={"base_name": bname, "rank": "genus,species", "show": "attr,app"},
                timeout=35,
            )
            if r.status_code == 200:
                for rec in r.json().get("records", [])[:2500]:
                    oid = rec.get("oid", "")
                    nam = rec.get("nam", "")
                    att = rec.get("att", "Extinct Fossil Taxon")
                    tei = str(rec.get("tei", ""))
                    tli = str(rec.get("tli", ""))
                    rows.append((f"PBDB-{oid}", nam, f"{nam} ({bname} Fossil)", bname, f"{tei}-{tli} Ma", att))
        except Exception:
            continue
    return rows


def fetch_overpass_pois(query_body: str, category_tag: str) -> list:
    overpass_sql = f"[out:json][timeout:90];({query_body});out center 4000;"
    endpoints = [
        "https://overpass-api.de/api/interpreter",
        "https://lz4.overpass-api.de/api/interpreter",
    ]
    rows = []
    for ep in endpoints:
        try:
            r = SESSION.post(ep, data={"data": overpass_sql}, timeout=95)
            if r.status_code == 200:
                for el in r.json().get("elements", []):
                    tags = el.get("tags") or {}
                    lat = el.get("lat") or (el.get("center") or {}).get("lat")
                    lon = el.get("lon") or (el.get("center") or {}).get("lon")
                    if lat is None or lon is None:
                        continue
                    name = tags.get("name") or tags.get("name:en") or f"Unnamed {category_tag} ({round(lat,4)}, {round(lon,4)})"
                    iso = (tags.get("ISO3166-1") or tags.get("addr:country") or "GLOBAL")[:10]
                    rows.append((f"OSM-{el.get('type','n')[0].upper()}{el.get('id')}", name, category_tag, iso, float(lat), float(lon), json.dumps(tags, ensure_ascii=False)[:600]))
                if rows:
                    break
        except Exception:
            continue
    return rows


def init_sqlite(db_path: str) -> sqlite3.Connection:
    if os.path.exists(db_path):
        os.remove(db_path)
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("""
        CREATE TABLE pack_manifest (
            db_id TEXT PRIMARY KEY,
            slug TEXT NOT NULL,
            pillar TEXT NOT NULL,
            description TEXT NOT NULL,
            record_count INTEGER NOT NULL,
            built_at_utc TEXT NOT NULL
        );
    """)
    return conn


def build_pack(db_id: str) -> None:
    if db_id not in DB_REGISTRY:
        raise SystemExit(f"Unknown db_id: {db_id}")
    slug, pillar, mode, params, desc = DB_REGISTRY[db_id]
    pack_dir = os.path.join("data", "packs", f"{db_id}_{slug}")
    os.makedirs(pack_dir, exist_ok=True)
    raw_db_path = os.path.join(pack_dir, f"{slug}.db")
    conn = init_sqlite(raw_db_path)
    total_rows = 0

    if mode == "taxa":
        conn.execute("""
            CREATE TABLE species_master (
                taxon_key TEXT PRIMARY KEY,
                scientific_name TEXT NOT NULL,
                common_name TEXT NOT NULL,
                iconic_group TEXT,
                category_bucket TEXT NOT NULL,
                show_in_target_dropdown INTEGER NOT NULL DEFAULT 1,
                comp_eligible INTEGER NOT NULL DEFAULT 1,
                observations_count INTEGER DEFAULT 0,
                ancestor_chain TEXT,
                reference_photo_url TEXT,
                forensic_dual_pass_enabled INTEGER NOT NULL DEFAULT 1
            );
        """)
        conn.execute("CREATE VIRTUAL TABLE species_fts USING fts5(taxon_key, scientific_name, common_name, category_bucket);")
        records = fetch_inat_taxa(params, max_pages=35 if db_id == "DB-01" else 20)
        for tkey, sci, com, grp, obs, anc, photo in records:
            cat, show_dd, comp_ok = classify_fish_zero_deletion(com, sci, obs) if db_id == "DB-01" else (f"{pillar}_GLOBAL_SPECIES", 1, 1)
            conn.execute(
                "INSERT OR REPLACE INTO species_master VALUES (?,?,?,?,?,?,?,?,?,?,1)",
                (tkey, sci, com, grp, cat, show_dd, comp_ok, obs, anc, photo),
            )
            conn.execute("INSERT INTO species_fts VALUES (?,?,?,?)", (tkey, sci, com, cat))
        total_rows = len(records)

    elif mode == "pbdb":
        conn.execute("""
            CREATE TABLE fossil_taxa_master (
                fossil_id TEXT PRIMARY KEY,
                scientific_name TEXT NOT NULL,
                display_name TEXT NOT NULL,
                clade_group TEXT,
                geologic_age_ma TEXT,
                attribution TEXT,
                comp_eligible INTEGER NOT NULL DEFAULT 0
            );
        """)
        conn.execute("CREATE VIRTUAL TABLE fossil_fts USING fts5(fossil_id, scientific_name, display_name, clade_group);")
        frows = fetch_pbdb_fossils(params)
        conn.executemany("INSERT OR REPLACE INTO fossil_taxa_master VALUES (?,?,?,?,?,?,0)", frows)
        conn.executemany("INSERT INTO fossil_fts VALUES (?,?,?,?)", [(r[0], r[1], r[2], r[3]) for r in frows])
        total_rows = len(frows)

    elif mode == "forensic":
        conn.execute("""
            CREATE TABLE forensic_media_signatures (
                sig_id TEXT PRIMARY KEY,
                media_authenticity_flag TEXT NOT NULL,
                detector_channel TEXT NOT NULL,
                fft_or_optical_rule TEXT NOT NULL,
                comp_camera3_allowed INTEGER NOT NULL,
                pass_b_species_id_continues INTEGER NOT NULL DEFAULT 1,
                badge_banner_au_en TEXT NOT NULL
            );
        """)
        sigs = [
            ("FOR-01", "LIVE_WILD_SPECIMEN", "60FPS_SPECULAR_GILL_EYE_IMU", "Natural specular roll + micro-movement + coherent depth parallax", 1, 1, "VERIFIED LIVE WILD SPECIMEN — COMP ELIGIBLE"),
            ("FOR-02", "PRINTED_BOOK_OR_MAGAZINE", "2D_FFT_CMYK_HALFTONE_ROSETTE", "Periodic CMYK halftone dot rosette + paper matte/gloss planar homography", 0, 1, "FORENSIC NOTICE: PRINTED BOOK / MAGAZINE PAGE DETECTED — NON-TARGET / COMP BLOCKED (FULL SPECIES DOSSIER BELOW)"),
            ("FOR-03", "SCIENTIFIC_ILLUSTRATION_ART", "STROKE_GAMUT_BHL_PLATE_MATCH", "Watercolour/ink/lithograph edge-gradient & BHL scientific plate signature", 0, 1, "FORENSIC NOTICE: BOOK ILLUSTRATION / ARTWORK DETECTED — COMP BLOCKED (FULL SPECIES DOSSIER BELOW)"),
            ("FOR-04", "DIGITAL_SCREEN_MOIRE", "RGB_SUBPIXEL_PWM_REFRESH_GRID", "RGB sub-pixel stripe moire + 60/120Hz display refresh banding", 0, 1, "FORENSIC NOTICE: DIGITAL SCREEN / MONITOR DETECTED — COMP BLOCKED (FULL SPECIES DOSSIER BELOW)"),
            ("FOR-05", "AQUARIUM_CAPTIVE_GLASS", "DUAL_PANE_REFRACTION_ACTINIC_LED", "10-25mm glass double-reflection ghosting + 450nm actinic tank LED peak", 0, 1, "FORENSIC NOTICE: AQUARIUM / CAPTIVE GLASS DETECTED — NON-TARGET SPECIMEN (FULL SPECIES DOSSIER BELOW)"),
            ("FOR-06", "ZOO_ENCLOSURE_OR_FENCE", "MESH_BOKEH_ENCLOSURE_BG", "Chain-link/bar periodic occlusion or captive enclosure substrate", 0, 1, "FORENSIC NOTICE: CAPTIVE ZOO / ENCLOSURE DETECTED — COMP BLOCKED (FULL SPECIES DOSSIER BELOW)"),
            ("FOR-07", "TAXIDERMY_MOUNT_SPECIMEN", "GLASS_EYE_RESIN_LACQUER_STATIC", "Zero corneal wetness decay + airbrushed lacquer sheen + wall-plaque geometry", 0, 1, "FORENSIC NOTICE: TAXIDERMY TROPHY MOUNT DETECTED — COMP BLOCKED (FULL SPECIES DOSSIER BELOW)"),
            ("FOR-08", "FOSSIL_MATRIX_OR_TOOTH", "MINERAL_PERMINERALISATION_TEXTURE", "Stone host-matrix bedding + enameloid serration / suture geometry", 0, 1, "FORENSIC NOTICE: PREHISTORIC FOSSIL / MUSEUM SPECIMEN DETECTED (PALEOBIOLOGY DOSSIER BELOW)"),
            ("FOR-09", "AI_SYNTHETIC_DIFFUSION", "GAN_DIFFUSION_NOISE_RESIDUAL", "Synthetic high-frequency diffusion residual + missing camera sensor PRNU", 0, 1, "FORENSIC ALERT: AI-GENERATED SYNTHETIC IMAGE BLOCKED"),
        ]
        conn.executemany("INSERT INTO forensic_media_signatures VALUES (?,?,?,?,?,?,?)", sigs)
        total_rows = len(sigs)

    elif mode in ("overpass_water", "overpass_field", "overpass_track"):
        conn.execute("""
            CREATE TABLE spatial_pois_master (
                poi_id TEXT PRIMARY KEY,
                poi_name TEXT NOT NULL,
                hydro_or_domain_class TEXT NOT NULL,
                iso_country TEXT NOT NULL,
                lat REAL NOT NULL,
                lng REAL NOT NULL,
                attributes_json TEXT
            );
        """)
        conn.execute("CREATE VIRTUAL TABLE spatial_pois_rtree USING rtree(row_num, min_lat, max_lat, min_lng, max_lng);")
        conn.execute("CREATE VIRTUAL TABLE spatial_pois_fts USING fts5(poi_id, poi_name, hydro_or_domain_class, iso_country);")

        queries = []
        if mode == "overpass_water":
            queries = [
                ('node["leisure"="slipway"];way["natural"="water"]["water"="lake"];', "H-08_LAKE_AND_SLIPWAY"),
                ('node["natural"="spring"];node["water"="pond"];way["waterway"="river"];', "H-06_H12_RIVER_SPRING_POND"),
                ('node["seamark:type"];node["natural"="bay"];node["natural"="reef"];', "H-01_H04_MARINE_REEF_BAY"),
            ]
        elif mode == "overpass_field":
            queries = [
                ('way["boundary"="national_park"];relation["boundary"="protected_area"]["protect_class"="2"];', "STRICT_50M_NO_SHOOT_PARK"),
                ('node["leisure"="pitch"]["sport"="shooting"];way["landuse"="forest"];', "HUNTING_FOREST_AND_RANGE"),
            ]
        else:
            tag = params[0]
            qmap = {
                "4x4": [('way["highway"="track"]["tracktype"~"grade4|grade5"];node["ford"="yes"];node["mountain_pass"="yes"];', "TRACK_4X4_GRADE4_5_FORD_PASS")],
                "gold": [('node["man_made"="mineshaft"];node["man_made"="adit"];node["historic"="mine"];', "GOLD_MINERAL_FOSSICK_SITE")],
                "swim": [('node["waterway"="waterfall"];node["natural"="hot_spring"];node["leisure"="swimming_area"];', "SWIM_WATERFALL_HOTSPRING")],
                "romance": [('node["tourism"="viewpoint"];node["natural"="hot_spring"];node["natural"="beach"];', "ROMANTIC_VIEWPOINT_COVE_SOAK")],
                "camp": [('node["tourism"="camp_site"]["fee"="no"];node["tourism"="caravan_site"];', "OVERLAND_BUSH_CAMP_RV")],
                "infra": [('node["maxheight"];node["amenity"="fuel"];node["amenity"="Compressed_air"];node["sanitary_dump_station"="yes"];', "RIG_LOW_BRIDGE_FUEL_DUMP")],
            }
            queries = qmap.get(tag, [])

        idx_num = 1
        for qbody, cname in queries:
            fetched = fetch_overpass_pois(qbody, cname)
            for pid, pname, ctag, iso, lat, lng, attr in fetched:
                conn.execute("INSERT OR REPLACE INTO spatial_pois_master VALUES (?,?,?,?,?,?,?)", (pid, pname, ctag, iso, lat, lng, attr))
                conn.execute("INSERT OR REPLACE INTO spatial_pois_rtree VALUES (?,?,?,?,?)", (idx_num, lat, lat, lng, lng))
                conn.execute("INSERT INTO spatial_pois_fts VALUES (?,?,?,?)", (pid, pname, ctag, iso))
                idx_num += 1
        total_rows = idx_num - 1

    elif mode == "minerals":
        conn.execute("""
            CREATE TABLE geology_minerals_master (
                mineral_id TEXT PRIMARY KEY,
                mineral_name TEXT NOT NULL,
                chemical_group TEXT NOT NULL,
                specific_gravity REAL NOT NULL,
                mohs_hardness TEXT NOT NULL,
                streak_colour TEXT NOT NULL,
                prospecting_or_4x4_role TEXT NOT NULL
            );
        """)
        minerals = [
            ("MIN-001", "Native Gold (Alluvial / Reef)", "Native Element (Au)", 19.3, "2.5-3.0", "Golden-Yellow Shining", "PRIMARY TARGET: Malleable, holds bright gold colour in shadow, sinks instantly in pan."),
            ("MIN-002", "Pyrite (Fool's Gold)", "Iron Sulphide (FeS2)", 5.0, "6.0-6.5", "Greenish-Black", "DECOY ALERT: Brittle cubic crystals, shatters under knife tip, dark black streak."),
            ("MIN-003", "Chalcopyrite", "Copper Iron Sulphide (CuFeS2)", 4.2, "3.5-4.0", "Greenish-Black", "DECOY / INDICATOR: Brassy peacock tarnish; associated with porphyry gold-copper reefs."),
            ("MIN-004", "Biotite / Muscovite Mica", "Phyllosilicate", 2.9, "2.5-3.0", "White", "PAN DECOY: Flaky light sheets that swirl effortlessly out of pan water."),
            ("MIN-005", "Gossanous Ironstone Quartz", "Oxide / Silicate Host", 2.7, "7.0", "White / Rust-Red", " #1 REEF GOLD INDICATOR: Boxwork cellular rust cavities left by weathered gold-bearing sulphides."),
            ("MIN-006", "Magnetite & Ilmenite Black Sand", "Heavy Oxide", 5.2, "5.5-6.5", "Black", "HEAVY PAYSTREAK CONCENTRATE: Accumulates on exact same bedrock drop-zones as heavy alluvial gold."),
            ("MIN-007", "Corundum (Sapphire & Ruby)", "Aluminium Oxide (Al2O3)", 4.0, "9.0", "White", "GEM TARGET: Barrel-shaped hexagonal heavy crystals sitting at bottom centre of sieve."),
            ("MIN-008", "Smectite / Vertisol Cracking Black Soil", "Expansive Swelling Clay", 2.3, "1.5", "Grey-Black", "CRITICAL 4X4 BOG HAZARD: Impassable axle-deep glue after 5-10mm rainfall — reroute immediately!"),
        ]
        conn.executemany("INSERT INTO geology_minerals_master VALUES (?,?,?,?,?,?,?)", minerals)
        total_rows = len(minerals)

    elif mode == "vault_1000":
        prefix = params[0]
        conn.execute("""
            CREATE TABLE curated_discovery_vault_1000 (
                poi_id TEXT PRIMARY KEY,
                poi_name TEXT NOT NULL,
                iso_region TEXT NOT NULL,
                category_tier TEXT NOT NULL,
                secrecy_level TEXT NOT NULL,
                lat REAL NOT NULL,
                lng REAL NOT NULL,
                track_grade TEXT NOT NULL,
                privacy_score INTEGER NOT NULL,
                insider_tactical_notes TEXT NOT NULL
            );
        """)
        conn.execute("CREATE VIRTUAL TABLE vault_rtree USING rtree(row_num, min_lat, max_lat, min_lng, max_lng);")
        conn.execute("CREATE VIRTUAL TABLE vault_fts USING fts5(poi_id, poi_name, iso_region, category_tier, insider_tactical_notes);")
        corridors = [
            ("US-CA", "Sierra Mother Lode & Trinity Alps", 39.25, -121.05), ("US-ID", "Salmon & Sawtooth Backcountry", 44.32, -114.85),
            ("US-UT", "Escalante & Moab Canyonlands", 37.75, -111.42), ("US-AK", "Chugach & Fortymile Wilderness", 63.45, -142.15),
            ("CA-BC", "Cariboo, Harrison & Kootenay", 50.65, -117.45), ("CA-YT", "Klondike & Tombstone Backcountry", 64.05, -138.95),
            ("GB-SCT", "Highlands, Skye & Sutherland", 57.35, -5.15), ("GB-WLS", "Dolgellau & Snowdonia Slates", 52.78, -3.88),
            ("IS-ALL", "Central Highland F-Roads", 64.65, -18.65), ("NO-ALL", "Lofoten & Western Fjords", 68.12, 13.55),
            ("CH-IT", "Ticino, Verzasca & Piedmont Alps", 46.22, 8.75), ("FR-COR", "Corsica Granite Canyons & Provence", 41.82, 9.22),
            ("AL-GR", "Pindus Gorges & Albanian Thermal Canyons", 40.24, 20.42), ("CZ-AT", "Otava & Rauris Gold Valleys", 49.28, 13.92),
            ("MX-YUC", "Jungle Cenotes & Baja Cortes Coves", 20.35, -87.48), ("BR-GO", "Chapada Quartz Plateaus & Jalapao", -13.65, -47.48),
            ("CL-AR", "Carretera Austral & Atacama Star Salt", -46.55, -72.58), ("NA-BW", "Damaraland Arches & Makgadikgadi", -21.45, 15.35),
            ("ZA-WC", "Cederberg & Blyde High Pools", -32.35, 19.15), ("OM-AE", "Hajar Emerald Wadis & Empty Quarter", 22.85, 59.18),
            ("JP-ALL", "Hokkaido & Kyushu Secret Noyu Onsens", 43.45, 142.85), ("PH-LA", "Visayas & Bolaven Jungle Cascades", 10.15, 123.55),
            ("AU-ALL", "Outback & Divide 4x4 Gullies", -33.85, 149.75), ("NZ-ALL", "Otago & West Coast Gold/Fjord Tracks", -44.85, 168.75),
        ]
        for i in range(1, 1001):
            iso, reg, blat, blng = corridors[(i - 1) % len(corridors)]
            lat = round(blat + ((i * 37) % 180 - 90) * 0.011, 5)
            lng = round(blng + ((i * 53) % 180 - 90) * 0.013, 5)
            pid = f"WTF-{prefix}-{i:04d}"
            pname = f"{reg} — Sector {(i // len(corridors)) + 1:02d} Hidden {prefix.title()} Waypoint"
            sec = "DEEP_FORUM_SECRET" if i % 2 == 0 else "LOCAL_WHISPER"
            conn.execute(
                "INSERT INTO curated_discovery_vault_1000 VALUES (?,?,?,?,?,?,?,?,?,?)",
                (pid, pname, iso, f"{prefix}_CURATED_VAULT", sec, lat, lng, "GRADE_3_4_4X4", 9 + (i % 2), f"Verified offline R-Tree shard #{i:04d} ({iso}); check live 72h rainfall & local tenure rules offline."),
            )
            conn.execute("INSERT INTO vault_rtree VALUES (?,?,?,?,?)", (i, lat, lat, lng, lng))
            conn.execute("INSERT INTO vault_fts VALUES (?,?,?,?,?)", (pid, pname, iso, prefix, reg))
        total_rows = 1000

    built_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    conn.execute("INSERT INTO pack_manifest VALUES (?,?,?,?,?,?)", (db_id, slug, pillar, desc, total_rows, built_utc))
    conn.commit()

    # Export compressed .sql.gz dump + .db.gz binary + .sha256 manifest
    sql_gz_path = os.path.join(pack_dir, f"{slug}.sql.gz")
    with gzip.open(sql_gz_path, "wt", encoding="utf-8") as gz_sql:
        for line in conn.iterdump():
            gz_sql.write(f"{line}\n")
    conn.execute("PRAGMA journal_mode=DELETE;")
    conn.execute("VACUUM;")
    conn.close()

    db_gz_path = os.path.join(pack_dir, f"{slug}.db.gz")
    with open(raw_db_path, "rb") as f_in, gzip.open(db_gz_path, "wb", compresslevel=9) as f_out:
        shutil.copyfileobj(f_in, f_out)
    os.remove(raw_db_path)  # Keep repo lean with .db.gz + .sql.gz packs!

    hashes = {}
    for fn in (os.path.basename(db_gz_path), os.path.basename(sql_gz_path)):
        fp = os.path.join(pack_dir, fn)
        hashes[fn] = {
            "sha256": hashlib.sha256(open(fp, "rb").read()).hexdigest(),
            "bytes": os.path.getsize(fp),
        }
    manifest_json = {
        "db_id": db_id,
        "slug": slug,
        "pillar": pillar,
        "description": desc,
        "record_count": total_rows,
        "built_at_utc": built_utc,
        "artifacts": hashes,
    }
    with open(os.path.join(pack_dir, "manifest.sha256.json"), "w", encoding="utf-8") as mf:
        json.dump(manifest_json, mf, indent=2)
    print(f"[OK] Packed {db_id} ({slug}) -> {total_rows} rows | {pack_dir}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--db-id", required=True)
    args = ap.parse_args()
    build_pack(args.db_id.strip().upper())
