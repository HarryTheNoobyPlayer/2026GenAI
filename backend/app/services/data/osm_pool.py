"""
OSM data source — fetches candidate places via Nominatim search.

Activated by setting DATA_SOURCE=osm in .env.

How it works:
  1. Search Nominatim for tourism/amenity/leisure POIs in the destination city
  2. Normalise results to the shared place dict shape
  3. Apply hard constraint filters (activity_type)

Rate limits:
  - Nominatim: max 1 req/s — results are disk-cached per destination so the
    slow fetch (15–20s) only happens once, surviving server restarts.
"""
import json
import logging
import time
import hashlib
from pathlib import Path

import httpx

from app.models.schemas import TripProfile

logger = logging.getLogger(__name__)

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
USER_AGENT = "SwipeToDiscover/0.1 research-project"
CACHE_DIR = Path(__file__).parent.parent.parent.parent / ".osm_cache"

CATEGORY_MAP: dict[str, str] = {
    "museum": "museum", "gallery": "museum", "arts_centre": "cultural",
    "restaurant": "food", "cafe": "food", "food_court": "food", "marketplace": "market",
    "bar": "bar", "pub": "bar", "nightclub": "bar",
    "park": "outdoor", "garden": "outdoor", "nature_reserve": "outdoor",
    "artwork": "street art", "attraction": "attraction", "viewpoint": "outdoor",
    "cinema": "cultural", "theatre": "cultural", "theme_park": "attraction",
    "zoo": "attraction", "aquarium": "attraction",
}

# POI categories to search — split into batches to stay within URL limits
SEARCH_CATEGORIES = [
    ["museum", "gallery", "arts_centre", "theatre", "cinema"],
    ["restaurant", "cafe", "bar", "pub", "marketplace"],
    ["park", "garden", "attraction", "viewpoint", "artwork"],
]

_mem_cache: dict[str, list[dict]] = {}


def _cache_path(destination: str) -> Path:
    key = hashlib.md5(destination.lower().encode()).hexdigest()
    CACHE_DIR.mkdir(exist_ok=True)
    return CACHE_DIR / f"{key}.json"


def _load_cache(destination: str) -> list[dict] | None:
    if destination in _mem_cache:
        return _mem_cache[destination]
    path = _cache_path(destination)
    if path.exists():
        data = json.loads(path.read_text())
        _mem_cache[destination] = data
        logger.info("Loaded %d places for %r from disk cache", len(data), destination)
        return data
    return None


def _save_cache(destination: str, places: list[dict]) -> None:
    _mem_cache[destination] = places
    _cache_path(destination).write_text(json.dumps(places))


def _search_category_batch(destination: str, categories: list[str]) -> list[dict]:
    """Search Nominatim for a batch of amenity/tourism/leisure types in a city."""
    places = []
    for category in categories:
        time.sleep(1)  # Nominatim rate limit: 1 req/s
        for tag_type in ("amenity", "tourism", "leisure"):
            try:
                resp = httpx.get(
                    NOMINATIM_URL,
                    params={
                        "q": f"{category} in {destination}",
                        "format": "jsonv2",
                        "limit": 20,
                        "addressdetails": 1,
                        "extratags": 1,
                    },
                    headers={"User-Agent": USER_AGENT},
                    timeout=10,
                )
                resp.raise_for_status()
                for el in resp.json():
                    place_type = el.get("type", category)
                    mapped_category = CATEGORY_MAP.get(place_type, CATEGORY_MAP.get(category, category))
                    name = el.get("name") or el.get("display_name", "").split(",")[0]
                    if not name:
                        continue

                    address = el.get("display_name", name)

                    places.append({
                        "id": f"nom_{el['place_id']}",
                        "name": name,
                        "category": mapped_category,
                        "description": f"A {mapped_category} in {destination}.",
                        "address": address,
                        "tags": list({mapped_category, tag_type}),
                        "lat": float(el["lat"]),
                        "lon": float(el["lon"]),
                    })
                break  # found results with this tag_type, no need to try others
            except Exception as exc:
                logger.warning("Nominatim search failed for %r in %r: %s", category, destination, exc)

    return places


def _fetch_places(destination: str) -> list[dict]:
    cached = _load_cache(destination)
    if cached is not None:
        return cached

    all_places: list[dict] = []
    seen_ids: set[str] = set()

    for batch in SEARCH_CATEGORIES:
        for place in _search_category_batch(destination, batch):
            if place["id"] not in seen_ids:
                seen_ids.add(place["id"])
                all_places.append(place)

    logger.info("Nominatim returned %d usable places for %r", len(all_places), destination)
    _save_cache(destination, all_places)
    return all_places


POOL_CAP = 40  # max places sent to the LLM curator

