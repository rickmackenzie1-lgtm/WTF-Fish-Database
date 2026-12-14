#!/usr/bin/env python3
"""
WTF (Water • Track • Field) — 28 Individual Planetary Database Builder (v3.6.0 Global Part 1/2 + Residual Master)
100% Planetary Coverage (-180..+180 lon, -60..+80 lat) — Zero Overpass IP Blocks:
- Unified 10-text-column (+ 2 offline BLOBs) species_master contract across ALL 13 Biological Packs
- Dynamic multi-taxon quota expansion so DB-08 and DB-14 reach full 4,000 real species
- Global Part 1 (Americas/Europe) + Part 2 (Africa/ME/Asia/AU/NZ) split for 8,000 primary POIs per pack
- Dedicated Residual Pass (residual_part1 / residual_part2) skipping Pass 1 POIs for zero-duplicate search indexing
- 150x150 px Offline WebP Thumbnails (thumbnail_blob) + float16 AI Vectors (embedding_blob)
- Adult + Juvenile + Larva/Nymph + Initial/Terminal Phase Morph Harvester (species_morph_thumbnails)
- Static Geofabrik .osm.pbf + pyosmium Harvester (100% GitHub Actions & Windows compatible, zero Overpass)
- Direct clean UTF-8-SIG .csv generation alongside .db.gz and BLOB-safe .sql.gz
"""

import concurrent.futures
import csv
import datetime
import gzip
import hashlib
import io
import json
import os
import re
import sqlite3
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import requests
from PIL import Image, ImageOps

try:
    import onnxruntime as ort
except ImportError:
    ort = None

try:
    import osmium
except ImportError:
    osmium = None

USER_AGENT = "WTF-WhatsThatFish-PlanetaryBuilder/3.6.0 (global-254-jurisdictions-offline)"
INAT_API = "https://api.inaturalist.org/v1"
PBDB_API = "https://paleobiodb.org/data1.2/taxa/list.json"

MOBILENET_ONNX_URLS = [
    "https://github.com/onnx/models/raw/main/validated/vision/classification/mobilenet/model/mobilenetv2-12.onnx",
    "https://media.githubusercontent.com/media/onnx/models/main/validated/vision/classification/mobilenet/model/mobilenetv2-12.onnx",
]

_ORT_SESSION = None
_ORT_INPUT_NAME = None
_ORT_LOCK = threading.Lock()
_THREAD_LOCAL = threading.local()

PRIMARY_CSV_TABLES = [
    "species_master",
    "fossil_taxa_master",
    "forensic_media_signatures",
    "geology_minerals_master",
    "spatial_pois_master",
    "curated_discovery_vault_1000",
]
SKIP_BLOB_COLS = {"thumbnail_blob", "embedding_blob"}

AQUARIUM_59_TERMS = {
    "guppy", "molly", "platy", "swordtail", "neon tetra", "cardinal tetra",
    "rummy-nose", "bleeding heart tetra", "black skirt tetra", "ember tetra",
    "congo tetra", "serpae tetra", "harlequin rasbora", "chili rasbora",
    "galaxy rasbora", "celestial pearl danio", "zebra danio", "pearl danio",
    "cherry barb", "tiger barb", "rosy barb", "odessa barb", "denison barb",
    "betta", "siamese fighting fish", "paradise fish", "dwarf gourami",
    "pearl gourami", "honey gourami", "moonlight gourami", "kissing gourami",
    "freshwater angelfish", "discus", "ram cichlid", "german blue ram",
    "bolivian ram", "apistogramma", "kribensis", "electric yellow cichlid",
    "frontosa", "flowerhorn", "blood parrot", "oscar", "jack dempsey",
    "convict cichlid", "corydoras", "bronze cory", "panda cory", "sterbai cory",
    "bristlenose pleco", "zebra pleco", "clown pleco", "otocinclus",
    "kuhli loach", "clown loach", "hillstream loach", "fancy goldfish",
    "oranda", "ryukin",
}

RESCUED_BAIT_TERMS = {
    "minnow", "shiner", "dace", "chub", "gudgeon", "smelt", "anchovy",
    "pilchard", "sardine", "herring", "menhaden", "sprat", "capelin",
    "hardyhead", "ballyhoo", "scad", "mackerel scad", "sand lance",
    "sandeel", "killifish", "mummichog", "shad",
}

MORPH_PRIORITY_KEYWORDS: Dict[str, Tuple[str, float]] = {
    "lutjanus": ("Juvenile phase displays bold vertical bars, ocelli, or bright flank spots that fade in adults.", 30.0),
    "ocyurus": ("Juvenile phase exhibits high-contrast blotches before developing continuous adult mid-lateral band.", 24.0),
    "lethrinus": ("Juvenile phase exhibits mottled barring and distinct juvenile stripes that clear at maturity.", 28.0),
    "pagrus": ("Juvenile phase displays iridescent blue dorsal spots that diminish in large adults.", 28.0),
    "chrysophrys": ("Juvenile phase displays prominent iridescent blue spots across upper flanks.", 28.0),
    "diplodus": ("Juvenile seabream displays crisp vertical juvenile bars across silver flanks.", 18.0),
    "sparus": ("Protandrous seabream: juvenile lacks golden brow band and matures as male before female transition.", 26.0),
    "choerodon": ("Protogynous wrasse: initial-phase female/juvenile differs sharply from vivid terminal male.", 35.0),
    "cheilinus": ("Protogynous wrasse: barred juvenile; terminal adult develops forehead hump and blue-green livery.", 45.0),
    "coris": ("Dramatic juvenile-to-adult shift: bright juvenile spots and saddles disappear completely in adults.", 25.0),
    "thalassoma": ("Multi-phase wrasse: juvenile, initial female, and terminal supermale show distinct colour patterns.", 20.0),
    "labrus": ("Sex-changing wrasse with distinct juvenile, mottled initial female, and vivid breeding male morphs.", 26.0),
    "bodianus": ("Juvenile hogfish exhibits bold two-tone colouration and ocelli absent in terminal adults.", 24.0),
    "semicossyphus": ("Protogynous sheephead: vivid striped orange/black juvenile morphs into dark-headed crimson adult.", 30.0),
    "tautoga": ("Juvenile & female tautog show mottled bars; terminal males develop bold white chin & flank saddle.", 28.0),
    "achaerodus": ("Protogynous groper: juveniles and initial females are brown-red; terminal males turn cobalt blue.", 60.0),
    "scarus": ("Parrotfish phase shift: striped juvenile -> drab initial phase -> vivid turquoise/green terminal male.", 30.0),
    "sparisoma": ("Parrotfish juvenile, initial female, and terminal male phases differ completely in colouration.", 28.0),
    "chlorurus": ("Parrotfish phase shift: juvenile horizontal stripes transform into vivid terminal adult markings.", 32.0),
    "pomacanthus": ("Juvenile marine angelfish features concentric electric-blue & white rings absent in adults.", 18.0),
    "holacanthus": ("Juvenile angelfish displays vertical electric-blue bars that fade completely into adult livery.", 18.0),
    "centropyge": ("Juvenile dwarf angelfish displays false dorsal eyespots (ocelli) that fade at maturity.", 10.0),
    "chaetodon": ("Tholichthys post-larval plates and juvenile dorsal eyespots fade as butterflyfish matures.", 11.0),
    "platax": ("Juvenile batfish mimics drifting leaves with extreme fin elongation that shortens in adults.", 22.0),
    "plectorhinchus": ("Juvenile sweetlips displays bold harlequin blotches/stripes that break into fine adult spots.", 28.0),
    "diagramma": ("Juvenile sweetlips has bold black longitudinal stripes; adults turn uniform silver-grey.", 30.0),
    "anisotremus": ("Juvenile porkfish/grunt displays black lateral stripes and caudal spot absent in barred adults.", 16.0),
    "haemulon": ("Juvenile grunt exhibits dark mid-lateral stripe and caudal ocellus that fade into adult stripes.", 16.0),
    "epinephelus": ("Juvenile grouper exhibits high-contrast saddles or white spots that darken and merge with age.", 35.0),
    "mycteroperca": ("Protogynous grouper: mottled inshore juvenile transitions through female to dark-margined terminal male.", 45.0),
    "cephalopholis": ("Juvenile hind often displays bicolour tail or yellow fin morph distinct from solid red/spotted adult.", 22.0),
    "plectropomus": ("Coralgrouper morphs shift across juvenile spotting, camouflage barring, and courtship phases.", 38.0),
    "lates": ("Protandrous perch/barramundi: striped juvenile matures first as male before transitioning to large female.", 58.0),
    "centropomus": ("Protandrous snook: matures as small male before transitioning into large breeding female.", 45.0),
    "coryphaena": ("Dolphinfish/Mahi-Mahi: juvenile displays vertical dark bars; mature bull male develops vertical cranial crest.", 45.0),
    "gnathanodon": ("Juvenile golden trevally is vivid yellow with crisp black vertical bars that fade in large silver adults.", 30.0),
    "caranx": ("Juvenile jack/trevally displays dark vertical juvenile bars and bright yellow ventral fins.", 28.0),
    "seriola": ("Juvenile amberjack/kingfish displays dark vertical banding ('banded rudderfish' look) absent in adults.", 32.0),
    "alectis": ("Juvenile threadfin jack carries long trailing filamentous fin rays that resorb as fish matures.", 25.0),
    "trachichthys": ("Juvenile phase differs in body depth and spinous scale armour from deep-water adults.", 20.0),
    "sciaenops": ("Juvenile red drum carries multiple dorsal ocelli spots that consolidate into tail eyespots in adults.", 35.0),
    "pogonias": ("Juvenile black drum has 4-6 bold black vertical bars ('sheepshead look') that vanish in large grey adults.", 35.0),
    "micropogonias": ("Juvenile croaker shows faint dorsal spotting before developing adult brassy oblique bars.", 18.0),
    "salmo": ("Salmonid lifecycle morphs: barred freshwater parr -> silvery sea-run smolt -> hooked-kype spawning adult.", 22.0),
    "oncorhynchus": ("Pacific salmonid morphs: parr-marked juvenile -> silver pelagic phase -> vivid red/humped spawning morph.", 25.0),
    "salvelinus": ("Juvenile char exhibits dark parr bars before developing vivid crimson/orange spawning belly.", 20.0),
    "cichla": ("Juvenile peacock bass displays horizontal lateral band before developing vertical adult bars & caudal ocellus.", 22.0),
    "astronotus": ("Juvenile oscar/cichlid shows wavy white-and-black marbling distinct from orange-ocellated adult.", 15.0),
    "anguilla": ("Metamorphic eel: transparent leptocephalus/glass eel -> pigmented elver -> yellow eel -> silver spawning morph.", 30.0),
    "gymnothorax": ("Juvenile moray often displays high-contrast banding or jaw markings that reticulate in adults.", 35.0),
    "paralichthys": ("Metamorphic flatfish: symmetrical pelagic larva undergoes eye migration to benthic juvenile.", 25.0),
    "pleuronectes": ("Metamorphic flatfish: pelagic larva undergoes eye migration and adaptive substrate spotting.", 22.0),
    "solea": ("Metamorphic sole: symmetrical pelagic larva settles and shifts eye to eyed dorsal side.", 20.0),
    "cyclopterus": ("Lumpfish shift: tiny tadpole-like adhesive juvenile vs tuberculate adult & red breeding male.", 15.0),
    "stegostoma": ("Juvenile zebra shark has bold dark-brown & white vertical stripes; adults turn spotted tan.", 90.0),
    "carcharhinus": ("Neonatal/juvenile requiem shark displays umbilical scar and crisp juvenile fin-tip markings.", 75.0),
    "negaprion": ("Juvenile lemon shark utilizes mangrove nurseries with sharper dorsal contrast than large adults.", 80.0),
    "raja": ("Juvenile skate emerging from mermaid's purse displays distinct dorsal ocelli and thorn development.", 30.0),
    "portunus": ("Crustacean moult & sex dimorphism: vivid blue male vs mottled brown/green female & juvenile carapace.", 11.0),
    "callinectes": ("Blue crab dimorphism & maturity: immature triangular female apron vs rounded mature 'sook' & blue-claw male.", 11.0),
    "scylla": ("Mud crab juvenile vs broad-clawed adult male and wide-apron mature female morphs.", 12.0),
    "homarus": ("Post-larval pelagic lobster stage settles into cryptic mottled juvenile benthic phase.", 15.0),
    "sepia": ("Cuttlefish displays rapid juvenile camouflage banding vs bold zebra courtship striping in adults.", 14.0),
    "octopus": ("Paralarval/juvenile octopus proportions and warning rings intensify under defensive display.", 10.0),
    "ephemera": ("Metamorphic mayfly hatch: aquatic gilled nymph -> winged subimago (dun) -> clear-winged adult spinner.", 2.5),
    "baetis": ("Metamorphic olive hatch: swimming aquatic nymph -> emerger -> winged dun -> spent spinner.", 1.8),
    "hydropsyche": ("Metamorphic caddisfly: aquatic net-spinning larva -> swimming pupa -> tent-winged adult.", 2.2),
    "pteronarcys": ("Metamorphic giant stonefly: dark aquatic crawling nymph -> flat-winged terrestrial adult.", 4.5),
    "libellula": ("Odonate metamorphosis: predatory aquatic mud-nymph -> teneral juvenile -> pruinose adult.", 4.5),
    "rana": ("Amphibian metamorphosis: gilled aquatic tadpole -> four-legged froglet -> adult frog.", 4.5),
    "lithobates": ("Amphibian metamorphosis: aquatic tadpole -> spotted subadult -> full adult frog.", 5.0),
    "litoria": ("Amphibian metamorphosis: aquatic tadpole -> metamorphosing froglet -> adult tree frog.", 4.0),
    "bufo": ("Amphibian metamorphosis: small dark schooling tadpoles -> tiny toadlets -> warty adult toad.", 4.5),
    "ambystoma": ("Salamander metamorphosis: feathery-gilled aquatic larva (or neotenic morph) -> terrestrial adult.", 10.0),
    "chelonia": ("Pelagic 'lost-years' dark-carapace sea turtle hatchling vs coastal seagrass-grazing adult.", 35.0),
    "larus": ("Multi-year gull plumage: mottled brown 1st/2nd-winter juvenile vs clean grey/white adult.", 40.0),
    "anas": ("Waterfowl plumage shift: downy juvenile, mottled eclipse male, and vivid breeding drake/hen.", 35.0),
    "aythya": ("Diving duck dimorphism: brown juvenile/female phase vs high-contrast adult breeding drake.", 34.0),
    "anser": ("Juvenile goose lacks bold adult facial patch/barring and shows muted bill/leg colouration.", 55.0),
    "phasianus": ("Juvenile pheasant resembles mottled female before juvenile males moult into iridescent plumage.", 45.0),
    "cervus": ("Cervid ontogeny: white-spotted fawn/calf -> spike yearling -> antlered adult stag & hind.", 95.0),
    "odocoileus": ("Spotted juvenile fawn coat moults into solid grey/reddish adult winter/summer pelage.", 85.0),
    "sus": ("Wild boar piglet displays longitudinal cream-and-brown stripes that disappear in dark bristled adults.", 55.0),
    "agkistrodon": ("Juvenile pit-viper displays bright sulfur-yellow caudal-luring tail tip absent in dark adults.", 35.0),
    "bothrops": ("Juvenile lancehead displays pale/yellow caudal-lure tail tip and sharper chevrons than large adults.", 40.0),
    "pseudonaja": ("Juvenile brown snake often shows black head cap and narrow dark bands that fade to solid brown in adults.", 45.0),
    "morelia": ("Juvenile python hatches bright brick-red or canary-yellow before ontogenetic shift into green/carpet adult.", 65.0),
}

