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
     distance_km from the centre (strict: no silent fallback). Cards are in
     English: names use OSM's name:en (or an international / romanised name),
     and places that only have a non-Latin name are left out when at least
     MIN_READABLE readable ones remain.
  5. Cap each OSM type at OVERPASS_PER_TYPE_CAP, in three interleaved tiers so
     the curator's pool spans famous to obscure: the best-known places of the
     type, other places with a Wikipedia / Wikidata link, and places without
     one. Otherwise ~1,900 restaurants crowd everything out and tie on relevance.
     "Best-known" is place["fame"], cached with the places: the number of
     translated names on the OSM object, or (finer) the number of Wikipedia
     pages when WIKIDATA_CONTACT is set. See _add_fame().
  6. Relevance-ranked trim to 40 (shared).

Settings (env):
  OVERPASS_URLS          comma-separated endpoints, tried in order
  OVERPASS_RADIUS_KM     fetch radius around the centre (default 6)
  OVERPASS_PER_TYPE_CAP  places kept per OSM type before the trim (default 30)
  WIKIDATA_CONTACT       email or URL identifying you to Wikimedia; enables the
                         Wikidata fame ranking (unset: OSM name counts)
"""
import hashlib
import json
import logging
import math
import os
import random
import re
from datetime import datetime, timezone
from itertools import zip_longest
from pathlib import Path

import httpx

from app.models.schemas import TripProfile
from app.services.data import activity_types, osm_pool

logger = logging.getLogger(__name__)

OVERPASS_URLS = [
    u.strip() for u in os.environ.get(
        "OVERPASS_URLS",
        # The mail.ru mirror is usually much faster than the main instance.
        "https://maps.mail.ru/osm/tools/overpass/api/interpreter,https://overpass-api.de/api/interpreter",
    ).split(",") if u.strip()
]
PHOTON_URL = "https://photon.komoot.io/api/"
WIKIDATA_URL = "https://www.wikidata.org/w/api.php"
WIKIDATA_BATCH = 50  # ids per wbgetentities request (API limit)
# An email address or URL sent to Wikimedia in the User-Agent, as their robot policy requires.
WIKIDATA_CONTACT = os.environ.get("WIKIDATA_CONTACT", "").strip()
CACHE_VERSION = 3  # 2: name_langs and fame; 3: English names (local_name, latin_name)
# With at least this many places that have a Latin-script name, the others are left out of the pool.
MIN_READABLE = 15
# Latin letters (with accents), digits, punctuation, currency signs: text an English reader can read.
_LATIN = re.compile(r"[\u0000-\u024F\u1E00-\u1EFF\u2000-\u206F\u20A0-\u20CF]+")
_ROMANISED_KEYS = ("name:ja-Latn", "name:ja_rm", "name:zh-Latn-pinyin", "name:zh_pinyin", "name:ko-Latn", "name:ko_rm")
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


def _is_latin(text: str) -> bool:
    return bool(_LATIN.fullmatch(text))


def _english_name(tags: dict) -> str:
    """
    The name to show on a card: English if OSM has one, else an international
    or romanised name, else the local name as it is (e.g. still in kanji).
    """
    if _is_latin(tags["name"]):
        return tags["name"]
    candidates = [tags.get("name:en"), tags.get("int_name"), *(tags.get(k) for k in _ROMANISED_KEYS)]
    candidates += [v for k, v in sorted(tags.items()) if k.startswith("name:") and "-Latn" in k]
    return next((c.strip() for c in candidates if c and c.strip() and _is_latin(c)), tags["name"])


def _english_text(tags: dict, key: str) -> str | None:
    """tags[key] in English ("key:en") if there is one; None if only non-Latin text exists."""
    value = tags.get(f"{key}:en") or tags.get(key)
    return value if value and _is_latin(value) else None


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
    name = _english_name(tags)
    # Card text is built from these; anything only available in a non-Latin script is left out.
    readable_tags = {k: v for k, v in tags.items() if k not in ("description", "inscription", "artist_name")}
    for key in ("description", "inscription", "artist_name"):
        if _english_text(tags, key):
            readable_tags[key] = _english_text(tags, key)
    shaped = {
        "place_id": f"{el['type'][0]}{el['id']}",
        "name": name,
        "type": ptype,
        "lat": lat,
        "lon": lon,
        "address": {
            "road": _english_text(tags, "addr:street"),
            "house_number": tags.get("addr:housenumber") if _english_text(tags, "addr:street") else None,
            "neighbourhood": _english_text(tags, "addr:neighbourhood"),
            "suburb": _english_text(tags, "addr:suburb"),
            "city": _english_text(tags, "addr:city") or destination,
        },
        "extratags": readable_tags,
    }
    place = osm_pool._to_place(shaped, ptype, destination)
    if place is None:
        return None
    place["id"] = f"osm_{shaped['place_id']}"
    place["distance_km"] = round(_haversine_km(centre[0], centre[1], float(lat), float(lon)), 2)
    place["notable"] = bool(tags.get("wikipedia") or tags.get("wikidata"))
    place["name_langs"] = sum(1 for key in tags if key.startswith("name:"))
    place["local_name"] = tags["name"]
    place["latin_name"] = _is_latin(name)
    return place


# ── Fame (how well known a place is) ─────────────────────────────────────────

def _qid(place: dict) -> str | None:
    """The place's Wikidata id, e.g. "Q190804" (OSM sometimes lists several: the first)."""
    value = str(place.get("wikidata") or "").split(";")[0].strip()
    return value if re.fullmatch(r"Q\d+", value) else None


