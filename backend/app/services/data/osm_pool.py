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
from app.services.data import activity_types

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
# A data source hands this many relevance-ranked candidates to the pool filter,
# so places the Google check drops can be replaced before the trim to POOL_CAP.
CANDIDATE_CAP = 80
# Places that fit nothing in the profile (relevance below this) are left out,
# as long as at least MIN_POOL places remain: a thin request gives a smaller
# pool rather than unrelated filler.
MIN_RELEVANCE = 1.0
MIN_POOL = 15
# No single place type (zoo, garden, restaurant, ...) may fill more than this
# share of the pool, unless the pool would otherwise fall below MIN_POOL.
MAX_TYPE_SHARE = 0.4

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
    """Every word of the request, singular, without filler words."""
    terms: list[str] = []
    for raw in activity.lower().replace(",", " ").replace("/", " ").split():
        word = _singular(raw)
        if len(word) >= 3 and word not in _ACTIVITY_STOPWORDS and word not in terms:
            terms.append(word)
    return terms


def _place_type(place: dict) -> str:
    """The OSM type (zoo, garden, ...), or the category for places without one."""
    return place.get("osm_type") or place["category"]


def _fits_types(place: dict, types: list[str] | None) -> bool:
    """Whether the place is one of the activity's place types (see activity_types)."""
    if not types:
        return False
    if place.get("osm_type"):
        return place["osm_type"] in types
    return _matches(place, [_TYPE_LABELS.get(t, t.replace("_", " ")) for t in types])


def _activity_match(place: dict, activity: str, types: list[str] | None) -> float:
    """4 when the whole phrase is in the place's tags, 3 for one of its words or place types, else 0."""
    if _matches(place, _activity_phrase(activity)):
        return 4.0
    if _fits_types(place, types) or _matches(place, _activity_terms(activity)):
        return 3.0
    return 0.0


def _relevance_score(place: dict, profile: "TripProfile", types: list[str] | None = None) -> float:
    """types: the activity's place types from activity_types; None matches on its words only."""
    score = 0.0
    category = place["category"].lower()
    tags = {t.lower() for t in place["tags"]}
    name = place["name"].lower()
    searchable = {category} | tags | set(name.split())

    # Activity type — strongest signal (weight 3; 4 when the whole phrase matches)
    if profile.activity_type:
        score += _activity_match(place, profile.activity_type, types)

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


def _trim_pool(places: list[dict], profile: "TripProfile", cap: int,
               types: list[str] | None = None) -> list[dict]:
    """
    The `cap` places most relevant to the profile, at most MAX_TYPE_SHARE of
    `cap` of any one place type. Places that fit nothing in the profile are left
    out. Both limits give way only to keep MIN_POOL places.
    """
    score = {p["id"]: _relevance_score(p, profile, types) for p in places}
    relevant = [p for p in places if score[p["id"]] >= MIN_RELEVANCE]
    if len(relevant) >= MIN_POOL:
        places = relevant
    scored = sorted(places, key=lambda p: score[p["id"]], reverse=True)  # stable: ties keep their order

    max_per_type = max(1, int(cap * MAX_TYPE_SHARE))
    type_counts: dict[str, int] = {}
    result: list[dict] = []
    over_cap: list[dict] = []
    for place in scored:
        if len(result) == cap:
            break
        ptype = _place_type(place)
        if type_counts.get(ptype, 0) >= max_per_type:
            over_cap.append(place)
            continue
        type_counts[ptype] = type_counts.get(ptype, 0) + 1
        result.append(place)

    # Over the type cap only to reach MIN_POOL.
    for place in over_cap:
        if len(result) >= min(cap, MIN_POOL):
            break
        result.append(place)
    return result


INDOOR_CATEGORIES = {"museum", "cultural", "bar", "food", "market"}
OUTDOOR_CATEGORIES = {"outdoor", "street art", "attraction", "viewpoint"}


def _apply_filters(places: list[dict], profile: TripProfile, types: list[str] | None = None) -> list[dict]:
    """types: the activity's place types from activity_types; None matches on its words only."""
    if profile.activity_type:
        # Literal: the whole phrase first ("street art"); if nothing carries it, any
        # of its words ("museums and food"). Plus every place of a fitting type.
        phrase = _activity_phrase(profile.activity_type)
        literal = [p for p in places if _matches(p, phrase)]
        if not literal:
            words = _activity_terms(profile.activity_type)
            literal = [p for p in places if _matches(p, words)]
        literal_ids = {id(p) for p in literal}
        filtered = [p for p in places if id(p) in literal_ids or _fits_types(p, types)]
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


def get_candidate_pool(profile: TripProfile, cap: int = POOL_CAP) -> list[dict]:
    places = _fetch_places(profile.destination)
    types = activity_types.types_for_activity(profile.activity_type)
    places = _apply_filters(places, profile, types)

    if not places:
        logger.warning("Nominatim returned no places for %r — falling back to mock pool", profile.destination)
        from app.services.data.mock_pool import get_candidate_pool as mock_get
        return mock_get(profile)

    places = _trim_pool(places, profile, cap, types)
    logger.info("Pool trimmed to %d candidates", len(places))
    return places