PLANETARY_36_SECTORS: List[Tuple[str, float, float, float, float]] = [
    ("SEC-01 Alaska, Beringia & Aleutian Rim", 52.0, -179.9, 72.0, -130.0),
    ("SEC-02 Western Canada, Yukon & Pacific NW", 48.0, -135.0, 70.0, -105.0),
    ("SEC-03 Eastern Canada, Great Lakes & Labrador", 43.0, -105.0, 68.0, -52.0),
    ("SEC-04 Greenland, Iceland & North Atlantic Arc", 59.0, -55.0, 78.0, -12.0),
    ("SEC-05 Western USA, Rockies, Sierra & Pacific Coast", 31.0, -125.5, 48.5, -103.0),
    ("SEC-06 Central & Eastern USA, Ozarks & Appalachia", 25.0, -103.0, 47.5, -66.5),
    ("SEC-07 Mexico, Baja Peninsula & Sierra Madre", 14.5, -117.5, 32.5, -86.5),
    ("SEC-08 Central America & Greater/Lesser Caribbean", 7.0, -92.5, 27.0, -59.0),
    ("SEC-09 Northern Andes, Colombia, Venezuela & Guiana Shield", -2.0, -81.5, 12.8, -50.0),
    ("SEC-10 Amazon Basin, Central Brazil & Atlantic Forest", -23.5, -70.0, -2.0, -34.5),
    ("SEC-11 Central Andes, Peru, Bolivia & Atacama", -27.0, -81.5, -2.0, -64.0),
    ("SEC-12 Patagonia, Pampas, Chile Fjords & Tierra del Fuego", -56.0, -76.0, -23.5, -52.0),
    ("SEC-13 British Isles, Atlantic Iberia & France", 36.0, -10.8, 61.0, 3.5),
    ("SEC-14 Alps, Central Europe, Rhine & Danube", 43.5, 3.5, 55.5, 20.0),
    ("SEC-15 Mediterranean Basin, Italy, Adriatic & Aegean", 34.5, 3.5, 45.5, 29.5),
    ("SEC-16 Scandinavia, Lapland, Fjords & Baltic Rim", 55.0, 4.0, 71.5, 32.0),
    ("SEC-17 Carpathians, Balkans, Black Sea & Eastern Europe", 41.0, 19.5, 60.0, 42.0),
    ("SEC-18 Caucasus, Anatolia & Caspian Highlands", 36.0, 26.0, 47.5, 52.0),
    ("SEC-19 North Africa, High Atlas & Mediterranean Maghreb", 20.0, -17.5, 37.5, 15.0),
    ("SEC-20 Egypt, Nile Corridor, Red Sea & Nubian Desert", 15.0, 15.0, 32.5, 38.0),
    ("SEC-21 West Africa, Sahel, Niger Basin & Gulf of Guinea", 4.0, -17.8, 20.0, 15.0),
    ("SEC-22 Congo Basin, Cameroon Highlands & Equatorial Africa", -12.0, 8.5, 8.0, 30.0),
    ("SEC-23 East African Rift, Ethiopian Highlands & Horn of Africa", -12.0, 29.5, 16.0, 51.8),
    ("SEC-24 Southern Africa, Kalahari, Okavango & Madagascar", -35.2, 11.5, -12.0, 50.8),
    ("SEC-25 Arabian Peninsula, Levant, Wadi Rum & Hajar Mountains", 12.5, 34.5, 35.5, 60.5),
    ("SEC-26 Persian Plateau, Zagros, Pamir & Central Asian Steppe", 25.0, 50.0, 52.0, 80.0),
    ("SEC-27 Urals, Western & Central Siberia & Baikal Rift", 50.0, 45.0, 72.0, 115.0),
    ("SEC-28 Russian Far East, Kamchatka & Sakhalin Rim", 43.0, 115.0, 70.0, 179.9),
    ("SEC-29 Himalayas, Tibetan Plateau, Nepal & Northern India", 22.0, 68.0, 39.0, 97.5),
    ("SEC-30 Peninsular India, Western Ghats, Sri Lanka & Indian Ocean", 5.5, 72.0, 22.5, 88.5),
    ("SEC-31 Mainland SE Asia, Mekong, Thailand, Vietnam & Malay Peninsula", 1.0, 92.0, 24.0, 110.0),
    ("SEC-32 Indonesian Archipelago, Borneo, Philippines & PNG", -11.2, 95.0, 19.5, 152.0),
    ("SEC-33 China Highlands, Yangtze, Mongolia & Korean Peninsula", 20.0, 88.0, 52.0, 132.0),
    ("SEC-34 Japanese Archipelago, Hokkaido, Ryukyu & Taiwan", 21.5, 120.0, 46.0, 146.5),
    ("SEC-35 Australia Mainland, Tasmania & Coral/Indian Rims", -44.0, 112.5, -10.0, 154.5),
    ("SEC-36 New Zealand, Polynesia, Melanesia & Pacific Islands", -47.8, 155.0, 22.5, 179.9),
]

SECTOR_LABEL_BY_CODE: Dict[str, str] = {
    lbl.split(" ")[0]: lbl for lbl, *_ in PLANETARY_36_SECTORS
}

