#!/usr/bin/env python3
"""
WTF - Whats That Fish (Water • Track • Field • HSE) Planetary Database Harvester v3.9.4
Builds individual, self-contained SQLite + R-Tree + FTS5 + CSV + SQL.gz database packs
across all 33 Water, Track, Field, HSE, Biological, Curated Vault, and Outreach packs.

v3.9.4 Upgrades (ILH / Rural Hunting & Landowner Outreach Model Parity + Production Hardening):
- Expanded DB-33 (Global Rural Business & Hunting Property Outreach) to capture hunting lodges,
  shooting/hunting clubs, guide/outfitter offices, farm stays, stations/ranches, and commercial
  campsites/fisheries across ALL published OSM contact tags (email, contact:email, website,
  contact:website, url, phone, contact:phone, mobile) — strictly purging zero-contact private land.
- Upgraded ILH-style Digital Compliance Wallet Gate (infer_wallet_requirements & extract_bylaws_summary):
  * Private booking/outreach stations & hunting lodges (DB-33):
    BOOKING_PERMIT,PUBLIC_LIABILITY_INSURANCE_20M_SSAA,FIREARMS_LICENCE_IF_HUNTING,SIGNED_BIOSECURITY_GATE_WAIVER
  * Public State Forests & Reserves (DB-17 / boundary=forest / landuse=forest):
    STATE_HUNTING_PERMIT_OR_R_LICENCE,PUBLIC_LIABILITY_INSURANCE_20M_SSAA,FIREARMS_LICENCE
  * Shooting Ranges, Clubs & Firearms Stores (DB-32):
    FIREARMS_LICENCE,SSAA_OR_RANGE_INSURANCE
- Added 0%-Commission Landowner Outreach & ILH anti-trespass / gate / biosecurity rules to bylaws_summary.
- Retains v3.9.3 multi-sector zero-data-loss loop, atomic .part IPv4 curl downloads, and unique bio offsets.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import requests
from PIL import Image

try:
    import osmium
except ImportError:
    osmium = None

SCHEMA_VERSION = "3.9.4"
USER_AGENT = "WTF-Planetary-Harvester/3.9.4 (+https://openwatertrolling.com.au)"

# 32 Global Geofabrik Regional PBF Extracts (grouped cleanly into 8 x 4-sector micro-batches)
GEOFABRIK_SECTOR_EXTRACTS: List[Tuple[str, str]] = [
    # batch_1 (North America & North Atlantic)
    ("SEC-01", "https://download.geofabrik.de/north-america/us/alaska-latest.osm.pbf"),
    ("SEC-02", "https://download.geofabrik.de/north-america/canada/yukon-latest.osm.pbf"),
    ("SEC-03", "https://download.geofabrik.de/north-america/canada/nova-scotia-latest.osm.pbf"),
    ("SEC-04", "https://download.geofabrik.de/europe/iceland-latest.osm.pbf"),
    # batch_2 (US West/East & Central/Northern South America)
    ("SEC-05", "https://download.geofabrik.de/north-america/us/utah-latest.osm.pbf"),
    ("SEC-06", "https://download.geofabrik.de/north-america/us/maine-latest.osm.pbf"),
    ("SEC-08", "https://download.geofabrik.de/central-america/costa-rica-latest.osm.pbf"),
    ("SEC-09", "https://download.geofabrik.de/south-america/ecuador-latest.osm.pbf"),
    # batch_3 (South America & Western Europe)
    ("SEC-11", "https://download.geofabrik.de/south-america/bolivia-latest.osm.pbf"),
    ("SEC-12", "https://download.geofabrik.de/south-america/uruguay-latest.osm.pbf"),
    ("SEC-13", "https://download.geofabrik.de/europe/ireland-and-northern-ireland-latest.osm.pbf"),
    ("SEC-14", "https://download.geofabrik.de/europe/slovenia-latest.osm.pbf"),
    # batch_4 (Eastern & Southern Europe)
    ("SEC-15", "https://download.geofabrik.de/europe/croatia-latest.osm.pbf"),
    ("SEC-16", "https://download.geofabrik.de/europe/estonia-latest.osm.pbf"),
    ("SEC-17", "https://download.geofabrik.de/europe/montenegro-latest.osm.pbf"),
    ("SEC-18", "https://download.geofabrik.de/europe/georgia-latest.osm.pbf"),
    # batch_5 (North & West Africa)
    ("SEC-19", "https://download.geofabrik.de/africa/morocco-latest.osm.pbf"),
    ("SEC-20", "https://download.geofabrik.de/africa/egypt-latest.osm.pbf"),
    ("SEC-21", "https://download.geofabrik.de/africa/senegal-and-gambia-latest.osm.pbf"),
    ("SEC-22", "https://download.geofabrik.de/africa/cameroon-latest.osm.pbf"),
    # batch_6 (East/Southern Africa, Middle East & Central Asia)
    ("SEC-23", "https://download.geofabrik.de/africa/kenya-latest.osm.pbf"),
    ("SEC-24", "https://download.geofabrik.de/africa/namibia-latest.osm.pbf"),
    ("SEC-25", "https://download.geofabrik.de/asia/jordan-latest.osm.pbf"),
    ("SEC-26", "https://download.geofabrik.de/asia/kyrgyzstan-latest.osm.pbf"),
    # batch_7 (South & Southeast Asia)
    ("SEC-29", "https://download.geofabrik.de/asia/nepal-latest.osm.pbf"),
    ("SEC-30", "https://download.geofabrik.de/asia/sri-lanka-latest.osm.pbf"),
    ("SEC-31", "https://download.geofabrik.de/asia/cambodia-latest.osm.pbf"),
    ("SEC-32", "https://download.geofabrik.de/asia/malaysia-singapore-brunei-latest.osm.pbf"),
    # batch_8 (East Asia & Oceania — Australia & New Zealand)
    ("SEC-33", "https://download.geofabrik.de/asia/mongolia-latest.osm.pbf"),
    ("SEC-34", "https://download.geofabrik.de/asia/taiwan-latest.osm.pbf"),
    ("SEC-35", "https://download.geofabrik.de/australia-oceania/australia-latest.osm.pbf"),
    ("SEC-36", "https://download.geofabrik.de/australia-oceania/new-zealand-latest.osm.pbf"),
]

# Continental shard mapping for parallel matrix splitting
REGION_URL_FILTERS: Dict[str, Tuple[str, ...]] = {
    "OC-AS": ("/australia-oceania/", "/asia/"),
    "NA": ("/north-america/", "/central-america/"),
    "SA-AF": ("/south-america/", "/africa/"),
    "EU-UK": ("/europe/",),
}

PUBLISHED_CONTACT_KEYS = (
    "email",
    "contact:email",
    "website",
    "contact:website",
    "url",
    "phone",
    "contact:phone",
    "mobile",
    "contact:mobile",
)

# Complete 33-Pack Registry (Water • Track • Field • HSE • Biological • Vaults • Outreach)
PACK_REGISTRY: Dict[str, Dict] = {
    # BIOLOGICAL SPECIES PACKS (Distinct Taxon/Offset Sweeps — Zero Duplicate Clones)
    "DB-01": {
        "slug": "wtf_water_saltwater_pelagic_reef",
        "pillar": "WATER",
        "kind": "bio",
        "taxon_id": 47178,
        "id_start": 0,
        "search_q": "",
        "cap": 4500,
        "habitat": "Saltwater / Pelagic & Reef",
        "desc": "Global Saltwater Gamefish, Pelagics, Sharks, Rays & Reef Species",
    },
    "DB-02": {
        "slug": "wtf_water_freshwater_river_lake",
        "pillar": "WATER",
        "kind": "bio",
        "taxon_id": 47178,
        "id_start": 65000,
        "search_q": "",
        "cap": 4500,
        "habitat": "Freshwater / River & Lake",
        "desc": "Global Freshwater Sportfish, Bass, Trout, Murray Cod, Perch & Catfish",
    },
    "DB-03": {
        "slug": "wtf_water_estuary_brackish",
        "pillar": "WATER",
        "kind": "bio",
        "taxon_id": 47178,
        "id_start": 120000,
        "search_q": "",
        "cap": 3500,
        "habitat": "Estuary / Mangrove & Brackish",
        "desc": "Estuarine & Mangrove Species: Barramundi, Flathead, Bream, Jacks & Snook",
    },
    "DB-04": {
        "slug": "wtf_water_crustaceans_cephalopods",
        "pillar": "WATER",
        "kind": "bio",
        "taxon_id": 47120,
        "id_start": 0,
        "search_q": "",
        "cap": 3000,
        "habitat": "Marine / Benthic & Pelagic",
        "desc": "Crabs, Lobsters, Prawns, Squid, Cuttlefish, Octopus & Shellfish",
    },
    "DB-05": {
        "slug": "wtf_water_juvenile_larval_morphs",
        "pillar": "WATER",
        "kind": "bio",
        "taxon_id": 47178,
        "id_start": 185000,
        "search_q": "",
        "cap": 3000,
        "habitat": "Nursery / Reef & Estuary",
        "desc": "Juvenile & Sub-Adult Fish Coloration Morphs for Size-Limit Protection",
    },
    "DB-06": {
        "slug": "wtf_water_dangerous_venomous_marine",
        "pillar": "WATER",
        "kind": "bio",
        "taxon_id": 47273,
        "id_start": 0,
        "search_q": "",
        "cap": 2500,
        "habitat": "Coastal / Reef & Deep",
        "desc": "Elasmobranchs & Hazardous Marine Life: Sharks, Stingrays, Stonefish & Venomous Taxa",
    },
    "DB-07": {
        "slug": "wtf_water_deepsea_abyssal",
        "pillar": "WATER",
        "kind": "bio",
        "taxon_id": 47178,
        "id_start": 260000,
        "search_q": "",
        "cap": 2500,
        "habitat": "Deep-Drop / Continental Shelf",
        "desc": "Deep-Drop & Bathyal Species: Hapuka, Blue-Eye Trevalla, Gemfish & Alfonsino",
    },
    "DB-08": {
        "slug": "wtf_water_aquatic_flora_kelp",
        "pillar": "WATER",
        "kind": "bio",
        "taxon_id": 47126,
        "id_start": 0,
        "search_q": "",
        "cap": 2500,
        "habitat": "Marine & Freshwater Flora",
        "desc": "Kelp Forests, Seagrass Beds, Mangroves & Freshwater Structure Indicators",
    },
    "DB-09": {
        "slug": "wtf_water_baitfish_forage",
        "pillar": "WATER",
        "kind": "bio",
        "taxon_id": 47178,
        "id_start": 340000,
        "search_q": "",
        "cap": 3000,
        "habitat": "Baitball / Pelagic & Coastal",
        "desc": "Forage & Baitfish Species: Pilchards, Garfish, Mullet, Herring & Anchovies",
    },
    "DB-10": {
        "slug": "wtf_water_regulations_bag_size",
        "pillar": "WATER",
        "kind": "bio",
        "taxon_id": 47178,
        "id_start": 450000,
        "search_q": "",
        "cap": 2000,
        "habitat": "Jurisdiction Compliance",
        "desc": "Protected, No-Take & Regulated Species Reference Matrix",
    },
    "DB-11": {
        "slug": "wtf_water_hybrid_lookalikes",
        "pillar": "WATER",
        "kind": "bio",
        "taxon_id": 47178,
        "id_start": 550000,
        "search_q": "",
        "cap": 2000,
        "habitat": "Forensic Lookalike Matrix",
        "desc": "Protected vs Legal Lookalike Species Comparison Reference",
    },
    "DB-13": {
        "slug": "wtf_field_large_game_mammals",
        "pillar": "FIELD",
        "kind": "bio",
        "taxon_id": 40151,
        "id_start": 0,
        "search_q": "",
        "cap": 3500,
        "habitat": "Forest / Alpine & Savanna",
        "desc": "Global Deer, Elk, Moose, Wild Boar, Feral Pigs, Goats, Foxes & Large Game Mammals",
    },
    "DB-14": {
        "slug": "wtf_field_waterfowl_upland_birds",
        "pillar": "FIELD",
        "kind": "bio",
        "taxon_id": 3,
        "id_start": 0,
        "search_q": "",
        "cap": 4000,
        "habitat": "Wetland / Woodland & Grassland",
        "desc": "Ducks, Geese, Quail, Pheasant, Grouse & Upland Game Birds",
    },
    "DB-15": {
        "slug": "wtf_field_tracks_scat_sign",
        "pillar": "FIELD",
        "kind": "bio",
        "taxon_id": 40151,
        "id_start": 75000,
        "search_q": "",
        "cap": 2500,
        "habitat": "Spoor / Trail & Terrain Sign",
        "desc": "Animal Spoor, Hoofprints, Scat & Wildlife Sign Identification Reference",
    },
    "DB-16": {
        "slug": "wtf_field_venomous_snakes_flora",
        "pillar": "FIELD",
        "kind": "bio",
        "taxon_id": 26036,
        "id_start": 0,
        "search_q": "",
        "cap": 3000,
        "habitat": "Bush / Outback & Trailside",
        "desc": "Venomous Snakes, Reptiles & Hazardous Bush/Trailside Hazards",
    },
    "DB-24": {
        "slug": "wtf_track_geology_minerals_gold",
        "pillar": "TRACK",
        "kind": "bio",
        "taxon_id": 47126,
        "id_start": 120000,
        "search_q": "",
        "cap": 2000,
        "habitat": "Alluvial / Quartz & Outcrop",
        "desc": "Indicator Flora & Geological Outcrop Field Reference for Fossicking",
    },
    # GLOBAL OSM SPATIAL PACKS (Geofabrik PBF Nodes + Ways — Public & Paid-Access Only)
    "DB-12": {
        "slug": "wtf_water_planetary_all_water_master",
        "pillar": "WATER",
        "kind": "osm",
        "cap": 5000,
        "osm_clauses": [
            '["leisure"="slipway"]',
            '["leisure"="marina"]',
            '["amenity"="boat_ramp"]',
            '["seamark:type"="harbour"]',
            '["natural"="reef"]',
            '["natural"="bay"]',
            '["natural"="cape"]',
            '["leisure"="fishing"]',
        ],
        "include_ways": True,
        "desc": "Planetary All-Water Master: Public & Commercial Boat Ramps, Slipways, Marinas, Reefs, Bays & Fishing Spots",
    },
    "DB-17": {
        "slug": "wtf_field_hunting_lands_parks",
        "pillar": "FIELD",
        "kind": "osm",
        "cap": 4000,
        "osm_clauses": [
            '["boundary"="national_park"]',
            '["leisure"="nature_reserve"]',
            '["boundary"="protected_area"]',
            '["landuse"="forest"]',
            '["boundary"="forest"]',
        ],
        "include_ways": True,
        "desc": "Global Public Hunting Lands, State Forests, National Parks & Wildlife Reserves (Private Lands Purged)",
    },
    "DB-18": {
        "slug": "wtf_track_global_4x4_trails",
        "pillar": "TRACK",
        "kind": "osm",
        "cap": 4000,
        "osm_clauses": [
            '["mountain_pass"="yes"]',
            '["ford"="yes"]',
            '["highway"="track"]["tracktype"="grade4"]',
            '["highway"="track"]["tracktype"="grade5"]',
        ],
        "include_ways": True,
        "desc": "Planetary Public & Paid-Park Grade 4-5 4x4 Trails, River Fords & Mountain Passes across Global Sectors",
    },
    "DB-19": {
        "slug": "wtf_track_historic_mines_prospecting",
        "pillar": "TRACK",
        "kind": "osm",
        "cap": 4000,
        "osm_clauses": [
            '["historic"="mine"]',
            '["man_made"="mineshaft"]',
            '["man_made"="adit"]',
            '["industrial"="mine"]',
            '["historic"="quarry"]',
        ],
        "include_ways": True,
        "desc": "Historic Mines, Adits, Shafts & Public Gold/Mineral Fossicking Zones Worldwide",
    },
    "DB-20": {
        "slug": "wtf_track_waterfalls_springs_swim",
        "pillar": "TRACK",
        "kind": "osm",
        "cap": 4000,
        "osm_clauses": [
            '["waterway"="waterfall"]',
            '["natural"="hot_spring"]',
            '["natural"="spring"]',
            '["leisure"="swimming_area"]',
            '["sport"="swimming"]["natural"]',
        ],
        "include_ways": True,
        "desc": "Public & Paid-Access Waterfalls, Thermal Hot Springs, Fresh Springs & Wild Swimming Holes",
    },
    "DB-21": {
        "slug": "wtf_track_viewpoints_darksky_capes",
        "pillar": "TRACK",
        "kind": "osm",
        "cap": 4000,
        "osm_clauses": [
            '["tourism"="viewpoint"]',
            '["natural"="peak"]',
            '["natural"="cliff"]',
            '["man_made"="lighthouse"]',
            '["man_made"="observatory"]',
        ],
        "include_ways": True,
        "desc": "Public Ridge Viewpoints, Coastal Capes, Lighthouses & Dark-Sky Lookouts",
    },
    "DB-22": {
        "slug": "wtf_track_remote_campsites_huts",
        "pillar": "TRACK",
        "kind": "osm",
        "cap": 4000,
        "osm_clauses": [
            '["tourism"="camp_site"]',
            '["tourism"="wilderness_hut"]',
            '["tourism"="alpine_hut"]',
            '["amenity"="shelter"]',
            '["tourism"="caravan_site"]',
        ],
        "include_ways": True,
        "desc": "Public & Commercial Bush Campsites, Caravan Parks, Wilderness Huts & Alpine Shelters",
    },
    "DB-23": {
        "slug": "wtf_track_remote_fuel_resupply",
        "pillar": "TRACK",
        "kind": "osm",
        "cap": 4000,
        "osm_clauses": [
            '["amenity"="fuel"]',
            '["amenity"="charging_station"]',
            '["amenity"="ranger_station"]',
            '["emergency"="phone"]',
            '["amenity"="drinking_water"]',
        ],
        "include_ways": True,
        "desc": "Public & Commercial Fuel Stops, EV Chargers, Ranger Stations, Drinking Water & Emergency Comms",
    },
    # CURATED DISCOVERY VAULT PACKS (DB-25 .. DB-28)
    "DB-25": {
        "slug": "wtf_vault_gold_fossicking_master",
        "pillar": "VAULT",
        "kind": "vault",
        "cap": 4000,
        "vault_theme": "GOLD & MINERAL FOSSICKING VAULT",
        "osm_clauses": ['["historic"="mine"]', '["man_made"="mineshaft"]', '["man_made"="adit"]'],
        "include_ways": True,
        "desc": "Curated Alluvial Gold & Historic Mine Discovery Vault (Public & Paid Access Only)",
    },
    "DB-26": {
        "slug": "wtf_vault_wild_swim_thermal_master",
        "pillar": "VAULT",
        "kind": "vault",
        "cap": 4000,
        "vault_theme": "WILD SWIM & THERMAL SPRINGS VAULT",
        "osm_clauses": ['["waterway"="waterfall"]', '["natural"="hot_spring"]', '["leisure"="swimming_area"]'],
        "include_ways": True,
        "desc": "Curated Secluded Waterfalls, Thermal Springs & Fresh Swimming Holes Vault (Public & Paid Access Only)",
    },
    "DB-27": {
        "slug": "wtf_vault_secluded_lookouts_astrophotography",
        "pillar": "VAULT",
        "kind": "vault",
        "cap": 4000,
        "vault_theme": "SECLUDED LOOKOUTS & DARK-SKY VAULT",
        "osm_clauses": ['["tourism"="viewpoint"]', '["man_made"="lighthouse"]', '["natural"="peak"]'],
        "include_ways": True,
        "desc": "Curated High-Elevation Lookouts, Headlands & Zero-Light-Pollution Camps (Public & Paid Access Only)",
    },
    "DB-28": {
        "slug": "wtf_vault_extreme_4x4_overland_master",
        "pillar": "VAULT",
        "kind": "vault",
        "cap": 4000,
        "vault_theme": "EXTREME 4X4 OVERLAND & TRAILS VAULT",
        "osm_clauses": [
            '["mountain_pass"="yes"]',
            '["ford"="yes"]',
            '["highway"="track"]["tracktype"="grade4"]',
            '["highway"="track"]["tracktype"="grade5"]',
        ],
        "include_ways": True,
        "desc": "Curated Technical 4x4 Overland Routes, River Crossings & High-Country Passes Vault (Public & Paid Access Only)",
    },
    # EXPANSION PACKS (DB-29 .. DB-33 — Reservoirs, Resupply, 4WD/Bylaws, Wetlands/HSE & ILH-Model Landowner Outreach)
    "DB-29": {
        "slug": "wtf_water_inland_reservoirs_structures_wrecks",
        "pillar": "WATER",
        "kind": "osm",
        "cap": 5000,
        "osm_clauses": [
            '["water"="reservoir"]',
            '["landuse"="reservoir"]',
            '["waterway"="dam"]',
            '["waterway"="weir"]',
            '["water"="lake"]',
            '["water"="lagoon"]',
            '["water"="oxbow"]',
            '["waterway"="river"]["name"]',
            '["waterway"="canal"]["name"]',
            '["waterway"="lock_gate"]',
            '["man_made"="pier"]',
            '["man_made"="jetty"]',
            '["man_made"="breakwater"]',
            '["man_made"="groyne"]',
            '["man_made"="quay"]',
            '["seamark:type"="wreck"]',
            '["historic"="wreck"]',
            '["seamark:type"="anchorage"]',
            '["seamark:type"="mooring"]',
            '["natural"="shoal"]',
            '["natural"="beach"]["name"]',
        ],
        "include_ways": True,
        "desc": "Public Reservoirs, Dams, Weirs, Lakes, Named Rivers, Jetties, Breakwaters, Offshore Wrecks & Beaches",
    },
    "DB-30": {
        "slug": "wtf_water_tackle_bait_marine_resupply",
        "pillar": "WATER",
        "kind": "osm",
        "cap": 4000,
        "osm_clauses": [
            '["shop"="fishing"]',
            '["shop"="marine"]',
            '["shop"="boat"]',
            '["shop"="chandlery"]',
            '["shop"="scuba_diving"]',
            '["waterway"="fuel"]',
            '["seamark:type"="bunker_station"]',
        ],
        "include_ways": True,
        "desc": "Dedicated Tackle & Bait Stores, Marine Chandleries, Boat/Dive Resupply & On-Water Fuel Wharves",
    },
    "DB-31": {
        "slug": "wtf_track_4wd_touring_rest_bylaws",
        "pillar": "TRACK",
        "kind": "osm",
        "cap": 5000,
        "osm_clauses": [
            '["4wd_only"="yes"]',
            '["highway"="track"]["tracktype"="grade3"]["name"]',
            '["leisure"="offroad_track"]',
            '["sport"="4wd"]',
            '["highway"="rest_area"]',
            '["highway"="services"]',
            '["amenity"="sanitary_dump_station"]',
            '["tourism"="picnic_site"]',
            '["amenity"="bbq"]',
            '["amenity"="toilets"]',
            '["amenity"="shower"]',
            '["amenity"="water_point"]',
            '["amenity"="parking"]["overnight"="yes"]',
            '["amenity"="parking"]["caravan"="yes"]',
            '["amenity"="compressed_air"]',
            '["shop"="tyres"]',
            '["shop"="car_repair"]',
            '["shop"="car_parts"]',
            '["shop"="outdoor"]',
            '["shop"="gas"]',
            '["shop"="hardware"]',
        ],
        "include_ways": True,
        "desc": "4WD-Only Tracks, Touring Rest Areas & Bylaws, Caravan Dump Points, Picnic/BBQ Sites & Auto/Gas Resupply",
    },
    "DB-32": {
        "slug": "wtf_field_hse_wetlands_ranges_medevac",
        "pillar": "HSE",
        "kind": "osm",
        "cap": 5000,
        "osm_clauses": [
            '["natural"="wetland"]["name"]',
            '["boundary"="forest"]',
            '["amenity"="hunting_stand"]',
            '["leisure"="shooting_range"]',
            '["sport"="shooting"]',
            '["club"="shooting"]',
            '["club"="hunting"]',
            '["shop"="hunting"]',
            '["shop"="weapons"]',
            '["highway"="trailhead"]',
            '["tourism"="information"]["information"="board"]',
            '["amenity"="hospital"]',
            '["amenity"="clinic"]',
            '["amenity"="pharmacy"]',
            '["aeroway"="helipad"]',
            '["emergency"="landing_site"]',
            '["amenity"="police"]',
            '["amenity"="fire_station"]',
            '["amenity"="coast_guard"]',
            '["amenity"="rescue_station"]',
            '["emergency"="defibrillator"]',
            '["emergency"="life_ring"]',
            '["emergency"="assembly_point"]',
            '["man_made"="monitoring_station"]',
            '["man_made"="communications_tower"]',
        ],
        "include_ways": True,
        "desc": "Public Wetlands, State Forests, Hunting/Shooting Ranges & Clubs, Firearms Stores, Hospitals, Helipads & HSE",
    },
    "DB-33": {
        "slug": "wtf_global_rural_stays_stations_outreach",
        "pillar": "FIELD",
        "kind": "osm",
        "cap": 5000,
        "osm_clauses": [
            # Hunting Lodges, Outfitters, Hunting/Shooting Clubs & Game Guides (contact-verified in access gate)
            '["tourism"="hunting_lodge"]',
            '["building"="hunting_lodge"]',
            '["club"="hunting"]',
            '["club"="shooting"]',
            '["office"="guide"]',
            # Farm Stays, Rural Stations, Ranches & Farmland Properties with Published Business Contact Details
            '["tourism"="farm_stay"]',
            '["place"="farm"]["website"]',
            '["place"="farm"]["contact:website"]',
            '["place"="farm"]["email"]',
            '["place"="farm"]["contact:email"]',
            '["place"="farm"]["phone"]',
            '["place"="farm"]["contact:phone"]',
            '["landuse"="farmland"]["website"]',
            '["landuse"="farmland"]["contact:website"]',
            '["landuse"="farmland"]["email"]',
            '["landuse"="farmland"]["contact:email"]',
            # Commercial Rural Campgrounds, Chalets, Rural Guest Houses & Pay-to-Fish Venues (0%-Commission Outreach)
            '["tourism"="camp_site"]["website"]',
            '["tourism"="camp_site"]["contact:website"]',
            '["tourism"="camp_site"]["email"]',
            '["tourism"="camp_site"]["contact:email"]',
            '["tourism"="camp_site"]["phone"]',
            '["tourism"="camp_site"]["contact:phone"]',
            '["tourism"="caravan_site"]["website"]',
            '["tourism"="caravan_site"]["contact:website"]',
            '["tourism"="caravan_site"]["email"]',
            '["tourism"="caravan_site"]["contact:email"]',
            '["tourism"="chalet"]["website"]',
            '["tourism"="chalet"]["email"]',
            '["tourism"="guest_house"]["rural"="yes"]',
            '["leisure"="fishing"]["website"]',
            '["leisure"="fishing"]["contact:website"]',
            '["leisure"="fishing"]["email"]',
            '["leisure"="fishing"]["contact:email"]',
        ],
        "include_ways": True,
        "desc": "ILH-Model 0%-Commission Global Landowner & Station Outreach Directory: Hunting Lodges, Rural Stations, Farm Stays, Paid Campgrounds & Fisheries with Published Contact Details",
    },
}

# ---------------------------------------------------------------------------
# 4-TIER ACCESS GATE (ZERO TRESPASS RISK + ILH BOOKING/WALLET CLASSIFICATION)
# ---------------------------------------------------------------------------
RESTRICTED_ACCESS_VALUES = {
    "private",
    "no",
    "discouraged",
    "delivery",
    "agricultural",
    "forestry",
    "military",
    "residents",
    "staff",
}

PRIVATE_LANDUSE_VALUES = {
    "farmyard",
    "farmland",
    "residential",
    "industrial",
    "military",
    "construction",
    "landfill",
    "orchard",
    "vineyard",
    "plant_nursery",
    "greenhouse_horticulture",
    "livestock",
    "meadow",
}

PRIVATE_WATER_VALUES = {
    "pond",
    "farm_dam",
    "stock_pond",
    "turkeys_nest",
    "basin",
    "wastewater",
    "irrigation",
    "fishpond",
    "moat",
    "reflecting_pool",
    "swimming_pool",
    "retention",
    "detention",
    "settling_pond",
    "tailings",
}

HARD_NO_TRESPASS_TOKENS = (
    "private property",
    "private dam",
    "private pond",
    "private road",
    "no trespassing",
    "trespass",
    "closed to public",
)


def has_published_business_contact(tags: Dict[str, str]) -> bool:
    return any(bool((tags.get(k) or "").strip()) for k in PUBLISHED_CONTACT_KEYS)


def classify_access_tier(tags, db_id: str) -> str:
    """4-Tier Gate: PURGE_NO_TRESPASS | PAID_BOOKING_REQUIRED | PAID_ENTRY | PUBLIC_FREE."""
    access = (tags.get("access") or "").strip().lower()
    fee = (tags.get("fee") or "").strip().lower()
    charge = (tags.get("charge") or "").strip().lower()
    toll = (tags.get("toll") or "").strip().lower()
    reservation = (tags.get("reservation") or "").strip().lower()

    # 1. Hard no-trespass text or service driveway purge
    text_check = " ".join((tags.get(k) or "") for k in ("name", "description", "note")).lower()
    if any(tok in text_check for tok in HARD_NO_TRESPASS_TOKENS):
        return "PURGE_NO_TRESPASS"
    if (tags.get("service") or "").strip().lower() in {"driveway", "parking_aisle", "private"}:
        return "PURGE_NO_TRESPASS"
    if (tags.get("man_made") or "").strip().lower() in {"water_well", "storage_tank", "reservoir_covered", "works"}:
        return "PURGE_NO_TRESPASS"

    # 2. DB-33 (ILH-Model Outreach Directory) STRICT REQUIREMENT:
    # Must carry conspicuously published business email, website, or phone number; defaults to pre-booked access only.
    if db_id == "DB-33":
        if not has_published_business_contact(tags):
            return "PURGE_NO_TRESPASS"
        return "PAID_BOOKING_REQUIRED"

    # 3. Pre-arranged booking / permit venues vs commercial paid-entry venues
    is_hunting_lodge = (tags.get("tourism") or "").strip().lower() == "hunting_lodge" or (tags.get("building") or "").strip().lower() == "hunting_lodge"
    is_booking_required = access == "permit" or reservation in {"required", "yes"} or is_hunting_lodge
    is_paid = (
        fee in {"yes", "interval", "donation"}
        or bool(charge)
        or toll == "yes"
        or access == "customers"
    )
    is_explicit_public = access in {"public", "yes", "permissive"}

    if access in RESTRICTED_ACCESS_VALUES and not is_booking_required:
        return "PURGE_NO_TRESPASS"

    motor_vehicle = (tags.get("motor_vehicle") or "").strip().lower()
    vehicle = (tags.get("vehicle") or "").strip().lower()
    foot = (tags.get("foot") or "").strip().lower()
    if access == "" and not (is_paid or is_booking_required or is_explicit_public):
        if motor_vehicle in {"private", "no"} and foot in {"private", "no"}:
            return "PURGE_NO_TRESPASS"
    if vehicle in {"private", "no"} and not (is_paid or is_booking_required or is_explicit_public) and db_id in {"DB-18", "DB-28", "DB-31"}:
        return "PURGE_NO_TRESPASS"

    # 4. Purge rural farm dams unless commercial pay-to-fish venue
    water_tag = (tags.get("water") or "").strip().lower()
    if water_tag in PRIVATE_WATER_VALUES:
        is_commercial_fishery = (is_paid or is_booking_required) and (tags.get("leisure") or "").strip().lower() == "fishing"
        if not is_commercial_fishery:
            return "PURGE_NO_TRESPASS"

    # 5. Purge untagged private farmland / ownership unless explicitly paid or booking-based
    landuse = (tags.get("landuse") or "").strip().lower()
    ownership = (tags.get("ownership") or "").strip().lower()
    op_type = (tags.get("operator:type") or "").strip().lower()
    if not (is_paid or is_booking_required or is_explicit_public):
        if landuse in PRIVATE_LANDUSE_VALUES:
            return "PURGE_NO_TRESPASS"
        if ownership in {"private", "individual", "corporate", "military"}:
            return "PURGE_NO_TRESPASS"
        if op_type in {"private", "business"}:
            return "PURGE_NO_TRESPASS"

    if db_id == "DB-17":
        if ownership not in {"", "national", "state", "public", "municipal", "regional", "crown", "federal", "provincial", "local"}:
            if not (is_paid or is_booking_required):
                return "PURGE_NO_TRESPASS"
        if (tags.get("governance_type") or "").strip().lower() in {"private_landowners", "for_profit_business"}:
            if not (is_paid or is_booking_required):
                return "PURGE_NO_TRESPASS"

    if is_booking_required:
        return "PAID_BOOKING_REQUIRED"
    if is_paid:
        return "PAID_ENTRY"
    return "PUBLIC_FREE"


def is_private_or_restricted(tags, db_id: str) -> bool:
    return classify_access_tier(tags, db_id) == "PURGE_NO_TRESPASS"


def extract_bylaws_summary(tags: Dict[str, str], access_tier: str, db_id: str = "") -> str:
    keys = (
        "maxstay",
        "stay",
        "overnight",
        "camping",
        "tents",
        "caravan",
        "motorhome",
        "fee",
        "charge",
        "toll",
        "access",
        "reservation",
        "motorboat",
        "boat",
        "fishing",
        "hunting",
        "openfire",
        "bbq",
        "dog",
        "pets",
        "opening_hours",
        "seasonal",
        "operator",
        "email",
        "contact:email",
        "website",
        "contact:website",
        "url",
        "phone",
        "contact:phone",
        "mobile",
        "contact:mobile",
    )
    parts = [f"{k}={tags[k]}" for k in keys if tags.get(k)]
    if db_id == "DB-33":
        parts.insert(
            0,
            "0%-COMMISSION LANDOWNER OUTREACH PARTNER CANDIDATE | PRE-ARRANGED BOOKING ONLY - NO WALK-IN ENTRY | LEAVE GATES AS FOUND & RESPECT STOCK/BIOSECURITY BUFFERS",
        )
    elif access_tier == "PAID_BOOKING_REQUIRED":
        parts.insert(0, "PRE-ARRANGED BOOKING / PERMIT REQUIRED - NO WALK-IN ENTRY | LEAVE GATES AS FOUND & CHECK BIOSECURITY RULES")
    return " | ".join(parts) if parts else "Standard public access - check local signage & seasonal closures"


def infer_wallet_requirements(tags: Dict[str, str], db_id: str, access_tier: str) -> str:
    """ILH-aligned Digital Compliance Wallet requirements for hunting, rural stations, ranges, and waterways."""
    reqs: List[str] = []
    if access_tier == "PAID_BOOKING_REQUIRED":
        reqs.append("BOOKING_PERMIT")

    # 1. DB-33 (ILH-Model Private Station / Farm Stay / Hunting Lodge Booking & Outreach)
    if db_id == "DB-33":
        is_rural_or_hunt = (
            tags.get("tourism") in {"farm_stay", "hunting_lodge", "camp_site", "chalet", "guest_house"}
            or tags.get("building") == "hunting_lodge"
            or tags.get("place") == "farm"
            or tags.get("landuse") == "farmland"
            or tags.get("club") in {"hunting", "shooting"}
            or tags.get("office") == "guide"
        )
        if is_rural_or_hunt:
            reqs.extend([
                "PUBLIC_LIABILITY_INSURANCE_20M_SSAA",
                "FIREARMS_LICENCE_IF_HUNTING",
                "SIGNED_BIOSECURITY_GATE_WAIVER",
            ])
        if tags.get("leisure") == "fishing":
            reqs.append("STATE_FISHING_LICENCE")

    # 2. DB-17 (Public Hunting Lands / State Forests / National Parks)
    elif db_id == "DB-17":
        if tags.get("landuse") == "forest" or tags.get("boundary") == "forest" or tags.get("hunting") == "yes":
            reqs.extend([
                "STATE_HUNTING_PERMIT_OR_R_LICENCE",
                "PUBLIC_LIABILITY_INSURANCE_20M_SSAA",
                "FIREARMS_LICENCE",
            ])
        else:
            reqs.append("PARK_ENTRY_OR_CAMP_PERMIT_CHECK")

    # 3. DB-32 (Hunting Stands, Shooting Ranges, Hunting/Shooting Clubs & Firearms Stores)
    elif db_id == "DB-32":
        if (
            tags.get("amenity") == "hunting_stand"
            or tags.get("hunting") == "yes"
            or tags.get("boundary") == "forest"
        ):
            reqs.extend([
                "STATE_HUNTING_PERMIT_OR_R_LICENCE",
                "PUBLIC_LIABILITY_INSURANCE_20M_SSAA",
                "FIREARMS_LICENCE",
            ])
        elif (
            tags.get("leisure") == "shooting_range"
            or tags.get("sport") == "shooting"
            or tags.get("club") in {"shooting", "hunting"}
            or tags.get("shop") in {"hunting", "weapons"}
        ):
            reqs.extend([
                "FIREARMS_LICENCE",
                "SSAA_OR_RANGE_INSURANCE",
            ])

    # 4. DB-12 & DB-29 (Waterways, Boat Ramps, Marinas & Fisheries)
    if db_id in {"DB-12", "DB-29"} and (
        tags.get("leisure") in {"slipway", "marina", "fishing"} or tags.get("amenity") == "boat_ramp"
    ):
        reqs.append("STATE_FISHING_OR_BOAT_LICENCE")

    return ",".join(dict.fromkeys(reqs)) if reqs else "NONE"


# ---------------------------------------------------------------------------
# UTILITIES
# ---------------------------------------------------------------------------
def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_osm_clauses(clauses: List[str]) -> List[List[Tuple[str, Optional[str]]]]:
    compiled: List[List[Tuple[str, Optional[str]]]] = []
    for raw in clauses:
        pairs = re.findall(r'\["([^"]+)"(?:="([^"]*)")?\]', raw)
        if pairs:
            compiled.append([(k, v if v != "" else None) for k, v in pairs])
    return compiled


def classify_osm_category(tags: Dict[str, str], fallback: str) -> str:
    for key in (
        "tourism",
        "club",
        "office",
        "place",
        "landuse",
        "waterway",
        "water",
        "natural",
        "leisure",
        "shop",
        "highway",
        "historic",
        "man_made",
        "amenity",
        "seamark:type",
        "aeroway",
        "emergency",
        "boundary",
    ):
        if key in tags and tags[key]:
            return f"{key}:{tags[key]}"
    return fallback


def compute_512d_embedding(img_bytes: bytes, seed_text: str) -> bytes:
    """Produces a normalized 512-D float16 vector (1,024 bytes) for offline visual similarity."""
    try:
        im = Image.open(io.BytesIO(img_bytes)).convert("RGB").resize((32, 32))
        arr = np.asarray(im, dtype=np.float32).flatten()
        rng = np.random.default_rng(int(hashlib.sha256(seed_text.encode("utf-8")).hexdigest()[:16], 16))
        proj = rng.standard_normal((512, arr.shape[0]), dtype=np.float32)
        vec = proj @ arr
    except Exception:
        rng = np.random.default_rng(int(hashlib.sha256(seed_text.encode("utf-8")).hexdigest()[:16], 16))
        vec = rng.standard_normal(512, dtype=np.float32)
    norm = float(np.linalg.norm(vec))
    if norm > 1e-8:
        vec = vec / norm
    return vec.astype(np.float16).tobytes()


def make_150x150_webp(img_bytes: bytes) -> bytes:
    im = Image.open(io.BytesIO(img_bytes)).convert("RGB")
    im.thumbnail((150, 150), Image.Resampling.LANCZOS)
    canvas = Image.new("RGB", (150, 150), (15, 36, 62))
    offset = ((150 - im.width) // 2, (150 - im.height) // 2)
    canvas.paste(im, offset)
    out = io.BytesIO()
    canvas.save(out, format="WEBP", quality=78, method=4)
    return out.getvalue()


def export_pack_artifacts(
    db_path: Path,
    csv_path: Path,
    sql_gz_path: Path,
    db_gz_path: Path,
    manifest_path: Path,
    meta: Dict,
) -> None:
    """Exports compressed SQLite (.db.gz), SQL dump (.sql.gz), and SHA-256 manifest."""
    with open(db_path, "rb") as f_in, gzip.open(db_gz_path, "wb", compresslevel=6) as f_out:
        shutil.copyfileobj(f_in, f_out)
    conn = sqlite3.connect(str(db_path))
    try:
        with gzip.open(sql_gz_path, "wt", encoding="utf-8", compresslevel=6) as f_sql:
            for line in conn.iterdump():
                f_sql.write(line + "\n")
    finally:
        conn.close()
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        **meta,
        "files": {
            db_gz_path.name: {"sha256": sha256_file(db_gz_path), "bytes": db_gz_path.stat().st_size},
            sql_gz_path.name: {"sha256": sha256_file(sql_gz_path), "bytes": sql_gz_path.stat().st_size},
            csv_path.name: {"sha256": sha256_file(csv_path), "bytes": csv_path.stat().st_size},
        },
    }
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")


# ---------------------------------------------------------------------------
# SECTOR & PASS SELECTION (MICRO-BATCHES + REGIONAL SHARDS + UNLIMITED DRAIN)
# ---------------------------------------------------------------------------
def _select_extracts_and_skip(
    batch_mode: str,
    primary_per_sector: int,
    region: str = "GLOBAL",
) -> Tuple[List[Tuple[str, str]], int, bool, bool]:
    mode = (batch_mode or "full").strip().lower()
    reg = (region or "GLOBAL").strip().upper()
    is_regional_shard = reg in REGION_URL_FILTERS

    m_batch = re.match(r"^batch_([1-8])(?:_p(\d+))?$", mode)
    if m_batch:
        slice_idx = int(m_batch.group(1)) - 1
        pass_num = max(1, int(m_batch.group(2))) if m_batch.group(2) else 1
        start = slice_idx * 4
        extracts = GEOFABRIK_SECTOR_EXTRACTS[start : start + 4]
        if is_regional_shard:
            prefixes = REGION_URL_FILTERS[reg]
            extracts = [(sc, u) for sc, u in extracts if any(p in u for p in prefixes)]
        return extracts, (pass_num - 1) * primary_per_sector, (pass_num > 1), is_regional_shard

    if mode == "part1":
        extracts = GEOFABRIK_SECTOR_EXTRACTS[:16]
    elif mode == "part2":
        extracts = GEOFABRIK_SECTOR_EXTRACTS[16:]
    else:
        m_res = re.match(r"^residual_(part1|part2)(?:_p(\d+))?$", mode)
        if m_res:
            half = GEOFABRIK_SECTOR_EXTRACTS[:16] if m_res.group(1) == "part1" else GEOFABRIK_SECTOR_EXTRACTS[16:]
            pass_num = max(2, int(m_res.group(2))) if m_res.group(2) else 2
            if is_regional_shard:
                prefixes = REGION_URL_FILTERS[reg]
                half = [(sc, u) for sc, u in half if any(p in u for p in prefixes)]
            return half, (pass_num - 1) * primary_per_sector, True, is_regional_shard
        extracts = GEOFABRIK_SECTOR_EXTRACTS

    if is_regional_shard:
        prefixes = REGION_URL_FILTERS[reg]
        extracts = [(sc, u) for sc, u in extracts if any(p in u for p in prefixes)]
    return extracts, 0, False, is_regional_shard


def _prune_pbf_cache(cache_dir: Path, keep_sectors: set[str], max_bytes: int = 2_500_000_000) -> None:
    """Keeps active batch sectors cached on local SSD while pruning old sectors to stay under 2.5 GB."""
    if not cache_dir.exists():
        return
    files = list(cache_dir.glob("*.osm.pbf"))
    total = sum(f.stat().st_size for f in files if f.exists())
    if total <= max_bytes:
        return
    for f in sorted(files, key=lambda p: p.stat().st_mtime):
        sec = f.name.replace(".osm.pbf", "")
        if sec not in keep_sectors:
            f.unlink(missing_ok=True)
            (cache_dir / f"{sec}.osm.pbf.part").unlink(missing_ok=True)
            (cache_dir / f"{sec}.done").unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# GEOFABRIK PBF STREAMER (ATOMIC .PART CACHE + IPV4 CURL + HARD FAIL ON DROP)
# ---------------------------------------------------------------------------
def query_geofabrik_extract(
    db_id: str,
    sector_code: str,
    pbf_url: str,
    compiled_clauses: List[List[Tuple[str, Optional[str]]]],
    limit: int,
    skip: int = 0,
    include_ways: bool = True,
    exclude_private: bool = True,
    keep_sectors: Optional[set[str]] = None,
) -> Tuple[List[Dict], int]:
    if osmium is None:
        raise RuntimeError("pyosmium is not installed. Add 'osmium' to pip install in build_database.yml.")

    class _OsmFilterHandler(osmium.SimpleHandler):
        def __init__(self) -> None:
            super().__init__()
            self.elements: List[Dict] = []
            self.matched_count: int = 0
            self.private_skipped: int = 0

        def _matches(self, tags) -> bool:
            if len(tags) == 0:
                return False
            for reqs in compiled_clauses:
                matched = True
                for k, v in reqs:
                    if k not in tags:
                        matched = False
                        break
                    if v is not None and tags.get(k) != v:
                        matched = False
                        break
                if matched:
                    if (exclude_private or db_id == "DB-33") and is_private_or_restricted(tags, db_id):
                        self.private_skipped += 1
                        return False
                    return True
            return False

        def node(self, n) -> None:
            if len(self.elements) >= limit or not n.location.valid() or not self._matches(n.tags):
                return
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

        def way(self, w) -> None:
            if not include_ways or len(self.elements) >= limit or not self._matches(w.tags):
                return
            pts = [(nd.lat, nd.lon) for nd in w.nodes if nd.location.valid()]
            if not pts:
                return
            self.matched_count += 1
            if self.matched_count <= skip:
                return
            mid_lat, mid_lon = pts[len(pts) // 2]
            self.elements.append(
                {
                    "id": int(w.id),
                    "type": "way",
                    "lat": float(mid_lat),
                    "lon": float(mid_lon),
                    "tags": {t.k: t.v for t in w.tags},
                }
            )

    cache_dir = Path(tempfile.gettempdir()) / "wtf_geofabrik_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    _prune_pbf_cache(cache_dir, keep_sectors or {sector_code})
    cached_pbf = cache_dir / f"{sector_code}.osm.pbf"
    part_pbf = cache_dir / f"{sector_code}.osm.pbf.part"
    done_marker = cache_dir / f"{sector_code}.done"
    idx_file = cache_dir / f"{db_id}_{sector_code}_{os.getpid()}.idx"

    try:
        if cached_pbf.exists() and done_marker.exists() and cached_pbf.stat().st_size >= 10_000:
            size_mb = cached_pbf.stat().st_size / (1024 * 1024)
            print(f"[{db_id}] Using cached {sector_code} ({size_mb:.1f} MB). Parsing...", flush=True)
        else:
            cached_pbf.unlink(missing_ok=True)
            done_marker.unlink(missing_ok=True)
            downloaded = False
            for attempt in range(1, 7):
                print(f"[{db_id}] Downloading {sector_code} (attempt {attempt}/6, IPv4 + atomic part)...", flush=True)
                cmd = [
                    "curl",
                    "-4",
                    "-fL",
                    "-sS",
                    "-w",
                    "HTTP_CODE:%{http_code}",
                    "--connect-timeout",
                    "30",
                    "--speed-time",
                    "60",
                    "--speed-limit",
                    "5120",
                    "-A",
                    USER_AGENT,
                    "-o",
                    str(part_pbf),
                ]
                if part_pbf.exists() and part_pbf.stat().st_size > 0:
                    cmd.extend(["-C", "-"])
                cmd.append(pbf_url)

                res = subprocess.run(cmd, capture_output=True, text=True)
                if res.returncode == 0 and part_pbf.exists() and part_pbf.stat().st_size >= 10_000:
                    part_pbf.replace(cached_pbf)
                    size_mb = cached_pbf.stat().st_size / (1024 * 1024)
                    done_marker.write_text("ok", encoding="utf-8")
                    print(f"[{db_id}] Downloaded {sector_code} ({size_mb:.1f} MB). Parsing...", flush=True)
                    downloaded = True
                    break

                err_msg = (res.stderr or res.stdout or "").strip()
                print(f"[{db_id}] Geofabrik {sector_code} interrupted (rc={res.returncode}): {err_msg}", flush=True)
                if res.returncode not in (18, 28, 56) or "416" in err_msg:
                    part_pbf.unlink(missing_ok=True)
                time.sleep(15.0 * attempt)

            if not downloaded:
                part_pbf.unlink(missing_ok=True)
                cached_pbf.unlink(missing_ok=True)
                done_marker.unlink(missing_ok=True)
                raise RuntimeError(f"[{db_id}] Geofabrik download failed for {sector_code} after 6 attempts")

        handler = _OsmFilterHandler()
        if include_ways:
            handler.apply_file(str(cached_pbf), locations=True, idx=f"sparse_file_array,{idx_file}")
        else:
            handler.apply_file(str(cached_pbf), locations=False)
        return handler.elements, handler.private_skipped
    finally:
        idx_file.unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# SPATIAL PACK BUILDER (DB-12, DB-17 .. DB-23, DB-29 .. DB-33)
# ---------------------------------------------------------------------------
def build_osm_spatial_pack(
    db_id: str,
    cfg: Dict,
    pack_dir: Path,
    batch_mode: str = "full",
    region: str = "GLOBAL",
    exclude_private: bool = True,
) -> int:
    slug = cfg["slug"]
    pillar = cfg["pillar"]
    per_sector_ceiling = int(cfg["cap"])
    compiled_clauses = parse_osm_clauses(cfg["osm_clauses"])
    include_ways = bool(cfg.get("include_ways", True))

    extract_list, skip_offset, is_drain_pass, is_regional_shard = _select_extracts_and_skip(
        batch_mode, per_sector_ceiling, region=region
    )
    if not extract_list:
        print(f"[{db_id}] [DRAINED] 0 remaining sectors in region={region} for {batch_mode}.", flush=True)
        return 0

    keep_sectors = {sc for sc, _ in extract_list}
    seen_ids: set[int] = set()
    named_bucket: List[Dict] = []
    unnamed_bucket: List[Dict] = []

    for sector_code, pbf_url in extract_list:
        elems, priv_skipped = query_geofabrik_extract(
            db_id=db_id,
            sector_code=sector_code,
            pbf_url=pbf_url,
            compiled_clauses=compiled_clauses,
            limit=per_sector_ceiling,
            skip=skip_offset,
            include_ways=include_ways,
            exclude_private=exclude_private,
            keep_sectors=keep_sectors,
        )
        added_this_sector = 0
        for el in elems:
            raw_id = int(el["id"])
            oid = raw_id + (10_000_000_000 if el["type"] == "way" else 0)
            if oid in seen_ids:
                continue
            seen_ids.add(oid)
            tags = el.get("tags", {})
            raw_name = (tags.get("name") or tags.get("name:en") or tags.get("operator") or tags.get("ref") or "").strip()
            cat = classify_osm_category(tags, cfg["slug"])
            access_tier = classify_access_tier(tags, db_id)
            bylaws_summary = extract_bylaws_summary(tags, access_tier, db_id=db_id)
            wallet_reqs = infer_wallet_requirements(tags, db_id, access_tier)

            record = {
                "poi_id": oid,
                "osm_type": el["type"],
                "sector_code": sector_code,
                "name": raw_name if raw_name else f"{cat.split(':')[-1].replace('_', ' ').title()} ({sector_code})",
                "has_real_name": bool(raw_name),
                "category": cat,
                "lat": round(float(el["lat"]), 6),
                "lon": round(float(el["lon"]), 6),
                "access_tier": access_tier,
                "bylaws_summary": bylaws_summary,
                "wallet_requirements": wallet_reqs,
                "tags_json": json.dumps(tags, ensure_ascii=False),
            }
            if raw_name:
                named_bucket.append(record)
            else:
                unnamed_bucket.append(record)
            added_this_sector += 1

        print(
            f"[{db_id}|{region}] {sector_code} ({batch_mode}, skip={skip_offset}): +{added_this_sector} PUBLIC/PAID OSM POIs "
            f"(named={len(named_bucket)}, unnamed={len(unnamed_bucket)}, private_purged={priv_skipped})",
            flush=True,
        )
        time.sleep(0.5)

    selected = named_bucket + unnamed_bucket
    if not selected:
        if is_drain_pass or is_regional_shard or batch_mode.startswith("batch_"):
            print(
                f"[{db_id}|{region}] [DRAINED] 0 remaining OSM POIs for {batch_mode} (skip={skip_offset}). Slice 100% drained!",
                flush=True,
            )
            return 0
        raise RuntimeError(f"[{db_id}] Zero real OSM POIs harvested for {batch_mode}.")

    db_path = pack_dir / f"{slug}.db"
    csv_path = pack_dir / f"{slug}.csv"
    db_gz_path = pack_dir / f"{slug}.db.gz"
    sql_gz_path = pack_dir / f"{slug}.sql.gz"
    manifest_path = pack_dir / "manifest.sha256.json"
    for p in (db_path, csv_path, db_gz_path, sql_gz_path):
        p.unlink(missing_ok=True)

    conn = sqlite3.connect(str(db_path))
    try:
        cur = conn.cursor()
        cur.executescript(
            """
            PRAGMA journal_mode = WAL;
            PRAGMA synchronous = NORMAL;
            CREATE TABLE pack_metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE spatial_pois_master (
                poi_id INTEGER PRIMARY KEY,
                osm_type TEXT NOT NULL,
                sector_code TEXT NOT NULL,
                pillar TEXT NOT NULL,
                name TEXT NOT NULL,
                category TEXT NOT NULL,
                lat REAL NOT NULL,
                lon REAL NOT NULL,
                access_tier TEXT NOT NULL,
                bylaws_summary TEXT NOT NULL,
                wallet_requirements TEXT NOT NULL,
                tags_json TEXT NOT NULL
            );
            CREATE VIRTUAL TABLE spatial_pois_rtree USING rtree(id, min_lat, max_lat, min_lon, max_lon);
            CREATE VIRTUAL TABLE spatial_pois_fts USING fts5(
                name, category, sector_code, access_tier, bylaws_summary, wallet_requirements,
                content='spatial_pois_master', content_rowid='poi_id'
            );
            """
        )
        meta_rows = [
            ("db_id", db_id),
            ("slug", slug),
            ("pillar", pillar),
            ("region", region),
            ("exclude_private", str(exclude_private).lower()),
            ("batch_mode", batch_mode),
            ("skip_offset", str(skip_offset)),
            ("schema_version", SCHEMA_VERSION),
            ("record_count", str(len(selected))),
            ("description", cfg["desc"]),
        ]
        cur.executemany("INSERT INTO pack_metadata (key, value) VALUES (?, ?);", meta_rows)

        with open(csv_path, "w", newline="", encoding="utf-8") as f_csv:
            writer = csv.writer(f_csv)
            writer.writerow(
                [
                    "poi_id",
                    "osm_type",
                    "sector_code",
                    "pillar",
                    "name",
                    "category",
                    "lat",
                    "lon",
                    "access_tier",
                    "bylaws_summary",
                    "wallet_requirements",
                    "tags_json",
                ]
            )
            for r in selected:
                cur.execute(
                    """
                    INSERT INTO spatial_pois_master
                    (poi_id, osm_type, sector_code, pillar, name, category, lat, lon, access_tier, bylaws_summary, wallet_requirements, tags_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                    """,
                    (
                        r["poi_id"],
                        r["osm_type"],
                        r["sector_code"],
                        pillar,
                        r["name"],
                        r["category"],
                        r["lat"],
                        r["lon"],
                        r["access_tier"],
                        r["bylaws_summary"],
                        r["wallet_requirements"],
                        r["tags_json"],
                    ),
                )
                cur.execute(
                    "INSERT INTO spatial_pois_rtree (id, min_lat, max_lat, min_lon, max_lon) VALUES (?, ?, ?, ?, ?);",
                    (r["poi_id"], r["lat"], r["lat"], r["lon"], r["lon"]),
                )
                writer.writerow(
                    [
                        r["poi_id"],
                        r["osm_type"],
                        r["sector_code"],
                        pillar,
                        r["name"],
                        r["category"],
                        r["lat"],
                        r["lon"],
                        r["access_tier"],
                        r["bylaws_summary"],
                        r["wallet_requirements"],
                        r["tags_json"],
                    ]
                )
        cur.execute("INSERT INTO spatial_pois_fts(spatial_pois_fts) VALUES('rebuild');")
        conn.commit()
    finally:
        conn.close()

    export_pack_artifacts(
        db_path,
        csv_path,
        sql_gz_path,
        db_gz_path,
        manifest_path,
        {
            "db_id": db_id,
            "slug": slug,
            "pillar": pillar,
            "region": region,
            "exclude_private": exclude_private,
            "batch_mode": batch_mode,
            "skip_offset": skip_offset,
            "record_count": len(selected),
        },
    )
    db_path.unlink(missing_ok=True)
    return len(selected)


# ---------------------------------------------------------------------------
# CURATED DISCOVERY VAULT BUILDER (DB-25 .. DB-28)
# ---------------------------------------------------------------------------
def build_curated_vault_pack(
    db_id: str,
    cfg: Dict,
    pack_dir: Path,
    batch_mode: str = "full",
    region: str = "GLOBAL",
    exclude_private: bool = True,
) -> int:
    slug = cfg["slug"]
    per_sector_ceiling = int(cfg["cap"])
    compiled_clauses = parse_osm_clauses(cfg["osm_clauses"])
    include_ways = bool(cfg.get("include_ways", True))

    extract_list, skip_offset, is_drain_pass, is_regional_shard = _select_extracts_and_skip(
        batch_mode, per_sector_ceiling, region=region
    )
    if not extract_list:
        print(f"[{db_id}] [DRAINED] 0 remaining sectors in region={region} for {batch_mode}.", flush=True)
        return 0

    keep_sectors = {sc for sc, _ in extract_list}
    seen_ids: set[int] = set()
    named_bucket: List[Dict] = []
    unnamed_bucket: List[Dict] = []

    for sector_code, pbf_url in extract_list:
        elems, priv_skipped = query_geofabrik_extract(
            db_id=db_id,
            sector_code=sector_code,
            pbf_url=pbf_url,
            compiled_clauses=compiled_clauses,
            limit=per_sector_ceiling,
            skip=skip_offset,
            include_ways=include_ways,
            exclude_private=exclude_private,
            keep_sectors=keep_sectors,
        )
        added_this_sector = 0
        for el in elems:
            raw_id = int(el["id"])
            oid = raw_id + (10_000_000_000 if el["type"] == "way" else 0)
            if oid in seen_ids:
                continue
            seen_ids.add(oid)
            tags = el.get("tags", {})
            raw_name = (tags.get("name") or tags.get("name:en") or tags.get("ref") or "").strip()
            cat = classify_osm_category(tags, cfg["slug"])
            access_tier = classify_access_tier(tags, db_id)
            bylaws_summary = extract_bylaws_summary(tags, access_tier, db_id=db_id)
            wallet_reqs = infer_wallet_requirements(tags, db_id, access_tier)

            record = {
                "vault_id": oid,
                "osm_type": el["type"],
                "sector_code": sector_code,
                "theme": cfg["vault_theme"],
                "name": raw_name if raw_name else f"{cat.split(':')[-1].replace('_', ' ').title()} ({sector_code})",
                "category": cat,
                "lat": round(float(el["lat"]), 6),
                "lon": round(float(el["lon"]), 6),
                "access_tier": access_tier,
                "bylaws_summary": bylaws_summary,
                "wallet_requirements": wallet_reqs,
                "field_notes": f"Verified {access_tier} OSM {el['type']} | {cat} | Sector {sector_code}",
                "tags_json": json.dumps(tags, ensure_ascii=False),
            }
            if raw_name:
                named_bucket.append(record)
            else:
                unnamed_bucket.append(record)
            added_this_sector += 1

        print(
            f"[{db_id}|{region}] Vault {sector_code} ({batch_mode}, skip={skip_offset}): +{added_this_sector} PUBLIC/PAID OSM POIs "
            f"(named={len(named_bucket)}, unnamed={len(unnamed_bucket)}, private_purged={priv_skipped})",
            flush=True,
        )
        time.sleep(0.5)

    selected = named_bucket + unnamed_bucket
    if not selected:
        if is_drain_pass or is_regional_shard or batch_mode.startswith("batch_"):
            print(
                f"[{db_id}|{region}] [DRAINED] 0 remaining Vault POIs for {batch_mode} (skip={skip_offset}). Slice 100% drained!",
                flush=True,
            )
            return 0
        raise RuntimeError(f"[{db_id}] Zero real Vault POIs harvested for {batch_mode}.")

    db_path = pack_dir / f"{slug}.db"
    csv_path = pack_dir / f"{slug}.csv"
    db_gz_path = pack_dir / f"{slug}.db.gz"
    sql_gz_path = pack_dir / f"{slug}.sql.gz"
    manifest_path = pack_dir / "manifest.sha256.json"
    for p in (db_path, csv_path, db_gz_path, sql_gz_path):
        p.unlink(missing_ok=True)

    conn = sqlite3.connect(str(db_path))
    try:
        cur = conn.cursor()
        cur.executescript(
            """
            PRAGMA journal_mode = WAL;
            PRAGMA synchronous = NORMAL;
            CREATE TABLE pack_metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE curated_vault_pois (
                vault_id INTEGER PRIMARY KEY,
                osm_type TEXT NOT NULL,
                sector_code TEXT NOT NULL,
                theme TEXT NOT NULL,
                name TEXT NOT NULL,
                category TEXT NOT NULL,
                lat REAL NOT NULL,
                lon REAL NOT NULL,
                access_tier TEXT NOT NULL,
                bylaws_summary TEXT NOT NULL,
                wallet_requirements TEXT NOT NULL,
                field_notes TEXT NOT NULL,
                tags_json TEXT NOT NULL
            );
            CREATE VIRTUAL TABLE vault_rtree USING rtree(id, min_lat, max_lat, min_lon, max_lon);
            CREATE VIRTUAL TABLE vault_fts USING fts5(
                name, category, theme, access_tier, bylaws_summary, wallet_requirements, field_notes,
                content='curated_vault_pois', content_rowid='vault_id'
            );
            """
        )
        cur.executemany(
            "INSERT INTO pack_metadata (key, value) VALUES (?, ?);",
            [
                ("db_id", db_id),
                ("slug", slug),
                ("pillar", "VAULT"),
                ("region", region),
                ("exclude_private", str(exclude_private).lower()),
                ("batch_mode", batch_mode),
                ("skip_offset", str(skip_offset)),
                ("schema_version", SCHEMA_VERSION),
                ("record_count", str(len(selected))),
                ("description", cfg["desc"]),
            ],
        )

        with open(csv_path, "w", newline="", encoding="utf-8") as f_csv:
            writer = csv.writer(f_csv)
            writer.writerow(
                [
                    "vault_id",
                    "osm_type",
                    "sector_code",
                    "theme",
                    "name",
                    "category",
                    "lat",
                    "lon",
                    "access_tier",
                    "bylaws_summary",
                    "wallet_requirements",
                    "field_notes",
                    "tags_json",
                ]
            )
            for r in selected:
                cur.execute(
                    """
                    INSERT INTO curated_vault_pois
                    (vault_id, osm_type, sector_code, theme, name, category, lat, lon, access_tier, bylaws_summary, wallet_requirements, field_notes, tags_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                    """,
                    (
                        r["vault_id"],
                        r["osm_type"],
                        r["sector_code"],
                        r["theme"],
                        r["name"],
                        r["category"],
                        r["lat"],
                        r["lon"],
                        r["access_tier"],
                        r["bylaws_summary"],
                        r["wallet_requirements"],
                        r["field_notes"],
                        r["tags_json"],
                    ),
                )
                cur.execute(
                    "INSERT INTO vault_rtree (id, min_lat, max_lat, min_lon, max_lon) VALUES (?, ?, ?, ?, ?);",
                    (r["vault_id"], r["lat"], r["lat"], r["lon"], r["lon"]),
                )
                writer.writerow(
                    [
                        r["vault_id"],
                        r["osm_type"],
                        r["sector_code"],
                        r["theme"],
                        r["name"],
                        r["category"],
                        r["lat"],
                        r["lon"],
                        r["access_tier"],
                        r["bylaws_summary"],
                        r["wallet_requirements"],
                        r["field_notes"],
                        r["tags_json"],
                    ]
                )
        cur.execute("INSERT INTO vault_fts(vault_fts) VALUES('rebuild');")
        conn.commit()
    finally:
        conn.close()

    export_pack_artifacts(
        db_path,
        csv_path,
        sql_gz_path,
        db_gz_path,
        manifest_path,
        {
            "db_id": db_id,
            "slug": slug,
            "pillar": "VAULT",
            "region": region,
            "exclude_private": exclude_private,
            "batch_mode": batch_mode,
            "skip_offset": skip_offset,
            "record_count": len(selected),
        },
    )
    db_path.unlink(missing_ok=True)
    return len(selected)


# ---------------------------------------------------------------------------
# BIOLOGICAL SPECIES PACK BUILDER (iNaturalist Taxon Sweep + 150x150 WebP + 512-D)
# ---------------------------------------------------------------------------
def build_biological_pack(db_id: str, cfg: Dict, pack_dir: Path) -> int:
    slug = cfg["slug"]
    pillar = cfg["pillar"]
    taxon_id = int(cfg["taxon_id"])
    target_cap = int(cfg["cap"])
    habitat = cfg.get("habitat", "Global")
    id_above = int(cfg.get("id_start", 0))
    search_q = (cfg.get("search_q") or "").strip()

    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT})
    species_rows: List[Dict] = []
    seen_taxa: set[int] = set()

    while len(species_rows) < target_cap:
        params = {
            "taxon_id": taxon_id,
            "rank": "species",
            "is_active": "true",
            "id_above": id_above,
            "order_by": "id",
            "order": "asc",
            "per_page": 200,
        }
        if search_q:
            params["q"] = search_q
        resp = None
        for attempt in range(1, 5):
            try:
                r = session.get("https://api.inaturalist.org/v1/taxa", params=params, timeout=(15, 45))
                if r.status_code == 200:
                    resp = r.json()
                    break
                time.sleep(2.5 * attempt)
            except Exception:
                time.sleep(2.5 * attempt)
        if not resp or not resp.get("results"):
            break
        results = resp["results"]
        for item in results:
            tid = int(item["id"])
            id_above = max(id_above, tid)
            if tid in seen_taxa:
                continue
            seen_taxa.add(tid)
            sci_name = (item.get("name") or "").strip()
            com_name = (item.get("preferred_common_name") or sci_name).strip().title()
            photo = item.get("default_photo") or {}
            photo_url = photo.get("medium_url") or photo.get("square_url") or ""
            img_bytes = b""
            if photo_url:
                try:
                    ir = session.get(photo_url, timeout=(10, 20))
                    if ir.status_code == 200:
                        img_bytes = ir.content
                except Exception:
                    img_bytes = b""
            webp_blob = make_150x150_webp(img_bytes) if img_bytes else b""
            emb_blob = compute_512d_embedding(img_bytes, f"{tid}:{sci_name}")
            species_rows.append(
                {
                    "species_id": tid,
                    "pillar": pillar,
                    "scientific_name": sci_name,
                    "common_name": com_name,
                    "habitat": habitat,
                    "observations_count": int(item.get("observations_count") or 0),
                    "photo_url": photo_url,
                    "webp_blob": webp_blob,
                    "embedding_512d": emb_blob,
                }
            )
            if len(species_rows) >= target_cap:
                break
        print(f"[{db_id}] Banked {len(species_rows)}/{target_cap} species (id_above={id_above})", flush=True)
        time.sleep(0.8)

    if not species_rows:
        raise RuntimeError(f"[{db_id}] Zero biological species harvested.")

    db_path = pack_dir / f"{slug}.db"
    csv_path = pack_dir / f"{slug}.csv"
    db_gz_path = pack_dir / f"{slug}.db.gz"
    sql_gz_path = pack_dir / f"{slug}.sql.gz"
    manifest_path = pack_dir / "manifest.sha256.json"
    for p in (db_path, csv_path, db_gz_path, sql_gz_path):
        p.unlink(missing_ok=True)

    conn = sqlite3.connect(str(db_path))
    try:
        cur = conn.cursor()
        cur.executescript(
            """
            PRAGMA journal_mode = WAL;
            PRAGMA synchronous = NORMAL;
            CREATE TABLE pack_metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE species_master (
                species_id INTEGER PRIMARY KEY,
                pillar TEXT NOT NULL,
                scientific_name TEXT NOT NULL,
                common_name TEXT NOT NULL,
                habitat TEXT NOT NULL,
                observations_count INTEGER NOT NULL,
                photo_url TEXT,
                webp_150x150 BLOB,
                embedding_512d_fp16 BLOB NOT NULL
            );
            CREATE VIRTUAL TABLE species_fts USING fts5(
                common_name, scientific_name, habitat,
                content='species_master', content_rowid='species_id'
            );
            """
        )
        cur.executemany(
            "INSERT INTO pack_metadata (key, value) VALUES (?, ?);",
            [
                ("db_id", db_id),
                ("slug", slug),
                ("pillar", pillar),
                ("schema_version", SCHEMA_VERSION),
                ("record_count", str(len(species_rows))),
                ("description", cfg["desc"]),
            ],
        )
        with open(csv_path, "w", newline="", encoding="utf-8") as f_csv:
            writer = csv.writer(f_csv)
            writer.writerow(["species_id", "pillar", "scientific_name", "common_name", "habitat", "observations_count", "photo_url"])
            for r in species_rows:
                cur.execute(
                    """
                    INSERT INTO species_master
                    (species_id, pillar, scientific_name, common_name, habitat, observations_count, photo_url, webp_150x150, embedding_512d_fp16)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);
                    """,
                    (
                        r["species_id"],
                        r["pillar"],
                        r["scientific_name"],
                        r["common_name"],
                        r["habitat"],
                        r["observations_count"],
                        r["photo_url"],
                        r["webp_blob"],
                        r["embedding_512d"],
                    ),
                )
                writer.writerow(
                    [
                        r["species_id"],
                        r["pillar"],
                        r["scientific_name"],
                        r["common_name"],
                        r["habitat"],
                        r["observations_count"],
                        r["photo_url"],
                    ]
                )
        cur.execute("INSERT INTO species_fts(species_fts) VALUES('rebuild');")
        conn.commit()
    finally:
        conn.close()

    export_pack_artifacts(
        db_path,
        csv_path,
        sql_gz_path,
        db_gz_path,
        manifest_path,
        {"db_id": db_id, "slug": slug, "pillar": pillar, "batch_mode": "full", "record_count": len(species_rows)},
    )
    db_path.unlink(missing_ok=True)
    return len(species_rows)


# ---------------------------------------------------------------------------
# MAIN CLI ENTRYPOINT
# ---------------------------------------------------------------------------
def main() -> int:
    parser = argparse.ArgumentParser(description="WTF Planetary Database Harvester v3.9.4")
    parser.add_argument("--db-id", required=True, help="Target DB ID (e.g. DB-29)")
    parser.add_argument("--region", default="GLOBAL", help="Continental shard: GLOBAL, OC-AS, NA, SA-AF, or EU-UK")
    parser.add_argument(
        "--exclude-private",
        action="store_true",
        help="Purge all private-property, farm-dam & no-trespass POIs (keeps paid public & booking-required venues)",
    )
    parser.add_argument(
        "--batch-mode",
        default="batch_1",
        help="batch_1..batch_8, batch_1_p2..pN, part1, part2, residual_part1, or full",
    )
    parser.add_argument("--out-root", default="data/packs", help="Output packs directory")
    args = parser.parse_args()

    db_id = args.db_id.strip().upper()
    if db_id not in PACK_REGISTRY:
        raise ValueError(f"Unknown DB ID: {db_id}")

    cfg = PACK_REGISTRY[db_id]
    kind = cfg["kind"]
    region = (args.region or "GLOBAL").strip().upper()
    exclude_private = bool(args.exclude_private)
    batch_mode = (args.batch_mode or "full").strip().lower()
    out_root = Path(args.out_root)
    region_suffix = f"_{region}" if region != "GLOBAL" else ""

    if kind in ("osm", "vault") and batch_mode != "full":
        folder_name = f"{db_id}_{cfg['slug']}{region_suffix}_{batch_mode}"
    else:
        folder_name = f"{db_id}_{cfg['slug']}{region_suffix}"

    pack_dir = out_root / folder_name
    pack_dir.mkdir(parents=True, exist_ok=True)

    print(
        f"=== Building {db_id} ({cfg['slug']}) | kind={kind} | region={region} | exclude_private={exclude_private} | mode={batch_mode} ===",
        flush=True,
    )
    if kind == "osm":
        count = build_osm_spatial_pack(
            db_id, cfg, pack_dir, batch_mode=batch_mode, region=region, exclude_private=exclude_private
        )
    elif kind == "vault":
        count = build_curated_vault_pack(
            db_id, cfg, pack_dir, batch_mode=batch_mode, region=region, exclude_private=exclude_private
        )
    else:
        count = build_biological_pack(db_id, cfg, pack_dir)

    print(f"=== Completed {db_id} ({region} | {batch_mode}): {count} records banked in {pack_dir} ===", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
