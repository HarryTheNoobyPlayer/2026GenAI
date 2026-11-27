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
    if not places:
        return  # never cache a failed fetch, or the city stays on the mock pool forever
    _mem_cache[destination] = places
    _cache_path(destination).write_text(json.dumps(places))


class NominatimBlocked(RuntimeError):
    """Nominatim refused us (rate limit / usage policy); stop instead of hammering it."""


_BLOCKED_STATUSES = {403, 429, 629}  # 629 = Nominatim "bandwidth limit exceeded"


def _nominatim(params: dict) -> list[dict]:
    """One Nominatim search, rate-limited, with one retry. Returns [] on failure."""
    for attempt in range(2):
        time.sleep(1)  # Nominatim usage policy: max 1 request/second
        try:
            resp = httpx.get(
                NOMINATIM_URL,
                params={"format": "jsonv2", **params},
                headers={"User-Agent": USER_AGENT},
                timeout=10,
            )
        except Exception as exc:
            logger.warning("Nominatim search %r failed (attempt %d): %s", params.get("q"), attempt + 1, exc)
            continue
        if resp.status_code in _BLOCKED_STATUSES:
            raise NominatimBlocked(f"Nominatim returned {resp.status_code} for {params.get('q')!r}")
        try:
            resp.raise_for_status()
            return resp.json()
        except Exception as exc:
            logger.warning("Nominatim search %r failed (attempt %d): %s", params.get("q"), attempt + 1, exc)
    return []


def _city_viewbox(destination: str) -> str | None:
    """
    The destination's bounding box as a Nominatim viewbox. Searches are bounded
    to it: unbounded, "theatre in Amsterdam" also returns Amsterdam, New York.
    """
    results = _nominatim({"q": destination, "limit": 1})
    if not results or "boundingbox" not in results[0]:
        logger.warning("Could not geocode %r; searching unbounded", destination)
        return None
    south, north, west, east = results[0]["boundingbox"]
    return f"{west},{north},{east},{south}"


# ── Turning OSM fields into card text ────────────────────────────────────────

_TYPE_LABELS = {
    "arts_centre": "arts centre", "food_court": "food court", "marketplace": "market",
    "nature_reserve": "nature reserve", "theme_park": "theme park",
}


def _label(el: dict) -> str:
    """What the place is, e.g. "theatre", "statue", "arts centre"."""
    extra = el.get("extratags") or {}
    ptype = el.get("type") or ""
    if ptype == "artwork" and extra.get("artwork_type"):
        return extra["artwork_type"].replace("_", " ")
    return _TYPE_LABELS.get(ptype, ptype.replace("_", " ") or "place")


def _area(addr: dict) -> str | None:
    for key in ("neighbourhood", "quarter", "suburb", "city_district"):
        if addr.get(key):
            return addr[key]
    return None


def _osm_list(value: str) -> list[str]:
    """OSM multi-values: "italian;pizza" -> ["italian", "pizza"]."""
    return [v.strip().replace("_", " ") for v in value.split(";") if v.strip()]