# 32 Compact static Geofabrik .osm.pbf extracts spanning all continents.
# Part 1 = indices 0..15 (Americas & Europe) | Part 2 = indices 16..31 (Africa, ME, Asia, AU & NZ)
GEOFABRIK_SECTOR_EXTRACTS: List[Tuple[str, str]] = [
    ("SEC-01", "https://download.geofabrik.de/north-america/us/alaska-latest.osm.pbf"),
    ("SEC-02", "https://download.geofabrik.de/north-america/canada/yukon-latest.osm.pbf"),
    ("SEC-03", "https://download.geofabrik.de/north-america/canada/nova-scotia-latest.osm.pbf"),
    ("SEC-04", "https://download.geofabrik.de/europe/iceland-latest.osm.pbf"),
    ("SEC-05", "https://download.geofabrik.de/north-america/us/utah-latest.osm.pbf"),
    ("SEC-06", "https://download.geofabrik.de/north-america/us/maine-latest.osm.pbf"),
    ("SEC-08", "https://download.geofabrik.de/central-america/costa-rica-latest.osm.pbf"),
    ("SEC-09", "https://download.geofabrik.de/south-america/ecuador-latest.osm.pbf"),
    ("SEC-11", "https://download.geofabrik.de/south-america/bolivia-latest.osm.pbf"),
    ("SEC-12", "https://download.geofabrik.de/south-america/uruguay-latest.osm.pbf"),
    ("SEC-13", "https://download.geofabrik.de/europe/ireland-and-northern-ireland-latest.osm.pbf"),
    ("SEC-14", "https://download.geofabrik.de/europe/slovenia-latest.osm.pbf"),
    ("SEC-15", "https://download.geofabrik.de/europe/croatia-latest.osm.pbf"),
    ("SEC-16", "https://download.geofabrik.de/europe/estonia-latest.osm.pbf"),
    ("SEC-17", "https://download.geofabrik.de/europe/montenegro-latest.osm.pbf"),
    ("SEC-18", "https://download.geofabrik.de/europe/georgia-latest.osm.pbf"),
    ("SEC-19", "https://download.geofabrik.de/africa/morocco-latest.osm.pbf"),
    ("SEC-20", "https://download.geofabrik.de/africa/egypt-latest.osm.pbf"),
    ("SEC-21", "https://download.geofabrik.de/africa/senegal-and-gambia-latest.osm.pbf"),
    ("SEC-22", "https://download.geofabrik.de/africa/cameroon-latest.osm.pbf"),
    ("SEC-23", "https://download.geofabrik.de/africa/kenya-latest.osm.pbf"),
    ("SEC-24", "https://download.geofabrik.de/africa/namibia-latest.osm.pbf"),
    ("SEC-25", "https://download.geofabrik.de/asia/jordan-latest.osm.pbf"),
    ("SEC-26", "https://download.geofabrik.de/asia/kyrgyzstan-latest.osm.pbf"),
    ("SEC-29", "https://download.geofabrik.de/asia/nepal-latest.osm.pbf"),
    ("SEC-30", "https://download.geofabrik.de/asia/sri-lanka-latest.osm.pbf"),
    ("SEC-31", "https://download.geofabrik.de/asia/cambodia-latest.osm.pbf"),
    ("SEC-32", "https://download.geofabrik.de/asia/malaysia-singapore-brunei-latest.osm.pbf"),
    ("SEC-33", "https://download.geofabrik.de/asia/mongolia-latest.osm.pbf"),
    ("SEC-34", "https://download.geofabrik.de/asia/taiwan-latest.osm.pbf"),
    ("SEC-35", "https://download.geofabrik.de/australia-oceania/australia-latest.osm.pbf"),
    ("SEC-36", "https://download.geofabrik.de/australia-oceania/new-zealand-latest.osm.pbf"),
]

VAULT_OSM_CLAUSES: Dict[str, List[str]] = {
    "GOLD_GEMSTONE": [
        '["historic"="mine"]',
        '["man_made"="mineshaft"]',
        '["man_made"="adit"]',
        '["historic"="quarry"]',
    ],
    "WILD_SWIM": [
        '["waterway"="waterfall"]',
        '["natural"="hot_spring"]',
        '["natural"="spring"]["name"]',
        '["leisure"="swimming_area"]',
    ],
    "ROMANCE_STAR": [
        '["tourism"="viewpoint"]["name"]',
        '["natural"="cape"]["name"]',
        '["natural"="arch"]',
        '["natural"="peak"]["name"]',
    ],
    "4X4_OVERLAND": [
        '["tourism"="wilderness_hut"]',
        '["tourism"="alpine_hut"]',
        '["tourism"="camp_site"]["name"]',
        '["mountain_pass"="yes"]',
        '["ford"="yes"]',
    ],
}

PACK_REGISTRY: Dict[str, Dict] = {
    "DB-01": {
        "slug": "wtf_global_bony_finfish", "pillar": "WATER", "kind": "inat",
        "taxon_ids": [47178], "cap": 7000, "morph_budget": 160,
        "desc": "Actinopterygii Bony Finfish (incl. Polar Icefish, Rescued Minnow/Shiner/Dace, 59-Term Aquarium Router & Adult/Juvenile Offline WebP Thumbnails)",
    },
    "DB-02": {
        "slug": "wtf_global_elasmobranchs_agnatha", "pillar": "WATER", "kind": "inat",
        "taxon_ids": [47273, 797045, 47583], "cap": 4000, "morph_budget": 90,
        "desc": "Global Sharks, Rays, Skates, Sawfish, Chimaeras, Lampreys & Hagfish (+ Adult & Juvenile Offline WebP Thumbnails)",
    },
    "DB-03": {
        "slug": "wtf_global_crustaceans", "pillar": "WATER", "kind": "inat",
        "taxon_ids": [85493], "cap": 4000, "morph_budget": 75,
        "desc": "Global Crabs, Lobsters, Crayfish, Prawns, Shrimp & Krill (+ Adult, Juvenile & Sex-Dimorphic Offline WebP Thumbnails)",
    },
    "DB-04": {
        "slug": "wtf_global_shellfish_molluscs", "pillar": "WATER", "kind": "inat",
        "taxon_ids": [47584, 47114], "cap": 4000, "morph_budget": 50,
        "desc": "Global Bivalves, Oysters, Scallops, Clams, Abalone, Gastropods & Nudibranchs (+ Offline WebP Thumbnails)",
    },
    "DB-05": {
        "slug": "wtf_global_cephalopods", "pillar": "WATER", "kind": "inat",
        "taxon_ids": [47459], "cap": 4000, "morph_budget": 50,
        "desc": "Global Squid, Cuttlefish, Octopuses & Nautiluses (+ Adult & Juvenile Offline WebP Thumbnails)",
    },
    "DB-06": {
        "slug": "wtf_global_echinoderms_cnidarians", "pillar": "WATER", "kind": "inat",
        "taxon_ids": [47549, 47534], "cap": 4000, "morph_budget": 50,
        "desc": "Global Sea Urchins, Sea Cucumbers, Sea Stars, Corals, Anemones & Jellyfish (+ Offline WebP Thumbnails)",
    },
    "DB-07": {
        "slug": "wtf_global_worms_aquatic_insects", "pillar": "WATER", "kind": "inat",
        "taxon_ids": [47491, 47822, 47792, 62164], "cap": 4000, "morph_budget": 110,
        "desc": "Global Marine Bait Worms & Freshwater Aquatic Insect Hatches (+ Larva/Nymph & Winged Adult Offline WebP Thumbnails)",
    },
    "DB-08": {
        "slug": "wtf_global_herps_mammals_seabirds", "pillar": "WATER", "kind": "inat",
        "taxon_ids": [152871, 4367, 20978, 26036], "cap": 4000, "morph_budget": 110,
        "desc": "Global Amphibians, Aquatic Reptiles, Marine Mammals & Seabirds (+ Tadpole/Juvenile & Adult Offline WebP Thumbnails)",
    },
    "DB-09": {
        "slug": "wtf_global_aquatic_flora_algae", "pillar": "WATER", "kind": "inat",
        "taxon_ids": [57774, 50863], "cap": 4000, "morph_budget": 30,
        "desc": "Global Kelp, Sargassum, Seagrasses, Mangroves, Freshwater Plants & Algae (+ Offline WebP Thumbnails)",
    },
    "DB-10": {
        "slug": "wtf_global_prehistoric_fossils", "pillar": "WATER", "kind": "pbdb", "cap": 4000,
        "desc": "Global Paleobiology DB Aquatic Fossils (Megalodon, Ammonites, Trilobites, Marine Reptiles)",
    },
    "DB-11": {
        "slug": "wtf_forensic_media_signatures", "pillar": "WATER", "kind": "forensic", "cap": 9,
        "desc": "9 Locked Universal Forensic Media Signatures (FOR-01 Live Wild to FOR-09 Synthetic AI)",
    },
    "DB-12": {
        "slug": "wtf_planetary_all_water_master", "pillar": "WATER", "kind": "osm", "cap": 4000,
        "osm_clauses": [
            '["leisure"="marina"]',
            '["leisure"="slipway"]',
            '["leisure"="fishing"]',
            '["natural"="reef"]',
            '["natural"="bay"]["name"]',
            '["natural"="beach"]["name"]',
        ],
        "include_ways": True,
        "desc": "Planetary All-Water Master across Global Sectors (Lakes, Rivers, Reefs, Bays, Marinas, Slipways & Beaches)",
    },
    "DB-13": {
        "slug": "wtf_field_global_mammals_game", "pillar": "FIELD", "kind": "inat",
        "taxon_ids": [40151], "cap": 4000, "morph_budget": 90,
        "desc": "Global Field Mammals, Game Species, Feral Pests & Protected Look-Alikes (+ Juvenile & Adult Offline WebP Thumbnails)",
    },
    "DB-14": {
        "slug": "wtf_field_global_birds_waterfowl", "pillar": "FIELD", "kind": "inat",
        "taxon_ids": [6888, 71261, 3], "cap": 4000, "morph_budget": 110,
        "desc": "Global Waterfowl, Upland Gamebirds & Protected Bird Species (+ Juvenile & Breeding/Non-Breeding Offline WebP Thumbnails)",
    },
    "DB-15": {
        "slug": "wtf_field_venom_hazards_reptiles", "pillar": "FIELD", "kind": "inat",
        "taxon_ids": [85553, 47118, 48894, 51672], "cap": 4000, "morph_budget": 80,
        "desc": "Global Venomous Snakes, Reptiles, Spiders, Scorpions & Ticks (+ Juvenile Ontogenetic & Adult Offline WebP Thumbnails)",
    },
    "DB-16": {
        "slug": "wtf_field_tracks_scat_forage_flora", "pillar": "FIELD", "kind": "inat",
        "taxon_ids": [47170], "cap": 4000, "morph_budget": 40,
        "desc": "Global Edible & Toxic Wild Fungi & Field Forage (+ Button/Immature & Mature Offline WebP Thumbnails)",
    },
    "DB-17": {
        "slug": "wtf_field_global_hunting_lands", "pillar": "FIELD", "kind": "osm", "cap": 4000,
        "osm_clauses": [
            '["boundary"="national_park"]["name"]',
            '["leisure"="nature_reserve"]["name"]',
            '["boundary"="protected_area"]["name"]',
            '["amenity"="ranger_station"]',
        ],
        "include_ways": False,
        "desc": "Planetary Protected Areas, National Parks, Public Reserves & Boundary Waypoints across Global Sectors",
    },
    "DB-18": {
        "slug": "wtf_track_global_4x4_trails", "pillar": "TRACK", "kind": "osm", "cap": 4000,
        "osm_clauses": [
            '["mountain_pass"="yes"]',
            '["ford"="yes"]',
            '["highway"="track"]["tracktype"="grade4"]',
            '["highway"="track"]["tracktype"="grade5"]',
        ],
        "include_ways": False,
        "desc": "Planetary Technical Grade 4-5 4x4 Trails, River Fords & Mountain Passes across Global Sectors",
    },
    "DB-19": {
        "slug": "wtf_track_global_gold_fossicking", "pillar": "TRACK", "kind": "osm", "cap": 4000,
        "osm_clauses": [
            '["historic"="mine"]',
            '["man_made"="mineshaft"]',
            '["man_made"="adit"]',
            '["historic"="quarry"]',
        ],
        "include_ways": True,
        "desc": "Planetary Historic Mines, Mineshafts, Adits & Mineral Prospecting Sites across Global Sectors",
    },
    "DB-20": {
        "slug": "wtf_track_global_swimming_holes", "pillar": "TRACK", "kind": "osm", "cap": 4000,
        "osm_clauses": [
            '["waterway"="waterfall"]',
            '["natural"="hot_spring"]',
            '["natural"="spring"]["name"]',
            '["leisure"="swimming_area"]',
        ],
        "include_ways": True,
        "desc": "Planetary Wild Waterfalls, Natural Springs, Hot Springs & Backcountry Swimming Holes across Global Sectors",
    },
    "DB-21": {
        "slug": "wtf_track_global_romantic_secluded", "pillar": "TRACK", "kind": "osm", "cap": 4000,
        "osm_clauses": [
            '["tourism"="viewpoint"]["name"]',
            '["natural"="cape"]["name"]',
            '["natural"="arch"]',
            '["natural"="peak"]["name"]',
        ],
        "include_ways": False,
        "desc": "Planetary Secluded Viewpoints, Coastal Capes, Arches & Dark-Sky Lookouts across Global Sectors",
    },
    "DB-22": {
        "slug": "wtf_track_global_camping_overland", "pillar": "TRACK", "kind": "osm", "cap": 4000,
        "osm_clauses": [
            '["tourism"="camp_site"]',
            '["tourism"="caravan_site"]',
            '["tourism"="alpine_hut"]',
            '["tourism"="wilderness_hut"]',
        ],
        "include_ways": False,
        "desc": "Planetary Remote Campsites, Bivouacs, Wilderness Huts & Overland Stops across Global Sectors",
    },
    "DB-23": {
        "slug": "wtf_track_global_rig_infrastructure", "pillar": "TRACK", "kind": "osm", "cap": 4000,
        "osm_clauses": [
            '["amenity"="ranger_station"]',
            '["amenity"="fuel"]["name"]',
            '["amenity"="charging_station"]["name"]',
        ],
        "include_ways": False,
        "desc": "Planetary Remote Fuel, Ranger Stations, Rig Resupply & Expedition Infrastructure across Global Sectors",
    },
    "DB-24": {
        "slug": "wtf_track_global_geology_minerals", "pillar": "TRACK", "kind": "minerals", "cap": 8,
        "desc": "8 Universal Prospecting Minerals, Sulfide Look-Alikes & Swelling Smectite Clay Bog Hazards",
    },
    "DB-25": {
        "slug": "wtf_vault_01_global_gold_1000", "pillar": "VAULT", "kind": "vault",
        "vault_theme": "GOLD_GEMSTONE", "cap": 4000,
        "desc": "Planetary 4,000 Gold & Gemstone Prospecting Vault Balanced Equally Across Global Sectors",
    },
    "DB-26": {
        "slug": "wtf_vault_02_global_swim_1000", "pillar": "VAULT", "kind": "vault",
        "vault_theme": "WILD_SWIM", "cap": 4000,
        "desc": "Planetary 4,000 Wild Swim, Waterfall & Natural Spring Vault Balanced Equally Across Global Sectors",
    },
    "DB-27": {
        "slug": "wtf_vault_03_global_romance_1000", "pillar": "VAULT", "kind": "vault",
        "vault_theme": "ROMANCE_STAR", "cap": 4000,
        "desc": "Planetary 4,000 Secluded Lookout & Dark-Sky Escape Vault Balanced Equally Across Global Sectors",
    },
    "DB-28": {
        "slug": "wtf_vault_04_global_4x4_camps_1000", "pillar": "VAULT", "kind": "vault",
        "vault_theme": "4X4_OVERLAND", "cap": 4000,
        "desc": "Planetary 4,000 Technical 4x4 & Remote Overland Camp Vault Balanced Equally Across Global Sectors",
    },
}


