"""
Overpass data source (DATA_SOURCE=overpass): the source the planning doc specifies.

One Overpass query per city returns every named POI of the types we use, with
full OSM tags: about 4,500 places for central Amsterdam, versus about 260 from
Nominatim search (osm_pool), which also rate-limits bulk searching.

Fetch (once per destination, disk-cached in .osm_cache/overpass_<hash>.json):
  1. Geocode the destination to its centre (Photon, Nominatim as fallback).
  2. One Overpass query for named POIs in a box of OVERPASS_RADIUS_KM around it.
  3. Normalise to the shared place dict; card text is built from the OSM tags
     by osm_pool's helpers.

Per request:
  4. Hard filters: activity type / indoor-outdoor (shared with osm_pool), and
     distance_km from the centre (strict: no silent fallback).
  5. Cap each OSM type at OVERPASS_PER_TYPE_CAP, half "notable" (has a Wikipedia
     or Wikidata link) and half not, so the curator's pool spans famous to
     obscure. Otherwise ~1,900 restaurants crowd everything out and tie on
     relevance.
  6. Relevance-ranked trim to 40 (shared).

Settings (env):
  OVERPASS_URLS          comma-separated endpoints, tried in order
  OVERPASS_RADIUS_KM     fetch radius around the centre (default 6)
  OVERPASS_PER_TYPE_CAP  places kept per OSM type before the trim (default 30)
"""
import hashlib
import json
import logging
import math
import os
import random
from datetime import datetime, timezone
from itertools import zip_longest
from pathlib import Path

import httpx

from app.models.schemas import TripProfile
from app.services.data import osm_pool

logger = logging.getLogger(__name__)

OVERPASS_URLS = [
    u.strip() for u in os.environ.get(
        "OVERPASS_URLS",
        # The mail.ru mirror is usually much faster than the main instance.
        "https://maps.mail.ru/osm/tools/overpass/api/interpreter,https://overpass-api.de/api/interpreter",
    ).split(",") if u.strip()
]
PHOTON_URL = "https://photon.komoot.io/api/"
RADIUS_KM = float(os.environ.get("OVERPASS_RADIUS_KM", "6"))
PER_TYPE_CAP = int(os.environ.get("OVERPASS_PER_TYPE_CAP", "30"))
REQUEST_TIMEOUT = 75  # seconds per Overpass endpoint
HEADERS = {"User-Agent": osm_pool.USER_AGENT}
CACHE_DIR = osm_pool.CACHE_DIR

# OSM key -> values we fetch. Every value is in osm_pool.CATEGORY_MAP.
WANTED: dict[str, tuple[str, ...]] = {
    "tourism": ("museum", "gallery", "attraction", "viewpoint", "artwork", "zoo", "aquarium", "theme_park"),
    "amenity": ("restaurant", "cafe", "bar", "pub", "nightclub", "theatre", "cinema", "arts_centre",
                "marketplace", "food_court"),
    "leisure": ("park", "garden", "nature_reserve"),
}

_mem_cache: dict[str, dict] = {}


# ── Fetching ─────────────────────────────────────────────────────────────────

def _geocode(destination: str) -> tuple[float, float] | None:
    """Centre (lat, lon) of the destination."""
    try:
        resp = httpx.get(PHOTON_URL, params={"q": destination, "limit": 1, "osm_tag": "place"},
                         headers=HEADERS, timeout=15)
        resp.raise_for_status()
        features = resp.json().get("features") or []
        if features:
            lon, lat = features[0]["geometry"]["coordinates"]
            return float(lat), float(lon)
    except Exception as exc:
        logger.warning("Photon geocoding failed for %r: %s", destination, exc)
    try:
        results = osm_pool._nominatim({"q": destination, "limit": 1})
        if results:
            return float(results[0]["lat"]), float(results[0]["lon"])
    except osm_pool.NominatimBlocked as exc:
        logger.warning("Nominatim geocoding blocked: %s", exc)
    return None


def _bbox(lat: float, lon: float, radius_km: float) -> tuple[float, float, float, float]:
    """(south, west, north, east) of a box reaching radius_km from the centre."""
    dlat = radius_km / 111.0
    dlon = radius_km / (111.0 * max(0.1, math.cos(math.radians(lat))))
    return lat - dlat, lon - dlon, lat + dlat, lon + dlon


def _query(bbox: tuple[float, float, float, float]) -> str:
    south, west, north, east = bbox
    statements = "".join(
        f'nwr["{key}"~"^({"|".join(values)})$"]["name"];' for key, values in WANTED.items()
    )
    return f"[out:json][timeout:60][bbox:{south:.5f},{west:.5f},{north:.5f},{east:.5f}];({statements});out center tags qt;"


def _overpass(query: str) -> list[dict]:
    """Run the query on the first endpoint that answers in full."""
    errors = []
    for url in OVERPASS_URLS:
        try:
            resp = httpx.post(url, data={"data": query}, headers=HEADERS, timeout=REQUEST_TIMEOUT)
            resp.raise_for_status()
            data = resp.json()
            remark = data.get("remark", "")
            if "error" in remark.lower():  # e.g. a server-side timeout with partial results
                raise RuntimeError(remark[:200])
            return data.get("elements", [])
        except Exception as exc:
            logger.warning("Overpass endpoint %s failed: %s", url, exc)
            errors.append(f"{url}: {exc}")
    raise RuntimeError("all Overpass endpoints failed: " + "; ".join(errors))


