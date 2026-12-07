"""
Google Places verifier.

Checks every place in the candidate pool against Google Places (API New) before
the deck is dealt, so a dropped place is replaced by another from the pool and
the low/medium/high balance holds. A place is dropped when:
  - Google has no listing for it near its OpenStreetMap location (it may not
    exist, or the OSM entry is not a real place, e.g. a street crossing)
  - Google lists it as permanently or temporarily closed
  - its rating is below MIN_RATING with at least MIN_REVIEW_COUNT reviews
  - its price level is clearly over the daily budget

A Google result only counts as the same place when it lies within
MATCH_RADIUS_M of the OSM coordinates, shares a word with its English or local
name, and is a place rather than a city or a street.

Lookups are cached on disk (backend/.places_cache/) for CACHE_TTL_DAYS, so a
repeat request costs no API calls. API errors are not cached, and a place whose
lookup fails is kept: an outage or missing billing must not empty the deck.

Requires GOOGLE_PLACES_API_KEY in .env with billing enabled; without it the
pool passes through unchanged.
"""
import hashlib
import json
import logging
import math
import os
import re
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

from app.models.schemas import TripProfile

logger = logging.getLogger(__name__)

PLACES_SEARCH_URL = "https://places.googleapis.com/v1/places:searchText"
FIELD_MASK = ",".join(f"places.{f}" for f in (
    "id", "displayName", "types", "businessStatus", "location",
    "rating", "userRatingCount", "priceLevel",
))

# Google price levels (Places API New)
PRICE_LEVEL_MAP = {
    "PRICE_LEVEL_FREE": 0,
    "PRICE_LEVEL_INEXPENSIVE": 1,
    "PRICE_LEVEL_MODERATE": 2,
    "PRICE_LEVEL_EXPENSIVE": 3,
    "PRICE_LEVEL_VERY_EXPENSIVE": 4,
}
CLOSED_STATUSES = {"CLOSED_PERMANENTLY", "CLOSED_TEMPORARILY"}
# Results of these types are areas or roads, not a place to visit (unless Google
# also marks them as a point of interest).
NOT_A_PLACE_TYPES = {
    "locality", "sublocality", "neighborhood", "political", "country", "postal_code",
    "administrative_area_level_1", "administrative_area_level_2", "administrative_area_level_3",
    "route", "intersection", "street_address", "premise",
}
_NAME_STOPWORDS = {"the", "and", "van", "het", "der", "den", "des", "les", "del", "della", "von", "und"}

MIN_RATING = float(os.environ.get("MIN_PLACE_RATING", "3.5"))
MIN_REVIEW_COUNT = int(os.environ.get("MIN_REVIEW_COUNT", "10"))
MATCH_RADIUS_M = float(os.environ.get("PLACES_MATCH_RADIUS_M", "250"))
CACHE_TTL_DAYS = 30
CACHE_DIR = Path(__file__).resolve().parents[2] / ".places_cache"
WORKERS = 4
RATE_LIMIT_RETRIES = 3  # on a short-term HTTP 429, wait 1, 2, 4 s and ask again
QUOTA_PAUSE_S = 15 * 60  # after a daily-quota 429, skip lookups for this long

_paused_until = 0.0


class QuotaExceeded(RuntimeError):
    """Google's daily request quota is used up: no point retrying today."""


def _api_key() -> str:
    key = os.environ.get("GOOGLE_PLACES_API_KEY", "")
    if not key:
        raise RuntimeError("GOOGLE_PLACES_API_KEY not set in .env")
    return key


# ── Matching ─────────────────────────────────────────────────────────────────

def _distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6_371_000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _words(text: str) -> set[str]:
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return {w for w in re.findall(r"[a-z0-9]+", plain) if len(w) >= 3 and w not in _NAME_STOPWORDS}


def _is_place(result: dict) -> bool:
    types = set(result.get("types", []))
    return "point_of_interest" in types or not (types & NOT_A_PLACE_TYPES)


def _best_match(place: dict, results: list[dict]) -> dict | None:
    """The Google result that is this place, or None."""
    names = _words(place["name"]) | _words(place.get("local_name") or "")
    lat, lon = place.get("lat"), place.get("lon")
    best, best_dist = None, math.inf
    for result in results:
        if not _is_place(result):
            continue
        shares_word = bool(names & _words((result.get("displayName") or {}).get("text", "")))
        loc = result.get("location") or {}
        if lat is None or lon is None or "latitude" not in loc:
            # No coordinates to compare: the name has to carry the match.
            if shares_word and best is None:
                best, best_dist = result, math.inf
            continue
        dist = _distance_m(float(lat), float(lon), loc["latitude"], loc["longitude"])
        if dist > MATCH_RADIUS_M or not shares_word:
            continue
        if dist < best_dist:
            best, best_dist = result, dist
    return best


# ── Lookup with disk cache ───────────────────────────────────────────────────

def _cache_file(place: dict, destination: str) -> Path:
    key = f"{place['id']}|{place['name']}|{destination.lower().strip()}"
    return CACHE_DIR / f"{hashlib.md5(key.encode()).hexdigest()}.json"