def _clip(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _describe(el: dict, destination: str) -> str:
    """
    A short factual description built from OSM tags, e.g.
    "Statue by Els Rijerse in Burgwallen-Oude Zijde (2007). Inscription: "…""
    "Italian restaurant in De Pijp. Open Tu-Su 17:00-22:00."
    """
    extra = el.get("extratags") or {}
    if extra.get("description"):
        return _clip(extra["description"], 200)

    label = _label(el)
    if extra.get("cuisine"):
        label = f"{', '.join(_osm_list(extra['cuisine']))} {label}"
    text = label[:1].upper() + label[1:]
    if extra.get("artist_name"):
        text += f" by {extra['artist_name']}"
    addr = el.get("address") or {}
    area = _area(addr)
    if area:
        text += f" in {area}"
    elif addr.get("road"):
        text += f" on {addr['road']}"  # Overpass rarely has a neighbourhood, often a street
    else:
        text += f" in {destination}"
    year = str(extra.get("start_date", ""))[:4]
    if year.isdigit():
        text += f" ({year})"
    text += "."
    if extra.get("inscription"):
        text += f' Inscription: "{_clip(extra["inscription"], 80)}"'
    if extra.get("opening_hours"):
        text += f" Open {_clip(extra['opening_hours'], 60)}."
    return text


def _short_address(el: dict, name: str) -> str:
    """"Sint Jansstraat 5, Centrum, Amsterdam" instead of the full display_name."""
    addr = el.get("address") or {}
    street = " ".join(p for p in (addr.get("road"), addr.get("house_number")) if p)
    city = addr.get("city") or addr.get("town") or addr.get("village")
    parts: list[str] = []
    for part in (street, addr.get("suburb") or _area(addr), city):
        if part and part not in parts:
            parts.append(part)
    return ", ".join(parts) or el.get("display_name", name)


def _tags(el: dict, mapped_category: str) -> list[str]:
    extra = el.get("extratags") or {}
    tags = [mapped_category]
    for tag in [_label(el), *_osm_list(extra.get("cuisine", ""))[:2]]:
        if tag and tag not in tags:
            tags.append(tag)
    if extra.get("wheelchair") == "yes":
        tags.append("wheelchair accessible")
    if extra.get("fee") == "no":
        tags.append("free")
    return tags


def _to_place(el: dict, category: str, destination: str) -> dict | None:
    name = el.get("name") or el.get("display_name", "").split(",")[0]
    if not name:
        return None
    place_type = el.get("type", category)
    mapped_category = CATEGORY_MAP.get(place_type, CATEGORY_MAP.get(category, category))
    extra = el.get("extratags") or {}
    return {
        "id": f"nom_{el['place_id']}",
        "name": name,
        "category": mapped_category,
        "description": _describe(el, destination),
        "address": _short_address(el, name),
        "tags": _tags(el, mapped_category),
        "lat": float(el["lat"]),
        "lon": float(el["lon"]),
        # Kept for later use (card badges, popularity signals); not part of Place.
        "osm_type": place_type,
        "opening_hours": extra.get("opening_hours"),
        "website": extra.get("website"),
        "wikipedia": extra.get("wikipedia"),
        "wikidata": extra.get("wikidata"),
    }


def _fetch_places(destination: str) -> list[dict]:
    cached = _load_cache(destination)
    if cached is not None:
        return cached

    all_places: list[dict] = []
    seen_ids: set[str] = set()
    try:
        viewbox = _city_viewbox(destination)
        for category in (c for batch in SEARCH_CATEGORIES for c in batch):
            params = {"q": f"{category} in {destination}", "limit": 40, "addressdetails": 1, "extratags": 1}
            if viewbox:
                params |= {"viewbox": viewbox, "bounded": 1}
            for el in _nominatim(params):
                place = _to_place(el, category, destination)
                if place and place["id"] not in seen_ids:
                    seen_ids.add(place["id"])
                    all_places.append(place)
    except NominatimBlocked as exc:
        logger.error("%s; using the mock pool until the block lifts (nothing cached)", exc)
        return []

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


# What travellers say -> the category / tag words it should also match.
_ACTIVITY_SYNONYMS: dict[str, list[str]] = {
    "art":        ["museum", "gallery", "street art", "arts centre"],
    "history":    ["museum", "attraction"],
    "culture":    ["cultural", "museum", "theatre"],
    "restaurant": ["food"],
    "eating":     ["food"],
    "dining":     ["food"],
    "cuisine":    ["food"],
    "drink":      ["bar", "pub"],
    "nightlife":  ["bar", "pub", "nightclub"],
    "nature":     ["outdoor", "park", "garden"],
    "hiking":     ["outdoor", "park"],
    "walking":    ["outdoor", "park", "garden"],
    "shopping":   ["market"],
    "sightseeing": ["attraction", "viewpoint"],
    "view":       ["viewpoint"],
}
_ACTIVITY_STOPWORDS = {"and", "or", "the", "a", "an", "of", "in", "with", "to", "for", "some", "local", "good", "best"}


def _singular(word: str) -> str:
    """"museums" -> "museum", "galleries" -> "gallery"; leaves "glass" alone."""
    if word.endswith("ies") and len(word) > 4:
        return word[:-3] + "y"
    if word.endswith("s") and not word.endswith("ss") and len(word) > 3:
        return word[:-1]
    return word


def _matches(place: dict, terms: list[str]) -> bool:
    fields = [place["category"].lower(), *(t.lower() for t in place["tags"])]
    return any(term in field for term in terms for field in fields)


def _activity_phrase(activity: str) -> list[str]:
    """The request as one phrase, singular: "Street art" -> ["street art"]."""
    phrase = " ".join(_singular(w) for w in activity.lower().replace(",", " ").split())
    return [phrase] if phrase else []


def _activity_terms(activity: str) -> list[str]:
    """Every word of the request (singular, no filler words) plus its synonyms."""
    terms: list[str] = []
    for raw in activity.lower().replace(",", " ").replace("/", " ").split():
        word = _singular(raw)
        if len(word) < 3 or word in _ACTIVITY_STOPWORDS:
            continue
        for term in (word, *_ACTIVITY_SYNONYMS.get(word, []), *_ACTIVITY_SYNONYMS.get(raw, [])):
            if term not in terms:
                terms.append(term)
    return terms


def _relevance_score(place: dict, profile: "TripProfile") -> float:
    score = 0.0
    category = place["category"].lower()
    tags = {t.lower() for t in place["tags"]}
    name = place["name"].lower()
    searchable = {category} | tags | set(name.split())

    # Activity type — strongest signal (weight 3; 4 when the whole phrase matches)
    if profile.activity_type:
        if _matches(place, _activity_phrase(profile.activity_type)):
            score += 4.0
        elif _matches(place, _activity_terms(profile.activity_type)):
            score += 3.0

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
        # The whole phrase first ("street art"); if nothing carries it, any of its
        # words or their synonyms ("museums and food", "nightlife").
        filtered = [p for p in places if _matches(p, _activity_phrase(profile.activity_type))]
        if not filtered:
            filtered = [p for p in places if _matches(p, _activity_terms(profile.activity_type))]
        if not filtered:
            logger.warning("activity_type %r matches no place; filter skipped", profile.activity_type)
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