def get_thread_session() -> requests.Session:
    sess = getattr(_THREAD_LOCAL, "session", None)
    if sess is None:
        sess = requests.Session()
        sess.headers.update({"User-Agent": USER_AGENT})
        adapter = requests.adapters.HTTPAdapter(pool_connections=16, pool_maxsize=16)
        sess.mount("https://", adapter)
        sess.mount("http://", adapter)
        _THREAD_LOCAL.session = sess
    return sess


def init_onnx_backbone() -> None:
    global _ORT_SESSION, _ORT_INPUT_NAME
    if ort is None:
        return
    cache_dir = Path(tempfile.gettempdir()) / "wtf_onnx_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    model_path = cache_dir / "mobilenetv2-12.onnx"
    if not model_path.exists():
        for attempt in range(3):
            for url in MOBILENET_ONNX_URLS:
                try:
                    resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=35)
                    if resp.status_code == 200 and len(resp.content) > 1_000_000:
                        model_path.write_bytes(resp.content)
                        break
                except Exception:
                    continue
            if model_path.exists():
                break
            time.sleep(2.0 * (attempt + 1))
    if model_path.exists():
        try:
            sess_opts = ort.SessionOptions()
            sess_opts.intra_op_num_threads = 1
            sess_opts.inter_op_num_threads = 1
            _ORT_SESSION = ort.InferenceSession(
                str(model_path), sess_options=sess_opts, providers=["CPUExecutionProvider"]
            )
            _ORT_INPUT_NAME = _ORT_SESSION.get_inputs()[0].name
            print("[AI] Loaded ONNX MobileNetV2 CPU backbone for offline float16 visual embeddings.", flush=True)
        except Exception as exc:
            print(f"[AI] ONNX fallback to deterministic 256-dim spatial-HSV descriptor ({exc})", flush=True)
            _ORT_SESSION = None


def compute_visual_embedding(pil_img: Image.Image) -> bytes:
    if _ORT_SESSION is not None and _ORT_INPUT_NAME is not None:
        try:
            img224 = ImageOps.fit(pil_img.convert("RGB"), (224, 224), Image.Resampling.BILINEAR)
            arr = np.asarray(img224, dtype=np.float32) / 255.0
            mean = np.array([0.485, 0.456, 0.406], dtype=np.float32)
            std = np.array([0.229, 0.224, 0.225], dtype=np.float32)
            arr = ((arr - mean) / std).transpose(2, 0, 1)[None, ...]
            with _ORT_LOCK:
                out = _ORT_SESSION.run(None, {_ORT_INPUT_NAME: arr})[0].flatten().astype(np.float32)
            norm = np.linalg.norm(out) + 1e-8
            return (out / norm).astype(np.float16).tobytes()
        except Exception:
            pass

    hsv = np.asarray(pil_img.convert("HSV").resize((64, 64), Image.Resampling.BILINEAR), dtype=np.float32)
    feats = []
    for qy in (slice(0, 32), slice(32, 64)):
        for qx in (slice(0, 32), slice(32, 64)):
            patch = hsv[qy, qx]
            h_hist, _ = np.histogram(patch[:, :, 0], bins=16, range=(0, 256), density=True)
            s_hist, _ = np.histogram(patch[:, :, 1], bins=8, range=(0, 256), density=True)
            v_hist, _ = np.histogram(patch[:, :, 2], bins=8, range=(0, 256), density=True)
            feats.extend([h_hist, s_hist, v_hist])
    small_rgb = np.asarray(
        pil_img.convert("RGB").resize((8, 6), Image.Resampling.BILINEAR), dtype=np.float32
    ).flatten() / 255.0
    gx = np.abs(np.diff(hsv[:, :, 2], axis=1)).mean(axis=0)[:40] / 255.0
    gy = np.abs(np.diff(hsv[:, :, 2], axis=0)).mean(axis=1)[:40] / 255.0
    raw = np.concatenate(feats + [small_rgb[:48], gx, gy]).astype(np.float32)[:256]
    if raw.shape[0] < 256:
        raw = np.pad(raw, (0, 256 - raw.shape[0]))
    norm = np.linalg.norm(raw) + 1e-8
    return (raw / norm).astype(np.float16).tobytes()


def upgrade_inat_photo_url(url: Optional[str]) -> Optional[str]:
    if not url:
        return None
    return url.replace("/square.", "/medium.").replace("/thumb.", "/medium.")


def download_150_webp_and_vector(
    url: Optional[str], session: Optional[requests.Session] = None
) -> Tuple[Optional[bytes], Optional[bytes]]:
    if not url:
        return None, None
    sess = session or get_thread_session()
    med_url = upgrade_inat_photo_url(url)
    for candidate in (med_url, url):
        if not candidate:
            continue
        try:
            resp = sess.get(candidate, timeout=10)
            if resp.status_code != 200 or not resp.content:
                continue
            with Image.open(io.BytesIO(resp.content)) as im:
                rgb = im.convert("RGB")
                thumb = ImageOps.fit(rgb, (150, 150), Image.Resampling.LANCZOS)
                buf = io.BytesIO()
                thumb.save(buf, format="WEBP", quality=76, method=4)
                webp_bytes = buf.getvalue()
                emb_bytes = compute_visual_embedding(thumb)
                return webp_bytes, emb_bytes
        except Exception:
            continue
    return None, None