# Keywords that hint at which categories fit each profile value
_COMPANION_HINTS: dict[str, list[str]] = {
    "family":    ["zoo", "aquarium", "theme_park", "park", "garden", "outdoor", "attraction"],
    "couple":    ["bar", "restaurant", "garden", "viewpoint", "cultural", "theatre"],
    "solo":      ["museum", "gallery", "cultural", "cafe", "artwork"],
    "group":     ["bar", "nightclub", "food", "market", "outdoor"],
}
_TIME_HINTS: dict[str, list[str]] = {
    "morning":   ["park", "garden", "market", "museum", "cafe"],
    "afternoon": ["museum", "gallery", "attraction", "cultural", "food"],
    "evening":   ["bar", "restaurant", "theatre", "nightclub", "viewpoint"],
}
_STYLE_HINTS: dict[str, list[str]] = {
    "adventurous": ["outdoor", "nature_reserve", "viewpoint", "street art", "alternative"],
    "relaxed":     ["park", "garden", "cafe", "museum"],
    "cultural":    ["museum", "gallery", "theatre", "arts_centre", "cultural"],
    "foodie":      ["restaurant", "food", "market", "cafe", "bar"],
}


def _relevance_score(place: dict, profile: "TripProfile") -> float:
    score = 0.0
    category = place["category"].lower()
    tags = {t.lower() for t in place["tags"]}
    name = place["name"].lower()
    searchable = {category} | tags | set(name.split())

    # Activity type — strongest signal (weight 3)
    if profile.activity_type:
        for keyword in profile.activity_type.lower().replace(",", " ").split():
            if any(keyword in s for s in searchable):
                score += 3.0
                break

    # Companion type hints (weight 1)
    if profile.companion_type:
        hints = _COMPANION_HINTS.get(profile.companion_type, [])
        if any(h in searchable for h in hints):
            score += 1.0

    # Time of day hints (weight 1) — any selected time matching scores
    if profile.time_of_day:
        for tod in profile.time_of_day:
            hints = _TIME_HINTS.get(tod, [])
            if any(h in searchable for h in hints):
                score += 1.0
                break

    # Travel style hints (weight 0.5)
    if profile.travel_style:
        for style_key, hints in _STYLE_HINTS.items():
            if style_key in profile.travel_style.lower():
                if any(h in searchable for h in hints):
                    score += 0.5

    return score


def _trim_pool(places: list[dict], profile: "TripProfile", cap: int) -> list[dict]:
    """
    Score each place for relevance to the profile, then return the top `cap`
    with a diversity check so no single category dominates.
    """
    if len(places) <= cap:
        return places

    scored = sorted(places, key=lambda p: _relevance_score(p, profile), reverse=True)

    # Take top results but cap any single category at 40% of the total
    max_per_category = max(1, cap * 2 // 5)
    category_counts: dict[str, int] = {}
    result: list[dict] = []

    for place in scored:
        cat = place["category"]
        if category_counts.get(cat, 0) >= max_per_category:
            continue
        category_counts[cat] = category_counts.get(cat, 0) + 1
        result.append(place)
        if len(result) == cap:
            break

    # If diversity cap left us short, fill from remainder
    if len(result) < cap:
        used_ids = {p["id"] for p in result}
        for place in scored:
            if place["id"] not in used_ids:
                result.append(place)
                if len(result) == cap:
                    break

    return result


INDOOR_CATEGORIES = {"museum", "cultural", "bar", "food", "market"}
OUTDOOR_CATEGORIES = {"outdoor", "street art", "attraction", "viewpoint"}


def _apply_filters(places: list[dict], profile: TripProfile) -> list[dict]:
    if profile.activity_type:
        keyword = profile.activity_type.lower()
        filtered = [
            p for p in places
            if keyword in p["category"] or any(keyword in t for t in p["tags"])
        ]
        places = filtered if filtered else places

    if profile.indoor_outdoor and len(profile.indoor_outdoor) == 1:
        if profile.indoor_outdoor[0] == "indoor":
            filtered = [p for p in places if p["category"] in INDOOR_CATEGORIES or "indoor" in p["tags"]]
            places = filtered if filtered else places
        elif profile.indoor_outdoor[0] == "outdoor":
            filtered = [p for p in places if p["category"] in OUTDOOR_CATEGORIES or "outdoor" in p["tags"]]
            places = filtered if filtered else places
    # if both selected or neither, no filter applied

    return places


def get_candidate_pool(profile: TripProfile) -> list[dict]:
    places = _fetch_places(profile.destination)
    places = _apply_filters(places, profile)

    if not places:
        logger.warning("Nominatim returned no places for %r — falling back to mock pool", profile.destination)
        from app.services.data.mock_pool import get_candidate_pool as mock_get
        return mock_get(profile)

    places = _trim_pool(places, profile, POOL_CAP)
    logger.info("Pool trimmed to %d places for curator", len(places))
    return places