def _sitelink_counts(qids: list[str]) -> dict[str, int]:
    """{Wikidata id: number of wiki pages about it}. Raises on a network / API error."""
    headers = {"User-Agent": f"{osm_pool.USER_AGENT} ({WIKIDATA_CONTACT})"}
    counts: dict[str, int] = {}
    for start in range(0, len(qids), WIKIDATA_BATCH):
        resp = httpx.get(
            WIKIDATA_URL,
            params={"action": "wbgetentities", "ids": "|".join(qids[start:start + WIKIDATA_BATCH]),
                    "props": "sitelinks", "format": "json"},
            headers=headers, timeout=30,
        )
        resp.raise_for_status()
        for qid, entity in (resp.json().get("entities") or {}).items():
            counts[qid] = len(entity.get("sitelinks") or {})
    return counts


def _add_fame(places: list[dict]) -> str:
    """
    Set place["fame"] (higher = better known) on every place and return where it
    came from:
      "osm"       the number of name:<language> tags on the OSM object. Landmarks
                  get translated names (Anne Frank Huis has 24, a local cafe none).
                  Always available, but coarse: many ties.
      "wikidata"  the number of Wikipedia (and sister-wiki) pages about the place.
                  A much finer ranking. Only used when WIKIDATA_CONTACT is set,
                  because Wikimedia refuses clients that do not identify
                  themselves with contact details; falls back to "osm" on error.
    """
    for place in places:
        place["fame"] = place.get("name_langs", 0)
    if not WIKIDATA_CONTACT:
        return "osm"
    qids = sorted({q for q in map(_qid, places) if q})
    try:
        counts = _sitelink_counts(qids) if qids else {}
    except Exception as exc:
        logger.warning("Wikidata fame lookup failed (%d ids), using OSM name counts: %s", len(qids), exc)
        return "osm"
    for place in places:
        place["fame"] = counts.get(_qid(place) or "", 0)
    return "wikidata"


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
    stale = None
    if path.exists():
        data = json.loads(path.read_text())
        if data.get("version") == CACHE_VERSION:
            if WIKIDATA_CONTACT and data.get("fame_source") != "wikidata":
                data["fame_source"] = _add_fame(data["places"])  # contact added since: upgrade
                if data["fame_source"] == "wikidata":
                    path.write_text(json.dumps(data))
            _mem_cache[key] = data
            return data
        stale = data  # an older cache format: fetch again, keep this in case that fails

    def fallback() -> dict | None:
        if stale is not None:
            stale["fame_source"] = _add_fame(stale["places"])
            _mem_cache[key] = stale
        return stale

    centre = _geocode(destination)
    if centre is None:
        logger.error("Could not geocode %r", destination)
        return fallback()
    try:
        elements = _overpass(_query(_bbox(*centre, RADIUS_KM)))
    except RuntimeError as exc:
        logger.error("Overpass fetch for %r failed: %s", destination, exc)
        return fallback()

    places, seen = [], set()
    for el in elements:
        place = _element_to_place(el, destination, centre)
        if place and place["id"] not in seen:
            seen.add(place["id"])
            places.append(place)
    if not places:
        logger.error("Overpass returned no usable places for %r", destination)
        return fallback()

    data = {
        "centre": list(centre),
        "radius_km": RADIUS_KM,
        "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "places": places,
        "version": CACHE_VERSION,
        "fame_source": _add_fame(places),
    }
    path.write_text(json.dumps(data))
    _mem_cache[key] = data
    logger.info("Overpass: cached %d places for %r", len(places), destination)
    return data


# ── Per-request selection ────────────────────────────────────────────────────

def _cap_per_type(places: list[dict], cap: int, rng: random.Random) -> list[dict]:
    """
    Keep up to `cap` places per OSM type and interleave the types round-robin.
    Within a type three tiers alternate: the best-known third of the notable
    places (most famous first), the other notable places, and the rest. Relevance
    ties in the trim keep this order, so the final pool always holds a type's
    landmarks next to lesser-known and obscure places.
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
        notable.sort(key=lambda p: p.get("fame", 0), reverse=True)  # stable: ties stay shuffled
        top = notable[:math.ceil(len(notable) / 3)]
        lesser = notable[len(top):]
        rng.shuffle(lesser)
        mixed = [p for trio in zip_longest(top, lesser, other) for p in trio if p is not None]
        capped.append(mixed[:cap])
    rng.shuffle(capped)
    return [p for row in zip_longest(*capped) for p in row if p is not None]


def get_candidate_pool(profile: TripProfile, cap: int = osm_pool.POOL_CAP) -> list[dict]:
    data = _fetch(profile.destination)
    if data is None:
        logger.warning("No Overpass data for %r; falling back to the mock pool", profile.destination)
        from app.services.data.mock_pool import get_candidate_pool as mock_get
        return mock_get(profile)

    types = activity_types.types_for_activity(profile.activity_type)
    places = osm_pool._apply_filters(data["places"], profile, types)
    if profile.distance_km:
        places = [p for p in places if p.get("distance_km", 0.0) <= profile.distance_km]
    # The cards are in English: leave out places whose name exists only in another script,
    # unless that would leave too few to fill a deck.
    readable = [p for p in places if p.get("latin_name", True)]
    if len(readable) >= MIN_READABLE:
        places = readable
    elif len(readable) < len(places):
        logger.warning("Only %d of %d places for %r have a Latin-script name; keeping all",
                       len(readable), len(places), profile.destination)
    # Seeded per destination: the same profile gets the same pool (reproducible runs).
    places = _cap_per_type(places, PER_TYPE_CAP, random.Random(profile.destination.lower().strip()))
    pool = osm_pool._trim_pool(places, profile, cap, types)
    logger.info("Overpass pool for %r: %d of %d places", profile.destination, len(pool), len(data["places"]))
    return pool