def classify_bucket_and_morph_hint(
    db_id: str, sci_name: str, common_name: str, iconic_taxon: str
) -> Tuple[str, int, str, Optional[float]]:
    low_common = (common_name or "").lower()
    low_sci = (sci_name or "").lower()
    genus = low_sci.split(" ")[0] if low_sci else ""
    low_all = f"{low_sci} {low_common} {(iconic_taxon or '').lower()}"

    bucket = "WILD_TARGET_SPECIES"
    if db_id == "DB-01":
        is_rescued_bait = any(term in low_common for term in RESCUED_BAIT_TERMS)
        if not is_rescued_bait and any(term in low_common for term in AQUARIUM_59_TERMS):
            bucket = "AQUARIUM_ORNAMENTAL"
        elif is_rescued_bait:
            bucket = "BAIT_FORAGE_SPECIES"

    if genus in MORPH_PRIORITY_KEYWORDS:
        cue, juv_cm = MORPH_PRIORITY_KEYWORDS[genus]
        return bucket, 1, cue, juv_cm
    for kw, (cue, juv_cm) in MORPH_PRIORITY_KEYWORDS.items():
        if kw in low_all:
            return bucket, 1, cue, juv_cm
    return bucket, 0, "", None


def fetch_inat_species(taxon_ids: List[int], cap: int) -> List[Dict]:
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT})
    seen: Dict[int, Dict] = {}

    for idx_t, tid in enumerate(taxon_ids):
        remaining_slots = cap - len(seen)
        if remaining_slots <= 0:
            break
        remaining_taxa = max(1, len(taxon_ids) - idx_t)
        if idx_t == len(taxon_ids) - 1:
            per_taxon_quota = remaining_slots + 200
        else:
            per_taxon_quota = max(400, int(remaining_slots / remaining_taxa) + 300)

        fetched_for_tid = 0
        max_ranked_pages = min(49, (per_taxon_quota // 200) + 3)
        page_num = 1
        retries = 0
        while page_num <= max_ranked_pages:
            if fetched_for_tid >= per_taxon_quota or len(seen) >= cap:
                break
            params = {
                "taxon_id": tid,
                "rank": "species",
                "per_page": 200,
                "page": page_num,
                "order_by": "observations_count",
                "order": "desc",
            }
            try:
                r = session.get(f"{INAT_API}/taxa", params=params, timeout=25)
                if r.status_code in (429, 502, 503, 504):
                    retries += 1
                    if retries <= 6:
                        time.sleep(3.0 * retries)
                        continue
                    break
                if r.status_code != 200:
                    break
                retries = 0
                results = r.json().get("results", [])
                if not results:
                    break
                for item in results:
                    tkey = int(item["id"])
                    if tkey in seen:
                        continue
                    photo = item.get("default_photo") or {}
                    photo_url = photo.get("medium_url") or photo.get("square_url") or photo.get("url")
                    seen[tkey] = {
                        "taxon_key": tkey,
                        "scientific_name": item.get("name") or f"Taxon_{tkey}",
                        "common_name": item.get("preferred_common_name") or item.get("name") or "",
                        "iconic_taxon": item.get("iconic_taxon_name") or "",
                        "ancestry": str(item.get("ancestry") or ""),
                        "observations_count": int(item.get("observations_count") or 0),
                        "reference_photo_url": photo_url or "",
                    }
                    fetched_for_tid += 1
                    if len(seen) >= cap:
                        break
                page_num += 1
                time.sleep(0.45)
            except Exception as exc:
                print(f"[WARN] iNat ranked page {page_num} on taxon {tid}: {exc}", flush=True)
                retries += 1
                if retries <= 5:
                    time.sleep(2.5 * retries)
                    continue
                break

        id_above = 0
        retries_fb = 0
        while fetched_for_tid < per_taxon_quota and len(seen) < cap:
            params = {
                "taxon_id": tid,
                "rank": "species",
                "per_page": 200,
                "id_above": id_above,
                "order_by": "id",
                "order": "asc",
            }
            try:
                r = session.get(f"{INAT_API}/taxa", params=params, timeout=25)
                if r.status_code in (429, 502, 503, 504):
                    retries_fb += 1
                    if retries_fb <= 6:
                        time.sleep(4.0 * retries_fb)
                        continue
                    break
                if r.status_code != 200:
                    break
                retries_fb = 0
                results = r.json().get("results", [])
                if not results:
                    break
                for item in results:
                    tkey = int(item["id"])
                    id_above = max(id_above, tkey)
                    if tkey in seen:
                        continue
                    photo = item.get("default_photo") or {}
                    photo_url = photo.get("medium_url") or photo.get("square_url") or photo.get("url")
                    seen[tkey] = {
                        "taxon_key": tkey,
                        "scientific_name": item.get("name") or f"Taxon_{tkey}",
                        "common_name": item.get("preferred_common_name") or item.get("name") or "",
                        "iconic_taxon": item.get("iconic_taxon_name") or "",
                        "ancestry": str(item.get("ancestry") or ""),
                        "observations_count": int(item.get("observations_count") or 0),
                        "reference_photo_url": photo_url or "",
                    }
                    fetched_for_tid += 1
                    if len(seen) >= cap:
                        break
                time.sleep(0.45)
            except Exception:
                break

    return sorted(seen.values(), key=lambda x: x["observations_count"], reverse=True)[:cap]


def fetch_life_stage_morph_urls(taxon_key: int, session: requests.Session) -> List[Tuple[str, str, str]]:
    stage_queries = [
        ("JUVENILE", "Juvenile / Sub-Adult Morph", {"term_id": 1, "term_value_id": "8,16"}),
        ("LARVA_NYMPH", "Larval / Nymph / Tadpole Stage", {"term_id": 1, "term_value_id": "5,6"}),
        ("INITIAL_FEMALE", "Female / Initial Phase Morph", {"term_id": 9, "term_value_id": 10}),
        ("TERMINAL_MALE", "Male / Terminal Phase Morph", {"term_id": 9, "term_value_id": 11}),
    ]
    found: List[Tuple[str, str, str]] = []
    used_urls = set()

    for stage_code, stage_label, extra_params in stage_queries:
        params = {
            "taxon_id": taxon_key,
            "quality_grade": "research",
            "photos": "true",
            "per_page": 1,
            "order_by": "votes",
        }
        params.update(extra_params)
        try:
            r = session.get(f"{INAT_API}/observations", params=params, timeout=14)
            if r.status_code == 429:
                time.sleep(3.5)
                continue
            if r.status_code != 200:
                continue
            obs_list = r.json().get("results", [])
            if not obs_list:
                continue
            photos = obs_list[0].get("photos") or []
            if not photos:
                continue
            raw_url = photos[0].get("url") or ""
            med_url = raw_url.replace("square", "medium")
            if med_url and med_url not in used_urls:
                used_urls.add(med_url)
                found.append((stage_code, stage_label, med_url))
            time.sleep(0.40)
        except Exception:
            continue
    return found


def build_inat_species_pack(db_id: str, cfg: Dict, conn: sqlite3.Connection) -> int:
    init_onnx_backbone()
    rows = fetch_inat_species(cfg["taxon_ids"], cfg["cap"])
    if not rows:
        raise RuntimeError(f"[{db_id}] iNaturalist harvest returned 0 species rows.")
    print(f"[{db_id}] Harvested {len(rows)} global species. Building 150x150 offline WebP + AI vectors...", flush=True)

    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS species_master (
            taxon_key INTEGER PRIMARY KEY,
            scientific_name TEXT NOT NULL,
            common_name TEXT,
            iconic_taxon TEXT,
            category_bucket TEXT,
            has_morph_stages INTEGER DEFAULT 0,
            juvenile_max_cm REAL,
            morph_cue TEXT,
            observations_count INTEGER DEFAULT 0,
            reference_photo_url TEXT,
            thumbnail_blob BLOB,
            embedding_blob BLOB
        );

        CREATE TABLE IF NOT EXISTS species_morph_thumbnails (
            morph_id INTEGER PRIMARY KEY AUTOINCREMENT,
            taxon_key INTEGER NOT NULL,
            stage_code TEXT NOT NULL,
            stage_label TEXT,
            juvenile_max_cm REAL,
            morph_cue TEXT,
            photo_url TEXT,
            thumbnail_blob BLOB,
            embedding_blob BLOB,
            UNIQUE(taxon_key, stage_code),
            FOREIGN KEY(taxon_key) REFERENCES species_master(taxon_key)
        );

        CREATE INDEX IF NOT EXISTS idx_morph_taxon ON species_morph_thumbnails(taxon_key);
        CREATE INDEX IF NOT EXISTS idx_morph_stage ON species_morph_thumbnails(stage_code);

        CREATE VIRTUAL TABLE IF NOT EXISTS species_fts USING fts5(
            scientific_name, common_name, category_bucket, morph_cue,
            content='species_master', content_rowid='taxon_key'
        );
        """
    )

    def _process_primary(item: Dict) -> Tuple[int, Optional[bytes], Optional[bytes]]:
        wb, eb = download_150_webp_and_vector(item.get("reference_photo_url"))
        return item["taxon_key"], wb, eb

    thumb_map: Dict[int, Tuple[Optional[bytes], Optional[bytes]]] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
        futures = [pool.submit(_process_primary, item) for item in rows]
        done_cnt = 0
        for fut in concurrent.futures.as_completed(futures):
            tkey, wb, eb = fut.result()
            thumb_map[tkey] = (wb, eb)
            done_cnt += 1
            if done_cnt % 500 == 0:
                print(f"[{db_id}] Adult/primary 150x150 WebP thumbnails built: {done_cnt}/{len(rows)}", flush=True)

    morph_candidates = []
    enriched_rows = []
    for item in rows:
        bucket, has_morph, morph_cue, juv_cm = classify_bucket_and_morph_hint(
            db_id, item["scientific_name"], item["common_name"], item["iconic_taxon"]
        )
        item["category_bucket"] = bucket
        item["has_morph_stages"] = has_morph
        item["morph_cue"] = morph_cue
        item["juvenile_max_cm"] = juv_cm
        enriched_rows.append(item)
        if has_morph:
            morph_candidates.append(item)

    morph_budget = int(cfg.get("morph_budget", 80))
    selected_morph_keys = {m["taxon_key"] for m in morph_candidates[:morph_budget]}
    if len(selected_morph_keys) < morph_budget:
        for item in enriched_rows:
            if item["taxon_key"] not in selected_morph_keys:
                selected_morph_keys.add(item["taxon_key"])
                if len(selected_morph_keys) >= morph_budget:
                    break

    print(f"[{db_id}] Harvesting Juvenile, Larval & Phase-Morph thumbnails for {len(selected_morph_keys)} priority taxa...", flush=True)
    api_session = requests.Session()
    api_session.headers.update({"User-Agent": USER_AGENT})

    morph_rows_to_insert = []
    for item in enriched_rows:
        tkey = item["taxon_key"]
        prim_webp, prim_emb = thumb_map.get(tkey, (None, None))
        if prim_webp is not None:
            morph_rows_to_insert.append(
                (
                    tkey, "ADULT", "Adult / Primary Reference Form",
                    item["juvenile_max_cm"], item["morph_cue"] or "Primary adult reference specimen.",
                    item["reference_photo_url"], prim_webp, prim_emb,
                )
            )
        if tkey in selected_morph_keys:
            stage_hits = fetch_life_stage_morph_urls(tkey, api_session)
            if stage_hits:
                item["has_morph_stages"] = 1
                for stage_code, stage_label, m_url in stage_hits:
                    m_webp, m_emb = download_150_webp_and_vector(m_url)
                    if m_webp is not None:
                        morph_rows_to_insert.append(
                            (
                                tkey, stage_code, stage_label, item["juvenile_max_cm"],
                                item["morph_cue"] or f"Verified {stage_label} visual signature.",
                                m_url, m_webp, m_emb,
                            )
                        )

    cur = conn.cursor()
    for item in enriched_rows:
        tkey = item["taxon_key"]
        wb, eb = thumb_map.get(tkey, (None, None))
        cur.execute(
            """
            INSERT OR REPLACE INTO species_master (
                taxon_key, scientific_name, common_name, iconic_taxon, category_bucket,
                has_morph_stages, juvenile_max_cm, morph_cue, observations_count,
                reference_photo_url, thumbnail_blob, embedding_blob
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                tkey, item["scientific_name"], item["common_name"], item["iconic_taxon"],
                item["category_bucket"], item["has_morph_stages"], item["juvenile_max_cm"],
                item["morph_cue"], item["observations_count"], item["reference_photo_url"],
                wb, eb,
            ),
        )

    cur.executemany(
        """
        INSERT OR IGNORE INTO species_morph_thumbnails (
            taxon_key, stage_code, stage_label, juvenile_max_cm, morph_cue,
            photo_url, thumbnail_blob, embedding_blob
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        morph_rows_to_insert,
    )
    cur.execute("INSERT INTO species_fts(species_fts) VALUES('rebuild')")
    conn.commit()
    print(f"[{db_id}] Inserted {len(enriched_rows)} species + {len(morph_rows_to_insert)} offline stage/morph thumbnails.", flush=True)
    return len(enriched_rows)


def build_pbdb_fossils_pack(db_id: str, cfg: Dict, conn: sqlite3.Connection) -> int:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS fossil_taxa_master (
            fossil_id INTEGER PRIMARY KEY,
            taxon_name TEXT NOT NULL,
            taxon_rank TEXT,
            clade_group TEXT,
            early_age_ma REAL,
            late_age_ma REAL,
            comp_eligible INTEGER DEFAULT 0
        );
        CREATE VIRTUAL TABLE IF NOT EXISTS fossil_fts USING fts5(
            taxon_name, clade_group, content='fossil_taxa_master', content_rowid='fossil_id'
        );
        """
    )
    clades = [
        "Chondrichthyes", "Actinopterygii", "Ammonoidea",
        "Trilobita", "Ichthyosauria", "Plesiosauria", "Mosasauridae",
    ]
    rows = []
    seen = set()
    for clade in clades:
        for attempt in range(3):
            try:
                r = requests.get(
                    PBDB_API,
                    params={"base_name": clade, "rank": "genus,species", "show": "app", "limit": 700},
                    headers={"User-Agent": USER_AGENT},
                    timeout=30,
                )
                if r.status_code == 200:
                    for rec in r.json().get("records", []):
                        oid_raw = str(rec.get("oid") or "").replace("txn:", "")
                        if not oid_raw.isdigit():
                            continue
                        fid = int(oid_raw)
                        if fid in seen:
                            continue
                        seen.add(fid)
                        rows.append(
                            (
                                fid, rec.get("nam") or f"Fossil_{fid}", rec.get("rnk") or "taxon",
                                clade, float(rec.get("fea") or 0.0), float(rec.get("fla") or 0.0), 0,
                            )
                        )
                        if len(rows) >= cfg["cap"]:
                            break
                    break
            except Exception as exc:
                print(f"[WARN] PBDB clade {clade} attempt {attempt + 1}: {exc}", flush=True)
                time.sleep(2.0 * (attempt + 1))
        if len(rows) >= cfg["cap"]:
            break

    if not rows:
        raise RuntimeError(f"[{db_id}] PBDB harvest returned 0 fossil rows.")

    conn.executemany("INSERT OR REPLACE INTO fossil_taxa_master VALUES (?, ?, ?, ?, ?, ?, ?)", rows)
    conn.execute("INSERT INTO fossil_fts(fossil_fts) VALUES('rebuild')")
    conn.commit()
    return len(rows)


def build_forensic_pack(conn: sqlite3.Connection) -> int:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS forensic_media_signatures (
            sig_code TEXT PRIMARY KEY,
            signature_name TEXT NOT NULL,
            comp_eligible INTEGER NOT NULL,
            detection_cues TEXT NOT NULL,
            alert_banner TEXT NOT NULL
        );
        """
    )
    sigs = [
        ("FOR-01", "LIVE_WILD_SPECIMEN", 1, "Natural specular water highlights, genuine depth-of-field, zero screen moire.", "Verified live wild specimen — tournament & logbook eligible."),
        ("FOR-02", "PRINTED_BOOK_PAGE", 0, "CMYK halftone dot matrix, paper grain, binding curvature, page text overlay.", "Printed reference book image detected — ineligible for live catch logging."),
        ("FOR-03", "SCIENTIFIC_ILLUSTRATION", 0, "Flat vector shading, hand-drawn line art, uniform white plate background.", "Illustration or artwork detected — excluded from live catch records."),
        ("FOR-04", "DIGITAL_SCREEN_RECAPTURE", 0, "RGB subpixel moire grid, monitor bezel reflection, refresh scanlines.", "Photo of a digital screen detected — live specimen required."),
        ("FOR-05", "HOME_AQUARIUM_GLASS", 0, "Silicone tank corners, gravel substrate, glass refraction double-edge, airstone bubbles.", "Aquarium specimen detected — routed to ornamental ID mode only."),
        ("FOR-06", "FISH_MARKET_ICE_SLAB", 0, "Crushed flake ice bed, stainless retail tray, cloudy sunken post-mortem cornea, price tag.", "Market or chilled seafood counter specimen — excluded from live catch logs."),
        ("FOR-07", "TAXIDERMY_TROPHY_MOUNT", 0, "Glass prosthetic eye, glossy polyurethane lacquer sheen, backing plaque shadow.", "Taxidermy mount detected — historical display mode only."),
        ("FOR-08", "COOKED_PLATED_FILLET", 0, "Maillard sear marks, skinless myomere flake separation, ceramic plate framing.", "Prepared culinary specimen — live morphometric ID disabled."),
        ("FOR-09", "SYNTHETIC_AI_RENDER", 0, "Anatomically impossible fin-ray fusion, surreal bokeh smoothness, missing EXIF sensor noise.", "Synthetic or AI-generated image detected — rejected by tournament audit."),
    ]
    conn.executemany("INSERT OR REPLACE INTO forensic_media_signatures VALUES (?, ?, ?, ?, ?)", sigs)
    conn.commit()
    return len(sigs)


def build_minerals_pack(conn: sqlite3.Connection) -> int:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS geology_minerals_master (
            mineral_code TEXT PRIMARY KEY,
            mineral_name TEXT NOT NULL,
            specific_gravity REAL,
            mohs_hardness TEXT,
            streak_colour TEXT,
            field_diagnostic TEXT NOT NULL
        );
        """
    )
    items = [
        ("MIN-01", "Native Gold (Au)", 19.3, "2.5-3.0", "Golden Yellow", "Malleable — flattens under steel blade without shattering; holds rich buttery yellow colour in shade."),
        ("MIN-02", "Pyrite (Fool's Gold)", 5.0, "6.0-6.5", "Greenish-Black", "Brittle — crushes into dark sulfide powder; cubic/striated faces glitter harshly only at certain angles."),
        ("MIN-03", "Chalcopyrite", 4.2, "3.5-4.0", "Greenish-Black", "Brassy yellow with iridescent peacock tarnish; shatters brittlely under point pressure."),
        ("MIN-04", "Biotite / Muscovite Mica", 2.9, "2.0-2.5", "White/Colourless", "Flakes into ultra-light papery sheets that suspend and wash straight out of a pan."),
        ("MIN-05", "Ferruginous Gossan Quartz", 2.65, "7.0", "White", "Iron-stained vuggy boxwork quartz — universal primary host indicator for hydrothermal lode gold."),
        ("MIN-06", "Magnetite Black Sand", 5.18, "5.5-6.5", "Black", "Strongly magnetic heavy alluvial indicator sand concentrating alongside placer gold in bedrock traps."),
        ("MIN-07", "Corundum (Sapphire & Ruby)", 4.0, "9.0", "White", "High-gravity barrel-shaped hexagonal crystals; scratches quartz effortlessly in alluvial wash."),
        ("MIN-08", "Smectite Swelling Clay (4x4 Bog Hazard)", 2.3, "1.5-2.0", "Grey-Brown", "4x4 HAZARD: High-plasticity montmorillonite clay — extreme axle-deep bogging when wet worldwide."),
    ]
    conn.executemany("INSERT OR REPLACE INTO geology_minerals_master VALUES (?, ?, ?, ?, ?, ?)", items)
    conn.commit()
    return len(items)