def _cached(place: dict, destination: str) -> dict | None:
    """The cached Google result (None: Google has no listing). Raises LookupError if not cached."""
    try:
        cached = json.loads(_cache_file(place, destination).read_text())
        if time.time() - cached["fetched"] < CACHE_TTL_DAYS * 86400:
            return cached["result"]
    except (OSError, ValueError, KeyError):
        pass
    raise LookupError("not in the Places cache")


def _error_message(resp: httpx.Response) -> str:
    try:
        return resp.json()["error"]["message"]
    except (ValueError, KeyError, TypeError):
        return resp.text[:200]


def _lookup(place: dict, destination: str) -> dict | None:
    """Google's listing for this place, or None if it has none. Raises on API errors."""
    try:
        return _cached(place, destination)
    except LookupError:
        pass
    path = _cache_file(place, destination)

    body: dict = {"textQuery": f"{place['name']} {destination}", "maxResultCount": 5}
    if place.get("lat") is not None and place.get("lon") is not None:
        body["locationBias"] = {"circle": {
            "center": {"latitude": float(place["lat"]), "longitude": float(place["lon"])},
            "radius": 500.0,
        }}
    for attempt in range(RATE_LIMIT_RETRIES + 1):
        resp = httpx.post(
            PLACES_SEARCH_URL,
            headers={
                "Content-Type": "application/json",
                "X-Goog-Api-Key": _api_key(),
                "X-Goog-FieldMask": FIELD_MASK,
            },
            json=body,
            timeout=10,
        )
        if resp.status_code != 429 or attempt == RATE_LIMIT_RETRIES:
            break
        if "per day" in resp.text.lower() or "PerDay" in resp.text:
            raise QuotaExceeded(_error_message(resp))
        time.sleep(2 ** attempt)
    resp.raise_for_status()
    result = _best_match(place, resp.json().get("places", []))

    try:
        CACHE_DIR.mkdir(exist_ok=True)
        path.write_text(json.dumps({"fetched": time.time(), "result": result}))
    except OSError as exc:
        logger.warning("Could not cache Places result for %r: %s", place["name"], exc)
    return result


# ── Rules ────────────────────────────────────────────────────────────────────

def _budget_ok(price_level: str | None, budget_per_day: float | None) -> bool:
    """Return False only if we can confidently say the place is over budget."""
    if budget_per_day is None or price_level is None:
        return True
    level = PRICE_LEVEL_MAP.get(price_level, 0)
    # Rough mapping: €0-30/day → level ≤ 1, €30-80 → ≤ 2, €80+ → any
    if budget_per_day < 30 and level > 1:
        return False
    if budget_per_day < 80 and level > 2:
        return False
    return True


def _drop_reason(result: dict | None, profile: TripProfile) -> str | None:
    """Why the place fails verification, or None if it passes."""
    if result is None:
        return "no matching Google listing"
    status = result.get("businessStatus")
    if status in CLOSED_STATUSES:
        return status.lower()
    rating = result.get("rating")
    if rating is not None and result.get("userRatingCount", 0) >= MIN_REVIEW_COUNT and rating < MIN_RATING:
        return f"rating {rating:.1f} < {MIN_RATING:.1f}"
    if not _budget_ok(result.get("priceLevel"), profile.budget_per_day):
        return f"price level {result.get('priceLevel')} over budget {profile.budget_per_day:.0f}"
    return None


def verify_pool(pool: list[dict], profile: TripProfile) -> list[dict]:
    """
    The pool without the places Google says are missing, closed, poorly rated
    or over budget. Order is kept. Passes through unchanged without an API key.
    """
    try:
        _api_key()
    except RuntimeError:
        logger.info("Google Places key not set — skipping verification")
        return pool

    def check(place: dict) -> tuple[dict, dict | None, Exception | None]:
        global _paused_until
        if time.time() < _paused_until:
            try:  # cached answers still count; only new lookups are skipped
                return place, _cached(place, profile.destination), None
            except LookupError as exc:
                return place, None, exc
        try:
            return place, _lookup(place, profile.destination), None
        except QuotaExceeded as exc:
            _paused_until = time.time() + QUOTA_PAUSE_S
            logger.error("Google Places daily quota used up; places are not verified for the next "
                         "%d min: %s", QUOTA_PAUSE_S // 60, exc)
            return place, None, exc
        except Exception as exc:
            return place, None, exc

    with ThreadPoolExecutor(max_workers=WORKERS) as executor:
        checked = list(executor.map(check, pool))

    kept, errors = [], 0
    for place, result, error in checked:
        if error is not None:
            errors += 1
            if not isinstance(error, (QuotaExceeded, LookupError)):
                logger.warning("Places lookup failed for %r (kept unverified): %s", place["name"], error)
            kept.append(place)
            continue
        reason = _drop_reason(result, profile)
        if reason:
            logger.info("Dropped %r: %s", place["name"], reason)
            continue
        kept.append(place)

    logger.info("Places verifier kept %d of %d places (%d unverified after errors)",
                len(kept), len(pool), errors)
    return kept