def _osm_type(tags: dict) -> str | None:
    for key, values in WANTED.items():
        if tags.get(key) in values:
            return tags[key]
    return None


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = (math.sin((p2 - p1) / 2) ** 2
         + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2)
    return 2 * 6371.0 * math.asin(math.sqrt(a))


def _element_to_place(el: dict, destination: str, centre: tuple[float, float]) -> dict | None:
    """Overpass element -> shared place dict (via osm_pool's Nominatim-shaped builder)."""
    tags = el.get("tags") or {}
    ptype = _osm_type(tags)
    lat = el.get("lat", (el.get("center") or {}).get("lat"))
    lon = el.get("lon", (el.get("center") or {}).get("lon"))
    if not ptype or not tags.get("name") or lat is None or lon is None:
        return None
    shaped = {
        "place_id": f"{el['type'][0]}{el['id']}",
        "name": tags["name"],
        "type": ptype,
        "lat": lat,
        "lon": lon,
        "address": {
            "road": tags.get("addr:street"),
            "house_number": tags.get("addr:housenumber"),
            "neighbourhood": tags.get("addr:neighbourhood"),
            "suburb": tags.get("addr:suburb"),
            "city": tags.get("addr:city") or destination,
        },
        "extratags": tags,
    }
    place = osm_pool._to_place(shaped, ptype, destination)
    if place is None:
        return None
    place["id"] = f"osm_{shaped['place_id']}"
    place["distance_km"] = round(_haversine_km(centre[0], centre[1], float(lat), float(lon)), 2)
    place["notable"] = bool(tags.get("wikipedia") or tags.get("wikidata"))
    return place


def _cache_path(destination: str) -> Path:
    key = hashlib.md5(destination.lower().strip().encode()).hexdigest()
    CACHE_DIR.mkdir(exist_ok=True)
    return CACHE_DIR / f"overpass_{key}.json"


def _fetch(destination: str) -> dict | None:
    """{"centre", "radius_km", "fetched_at", "places"} for the destination, or None on failure."""
    key = destination.lower().strip()
    if key in _mem_cache:
        return _mem_cache[key]
    path = _cache_path(destination)
    if path.exists():
        _mem_cache[key] = json.loads(path.read_text())
        return _mem_cache[key]

    centre = _geocode(destination)
    if centre is None:
        logger.error("Could not geocode %r", destination)
        return None
    try:
        elements = _overpass(_query(_bbox(*centre, RADIUS_KM)))
    except RuntimeError as exc:
        logger.error("Overpass fetch for %r failed: %s", destination, exc)
        return None

    places, seen = [], set()
    for el in elements:
        place = _element_to_place(el, destination, centre)
        if place and place["id"] not in seen:
            seen.add(place["id"])
            places.append(place)
    if not places:
        logger.error("Overpass returned no usable places for %r", destination)
        return None

    data = {
        "centre": list(centre),
        "radius_km": RADIUS_KM,
        "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "places": places,
    }
    path.write_text(json.dumps(data))
    _mem_cache[key] = data
    logger.info("Overpass: cached %d places for %r", len(places), destination)
    return data


# ── Per-request selection ────────────────────────────────────────────────────

def _cap_per_type(places: list[dict], cap: int, rng: random.Random) -> list[dict]:
    """
    Keep up to `cap` places per OSM type, alternating notable / not notable, and
    interleave the types round-robin. Relevance ties in the trim keep this order,
    so the final pool mixes types and famous vs obscure places.
    """
    groups: dict[str, list[dict]] = {}
    for p in places:
        groups.setdefault(p.get("osm_type", p["category"]), []).append(p)

    capped: list[list[dict]] = []
    for ptype in sorted(groups):
        notable = [p for p in groups[ptype] if p.get("notable")]
        other = [p for p in groups[ptype] if not p.get("notable")]
        rng.shuffle(notable)
        rng.shuffle(other)
        mixed = [p for pair in zip_longest(notable, other) for p in pair if p is not None]
        capped.append(mixed[:cap])
    rng.shuffle(capped)
    return [p for row in zip_longest(*capped) for p in row if p is not None]


def get_candidate_pool(profile: TripProfile) -> list[dict]:
    data = _fetch(profile.destination)
    if data is None:
        logger.warning("No Overpass data for %r; falling back to the mock pool", profile.destination)
        from app.services.data.mock_pool import get_candidate_pool as mock_get
        return mock_get(profile)

    places = osm_pool._apply_filters(data["places"], profile)
    if profile.distance_km:
        places = [p for p in places if p.get("distance_km", 0.0) <= profile.distance_km]
    # Seeded per destination: the same profile gets the same pool (reproducible runs).
    places = _cap_per_type(places, PER_TYPE_CAP, random.Random(profile.destination.lower().strip()))
    pool = osm_pool._trim_pool(places, profile, osm_pool.POOL_CAP)
    logger.info("Overpass pool for %r: %d of %d places", profile.destination, len(pool), len(data["places"]))
    return pool