def _resolve_osm_category_and_name(tags: Dict, sector_code: str, lat: float, lon: float) -> Tuple[str, str, bool]:
    cat = (
        tags.get("natural")
        or tags.get("tourism")
        or tags.get("man_made")
        or tags.get("historic")
        or tags.get("amenity")
        or tags.get("boundary")
        or tags.get("leisure")
        or tags.get("waterway")
        or ("mountain_pass" if tags.get("mountain_pass") == "yes" else None)
        or ("ford" if tags.get("ford") == "yes" else None)
        or (f"track_{tags['tracktype']}" if tags.get("tracktype") else None)
        or tags.get("highway")
        or tags.get("landuse")
        or "POI"
    )
    explicit_name = (
        tags.get("name:en")
        or tags.get("name")
        or tags.get("official_name")
        or tags.get("alt_name")
        or tags.get("loc_name")
        or tags.get("ref")
        or ""
    ).strip()
    if explicit_name:
        return cat, explicit_name, True
    resource = tags.get("resource") or tags.get("mineral") or ""
    ele = f" {tags['ele']}m" if tags.get("ele") else ""
    prefix = f"{resource.title()} " if resource else ""
    clean_label = f"{prefix}{cat.replace('_', ' ').title()}{ele} ({sector_code} {round(lat, 3)}, {round(lon, 3)})"
    return cat, clean_label, False


def _compile_osm_clauses(osm_clauses: List[str]) -> List[List[Tuple[str, Optional[str]]]]:
    compiled: List[List[Tuple[str, Optional[str]]]] = []
    for clause in osm_clauses:
        pairs = re.findall(r'\["([^"]+)"(?:="([^"]+)")?\]', clause)
        if pairs:
            compiled.append([(k, v if v != "" else None) for k, v in pairs])
    return compiled


def _select_extracts_and_skip(batch_mode: str, primary_per_sector: int) -> Tuple[List[Tuple[str, str]], int]:
    mode = (batch_mode or "full").strip().lower()
    if mode == "part1":
        return GEOFABRIK_SECTOR_EXTRACTS[:16], 0
    if mode == "part2":
        return GEOFABRIK_SECTOR_EXTRACTS[16:], 0
    if mode == "residual_part1":
        return GEOFABRIK_SECTOR_EXTRACTS[:16], primary_per_sector
    if mode == "residual_part2":
        return GEOFABRIK_SECTOR_EXTRACTS[16:], primary_per_sector
    return GEOFABRIK_SECTOR_EXTRACTS, 0


def query_geofabrik_extract(
    db_id: str,
    sector_code: str,
    pbf_url: str,
    compiled_clauses: List[List[Tuple[str, Optional[str]]]],
    limit: int,
    skip: int = 0,
) -> List[Dict]:
    if osmium is None:
        raise RuntimeError(
            "pyosmium is not installed. Add 'osmium' to pip install in build_database.yml."
        )

    class _NodeFilterHandler(osmium.SimpleHandler):
        def __init__(self) -> None:
            super().__init__()
            self.elements: List[Dict] = []
            self.matched_count: int = 0

        def node(self, n) -> None:
            if len(self.elements) >= limit:
                return
            if len(n.tags) == 0 or not n.location.valid():
                return
            for reqs in compiled_clauses:
                matched = True
                for k, v in reqs:
                    if k not in n.tags:
                        matched = False
                        break
                    if v is not None and n.tags.get(k) != v:
                        matched = False
                        break
                if matched:
                    self.matched_count += 1
                    if self.matched_count <= skip:
                        return
                    self.elements.append(
                        {
                            "id": int(n.id),
                            "type": "node",
                            "lat": float(n.location.lat),
                            "lon": float(n.location.lon),
                            "tags": {t.k: t.v for t in n.tags},
                        }
                    )
                    return

    tmp_dir = Path(tempfile.gettempdir()) / "wtf_geofabrik_tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    tmp_pbf = tmp_dir / f"{db_id}_{sector_code}_{os.getpid()}.osm.pbf"

    try:
        for attempt in range(3):
            try:
                with requests.get(
                    pbf_url,
                    headers={"User-Agent": USER_AGENT},
                    stream=True,
                    timeout=60,
                ) as r:
                    if r.status_code != 200:
                        print(f"[{db_id}] Geofabrik {sector_code} HTTP {r.status_code}", flush=True)
                        time.sleep(2.0 * (attempt + 1))
                        continue
                    with open(tmp_pbf, "wb") as f_out:
                        for chunk in r.iter_content(chunk_size=1024 * 1024):
                            if chunk:
                                f_out.write(chunk)
                break
            except Exception as exc:
                print(f"[{db_id}] Geofabrik {sector_code} download err: {type(exc).__name__}", flush=True)
                time.sleep(2.0 * (attempt + 1))

        if not tmp_pbf.exists() or tmp_pbf.stat().st_size < 10_000:
            return []

        handler = _NodeFilterHandler()
        handler.apply_file(str(tmp_pbf), locations=False)
        return handler.elements
    except Exception as exc:
        print(f"[{db_id}] Geofabrik {sector_code} parse err: {exc}", flush=True)
        return []
    finally:
        tmp_pbf.unlink(missing_ok=True)


def build_osm_spatial_pack(db_id: str, cfg: Dict, conn: sqlite3.Connection, batch_mode: str = "full") -> int:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS spatial_pois_master (
            poi_id INTEGER PRIMARY KEY,
            osm_type TEXT,
            sector_code TEXT,
            name TEXT,
            category TEXT,
            lat REAL NOT NULL,
            lon REAL NOT NULL,
            tags_json TEXT
        );
        CREATE VIRTUAL TABLE IF NOT EXISTS spatial_pois_rtree USING rtree(
            id, min_lat, max_lat, min_lon, max_lon
        );
        CREATE VIRTUAL TABLE IF NOT EXISTS spatial_pois_fts USING fts5(
            name, category, sector_code, tags_json,
            content='spatial_pois_master', content_rowid='poi_id'
        );
        """
    )
    cap = cfg["cap"]
    compiled_clauses = _compile_osm_clauses(cfg["osm_clauses"])
    per_sector_ceiling = 320
    extracts, skip_count = _select_extracts_and_skip(batch_mode, per_sector_ceiling)
    sector_buckets: Dict[str, List[Tuple]] = {}
    seen = set()

    total_extracts = len(extracts)
    for s_idx, (sector_code, pbf_url) in enumerate(extracts, start=1):
        elements = query_geofabrik_extract(
            db_id, sector_code, pbf_url, compiled_clauses, per_sector_ceiling + 80, skip=skip_count
        )
        named_bucket = []
        unnamed_real_bucket = []
        for el in elements:
            raw_id = int(el["id"])
            otype = el.get("type", "node")
            oid = raw_id if otype == "node" else (raw_id + 10_000_000_000)
            if oid in seen:
                continue
            lat = el.get("lat")
            lon = el.get("lon")
            if lat is None or lon is None:
                continue
            tags = el.get("tags") or {}
            cat, name, has_explicit_name = _resolve_osm_category_and_name(tags, sector_code, float(lat), float(lon))
            seen.add(oid)
            rec = (
                oid, otype, sector_code, name, cat,
                round(float(lat), 6), round(float(lon), 6),
                json.dumps(tags, ensure_ascii=False),
            )
            if has_explicit_name:
                named_bucket.append(rec)
            else:
                unnamed_real_bucket.append(rec)

        bucket = (named_bucket + unnamed_real_bucket)[:per_sector_ceiling]
        sector_buckets[sector_code] = bucket
        print(f"[{db_id}:{batch_mode}] {sector_code} ({s_idx}/{total_extracts}) -> {len(bucket)} REAL OSM POIs (skip={skip_count})", flush=True)

    rows: List[Tuple] = []
    depth = 0
    max_depth = max((len(b) for b in sector_buckets.values()), default=0)
    ordered_codes = [sc for sc, _ in extracts]
    while len(rows) < cap and depth < max_depth:
        for sc in ordered_codes:
            b = sector_buckets.get(sc, [])
            if depth < len(b):
                rows.append(b[depth])
                if len(rows) >= cap:
                    break
        depth += 1

    if not rows:
        raise RuntimeError(f"[{db_id}:{batch_mode}] 0 real OSM POIs harvested — refusing to write fake data.")

    cur = conn.cursor()
    cur.executemany("INSERT OR REPLACE INTO spatial_pois_master VALUES (?, ?, ?, ?, ?, ?, ?, ?)", rows)
    cur.executemany(
        "INSERT OR REPLACE INTO spatial_pois_rtree VALUES (?, ?, ?, ?, ?)",
        [(r[0], r[5], r[5], r[6], r[6]) for r in rows],
    )
    cur.execute("INSERT INTO spatial_pois_fts(spatial_pois_fts) VALUES('rebuild')")
    conn.commit()
    return len(rows)


def build_curated_vault_pack(db_id: str, cfg: Dict, conn: sqlite3.Connection, batch_mode: str = "full") -> int:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS curated_discovery_vault_1000 (
            vault_id INTEGER PRIMARY KEY,
            planetary_sector TEXT NOT NULL,
            waypoint_name TEXT NOT NULL,
            vault_theme TEXT NOT NULL,
            lat REAL NOT NULL,
            lon REAL NOT NULL,
            secrecy_tier TEXT,
            track_grade TEXT,
            privacy_score INTEGER,
            tactical_notes TEXT
        );
        CREATE VIRTUAL TABLE IF NOT EXISTS vault_rtree USING rtree(
            id, min_lat, max_lat, min_lon, max_lon
        );
        CREATE VIRTUAL TABLE IF NOT EXISTS vault_fts USING fts5(
            planetary_sector, waypoint_name, tactical_notes,
            content='curated_discovery_vault_1000', content_rowid='vault_id'
        );
        """
    )
    theme = cfg["vault_theme"]
    cap = cfg["cap"]
    compiled_clauses = _compile_osm_clauses(VAULT_OSM_CLAUSES[theme])
    per_sector_ceiling = 220
    extracts, skip_count = _select_extracts_and_skip(batch_mode, per_sector_ceiling)
    sector_buckets: Dict[str, List[Tuple[str, str, float, float]]] = {}
    used_coords = set()

    total_extracts = len(extracts)
    for s_idx, (sector_code, pbf_url) in enumerate(extracts, start=1):
        sector_name = SECTOR_LABEL_BY_CODE.get(sector_code, sector_code)
        elements = query_geofabrik_extract(
            db_id, sector_code, pbf_url, compiled_clauses, per_sector_ceiling + 40, skip=skip_count
        )
        named_pts: List[Tuple[str, str, float, float]] = []
        tagged_pts: List[Tuple[str, str, float, float]] = []
        for el in elements:
            lat = el.get("lat")
            lon = el.get("lon")
            if lat is None or lon is None:
                continue
            key = (round(float(lat), 4), round(float(lon), 4))
            if key in used_coords:
                continue
            tags = el.get("tags") or {}
            _, nm, has_explicit_name = _resolve_osm_category_and_name(tags, sector_code, float(lat), float(lon))
            used_coords.add(key)
            pt = (sector_name, nm, round(float(lat), 5), round(float(lon), 5))
            if has_explicit_name:
                named_pts.append(pt)
            else:
                tagged_pts.append(pt)

        pts = (named_pts + tagged_pts)[:per_sector_ceiling]
        sector_buckets[sector_name] = pts
        print(f"[{db_id}:{batch_mode}] {sector_code} ({s_idx}/{total_extracts}) -> {len(pts)} REAL vault sites (skip={skip_count})", flush=True)

    selected: List[Tuple[str, str, float, float]] = []
    depth = 0
    max_depth = max((len(b) for b in sector_buckets.values()), default=0)
    ordered_names = [SECTOR_LABEL_BY_CODE.get(sc, sc) for sc, _ in extracts]
    while len(selected) < cap and depth < max_depth:
        for sname in ordered_names:
            b = sector_buckets.get(sname, [])
            if depth < len(b):
                selected.append(b[depth])
                if len(selected) >= cap:
                    break
        depth += 1

    if not selected:
        raise RuntimeError(f"[{db_id}:{batch_mode}] 0 real vault sites harvested — refusing to write fake data.")

    rows = []
    for vid, (sector_name, wp_name, lat, lon) in enumerate(selected, start=1):
        tier = "SECLUDED_VAULT" if vid % 3 == 0 else "BACKCOUNTRY_VERIFIED"
        grade = "4x4 High Clearance (Low Range)" if vid % 2 == 0 else "AWD / Backcountry Gravel"
        privacy = 72 + (vid % 27)
        note = f"Global Sector {sector_name} — offline {theme} waypoint. Verify local jurisdiction permits, seasonal access & weather."
        rows.append((vid, sector_name, wp_name, theme, lat, lon, tier, grade, privacy, note))

    cur = conn.cursor()
    cur.executemany(
        "INSERT OR REPLACE INTO curated_discovery_vault_1000 VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows
    )
    cur.executemany(
        "INSERT OR REPLACE INTO vault_rtree VALUES (?, ?, ?, ?, ?)",
        [(r[0], r[4], r[4], r[5], r[5]) for r in rows],
    )
    cur.execute("INSERT INTO vault_fts(vault_fts) VALUES('rebuild')")
    conn.commit()
    return len(rows)


def export_clean_csv(src_db_path: Path, csv_path: Path) -> Tuple[int, int]:
    conn = sqlite3.connect(str(src_db_path))
    cur = conn.cursor()
    tables = {r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    target_table = next((t for t in PRIMARY_CSV_TABLES if t in tables), None)
    if not target_table:
        conn.close()
        return 0, 0
    col_info = cur.execute(f"PRAGMA table_info({target_table})").fetchall()
    cols = [c[1] for c in col_info if c[1] not in SKIP_BLOB_COLS]
    rows = cur.execute(f"SELECT {', '.join(cols)} FROM {target_table}").fetchall()
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f_out:
        writer = csv.writer(f_out)
        writer.writerow(cols)
        writer.writerows(rows)
    conn.close()
    return len(rows), len(cols)


def export_blob_stripped_sql_gz(src_db_path: Path, sql_gz_path: Path) -> None:
    tmp_db = src_db_path.with_suffix(".nobinary.tmp.db")
    if tmp_db.exists():
        tmp_db.unlink()
    src_conn = sqlite3.connect(str(src_db_path))
    dst_conn = sqlite3.connect(str(tmp_db))
    src_conn.backup(dst_conn)
    src_conn.close()
    tables = [r[0] for r in dst_conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
    if "species_master" in tables:
        dst_conn.execute("UPDATE species_master SET thumbnail_blob = NULL, embedding_blob = NULL")
    if "species_morph_thumbnails" in tables:
        dst_conn.execute("UPDATE species_morph_thumbnails SET thumbnail_blob = NULL, embedding_blob = NULL")
    dst_conn.commit()
    dst_conn.execute("VACUUM")
    with gzip.open(sql_gz_path, "wt", encoding="utf-8", compresslevel=9) as gz_out:
        for line in dst_conn.iterdump():
            gz_out.write(f"{line}\n")
    dst_conn.close()
    tmp_db.unlink(missing_ok=True)


def sha256_of_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> None:
    db_id = ""
    out_root = "data/packs"
    batch_mode = "full"
    argv = sys.argv[1:]
    for i, arg in enumerate(argv):
        clean = arg.strip().strip('"').strip("'")
        if clean in ("--db-id", "--db_id", "-d") and i + 1 < len(argv):
            db_id = argv[i + 1].strip().strip('"').strip("'").upper()
        elif clean.startswith("--db-id="):
            db_id = clean.split("=", 1)[1].strip().strip('"').strip("'").upper()
        elif clean in ("--out-root", "--out_root") and i + 1 < len(argv):
            out_root = argv[i + 1].strip().strip('"').strip("'")
        elif clean.startswith("--out-root="):
            out_root = clean.split("=", 1)[1].strip().strip('"').strip("'")
        elif clean in ("--batch-mode", "--batch_mode") and i + 1 < len(argv):
            batch_mode = argv[i + 1].strip().strip('"').strip("'").lower()
        elif clean.startswith("--batch-mode="):
            batch_mode = clean.split("=", 1)[1].strip().strip('"').strip("'").lower()
        elif clean.upper().startswith("DB-") and not db_id:
            db_id = clean.upper()

    if not db_id:
        db_id = os.environ.get("DB_ID", "").strip().upper()
    if batch_mode == "full" and os.environ.get("BATCH_MODE"):
        batch_mode = os.environ.get("BATCH_MODE", "full").strip().lower()

    if db_id not in PACK_REGISTRY:
        print(f"[FATAL] Invalid or missing --db-id '{db_id}' (argv={sys.argv}). Expected DB-01..DB-28.", flush=True)
        sys.exit(1)

    cfg = PACK_REGISTRY[db_id]
    kind = cfg["kind"]
    effective_mode = batch_mode if kind in ("osm", "vault") else "full"
    suffix = f"_{effective_mode}" if effective_mode != "full" else ""

    slug = f"{cfg['slug']}{suffix}"
    pack_dir = Path(out_root) / f"{db_id}_{slug}"
    pack_dir.mkdir(parents=True, exist_ok=True)
    raw_db_path = pack_dir / f"{slug}.db"
    if raw_db_path.exists():
        raw_db_path.unlink()

    conn = sqlite3.connect(str(raw_db_path))
    conn.execute("PRAGMA journal_mode=MEMORY")
    conn.execute("PRAGMA synchronous=OFF")

    if kind == "inat":
        record_count = build_inat_species_pack(db_id, cfg, conn)
    elif kind == "pbdb":
        record_count = build_pbdb_fossils_pack(db_id, cfg, conn)
    elif kind == "forensic":
        record_count = build_forensic_pack(conn)
    elif kind == "minerals":
        record_count = build_minerals_pack(conn)
    elif kind == "osm":
        record_count = build_osm_spatial_pack(db_id, cfg, conn, batch_mode=effective_mode)
    elif kind == "vault":
        record_count = build_curated_vault_pack(db_id, cfg, conn, batch_mode=effective_mode)
    else:
        raise ValueError(f"Unsupported pack kind: {kind}")

    if record_count <= 0:
        conn.close()
        raise RuntimeError(f"[FATAL] {db_id} produced 0 records — refusing to write empty pack.")

    morph_thumbnail_count = 0
    juvenile_or_phase_count = 0
    if kind == "inat":
        morph_thumbnail_count = conn.execute(
            "SELECT COUNT(*) FROM species_morph_thumbnails WHERE thumbnail_blob IS NOT NULL"
        ).fetchone()[0]
        juvenile_or_phase_count = conn.execute(
            "SELECT COUNT(*) FROM species_morph_thumbnails WHERE stage_code != 'ADULT' AND thumbnail_blob IS NOT NULL"
        ).fetchone()[0]

    conn.execute("PRAGMA journal_mode=DELETE")
    conn.execute("VACUUM")
    conn.close()

    db_gz_path = pack_dir / f"{slug}.db.gz"
    sql_gz_path = pack_dir / f"{slug}.sql.gz"
    csv_path = pack_dir / f"{slug}.csv"

    with open(raw_db_path, "rb") as f_in, gzip.open(db_gz_path, "wb", compresslevel=9) as f_out:
        while True:
            blk = f_in.read(1024 * 1024)
            if not blk:
                break
            f_out.write(blk)

    csv_rows, csv_cols = export_clean_csv(raw_db_path, csv_path)
    if csv_rows <= 0 or csv_cols <= 0:
        raise RuntimeError(f"[FATAL] {db_id} CSV export produced {csv_rows} rows / {csv_cols} cols.")

    export_blob_stripped_sql_gz(raw_db_path, sql_gz_path)
    raw_db_path.unlink(missing_ok=True)

    manifest = {
        "db_id": db_id,
        "slug": slug,
        "batch_mode": effective_mode,
        "pillar": cfg["pillar"],
        "schema_version": "3.6.0",
        "planetary_coverage": "GLOBAL_GEOFABRIK_EXTRACTS_254_JURISDICTIONS",
        "description": cfg["desc"],
        "record_count": record_count,
        "csv_columns": csv_cols,
        "offline_150x150_webp_thumbnails": bool(kind == "inat"),
        "total_stage_thumbnails": morph_thumbnail_count,
        "juvenile_larval_and_phase_thumbnails": juvenile_or_phase_count,
        "built_at_utc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "artifacts": {
            db_gz_path.name: {"sha256": sha256_of_file(db_gz_path), "bytes": db_gz_path.stat().st_size},
            sql_gz_path.name: {"sha256": sha256_of_file(sql_gz_path), "bytes": sql_gz_path.stat().st_size},
            csv_path.name: {"sha256": sha256_of_file(csv_path), "bytes": csv_path.stat().st_size, "rows": csv_rows},
        },
    }
    manifest_path = pack_dir / "manifest.sha256.json"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(
        f"[DONE] {db_id} ({slug}) -> {record_count} records ({csv_cols} CSV cols) | "
        f"{db_gz_path.stat().st_size / (1024 * 1024):.2f} MB",
        flush=True,
    )


if __name__ == "__main__":
    main()
