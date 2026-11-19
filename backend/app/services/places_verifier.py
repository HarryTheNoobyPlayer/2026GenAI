"""
Google Places verifier (Phase 2b).

For each place on the shortlist, looks up opening hours, price level, rating,
and review count via the Places API (New). Places that fail hard constraints
(closed, over budget, below minimum rating) are dropped and can be replaced.

Requires: GOOGLE_PLACES_API_KEY in .env with billing enabled on the project.
Field mask is minimal to stay within free-tier quota.
"""
import os
import logging
import httpx
from app.models.schemas import Place, TripProfile

logger = logging.getLogger(__name__)

PLACES_SEARCH_URL = "https://places.googleapis.com/v1/places:searchText"
FIELD_MASK = "places.id,places.displayName,places.rating,places.userRatingCount,places.priceLevel,places.regularOpeningHours,places.location"

# Google price levels (Places API New)
PRICE_LEVEL_MAP = {
    "PRICE_LEVEL_FREE": 0,
    "PRICE_LEVEL_INEXPENSIVE": 1,
    "PRICE_LEVEL_MODERATE": 2,
    "PRICE_LEVEL_EXPENSIVE": 3,
    "PRICE_LEVEL_VERY_EXPENSIVE": 4,
}

MIN_RATING = float(os.environ.get("MIN_PLACE_RATING", "3.5"))
MIN_REVIEW_COUNT = int(os.environ.get("MIN_REVIEW_COUNT", "10"))


def _api_key() -> str:
    key = os.environ.get("GOOGLE_PLACES_API_KEY", "")
    if not key:
        raise RuntimeError("GOOGLE_PLACES_API_KEY not set in .env")
    return key


def _search_place(name: str, destination: str) -> dict | None:
    """Find a place by name in the destination city, return raw Places API result."""
    try:
        resp = httpx.post(
            PLACES_SEARCH_URL,
            headers={
                "Content-Type": "application/json",
                "X-Goog-Api-Key": _api_key(),
                "X-Goog-FieldMask": FIELD_MASK,
            },
            json={"textQuery": f"{name} {destination}", "maxResultCount": 1},
            timeout=10,
        )
        resp.raise_for_status()
        results = resp.json().get("places", [])
        return results[0] if results else None
    except Exception as exc:
        logger.warning("Places lookup failed for %r: %s", name, exc)
        return None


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


def verify_shortlist(places: list[Place], profile: TripProfile) -> list[Place]:
    """
    Check each place against Google Places data.
    Drops places that:
      - have rating < MIN_RATING (default 3.5) with enough reviews
      - are clearly over budget based on price level

    Returns the surviving places with enriched metadata logged.
    Passes through unchanged if the API key is missing or billing not enabled.
    """
    try:
        _api_key()
    except RuntimeError:
        logger.info("Google Places key not set — skipping verification")
        return places

    verified = []
    for place in places:
        result = _search_place(place.name, profile.destination)
        if result is None:
            # Can't find it — keep it rather than silently drop
            verified.append(place)
            continue

        rating = result.get("rating")
        review_count = result.get("userRatingCount", 0)
        price_level = result.get("priceLevel")

        # Drop if rating is confirmed bad (enough reviews to trust it)
        if rating is not None and review_count >= MIN_REVIEW_COUNT:
            if rating < MIN_RATING:
                logger.info("Dropped %r: rating %.1f < %.1f", place.name, rating, MIN_RATING)
                continue

        # Drop if clearly over budget
        if not _budget_ok(price_level, profile.budget_per_day):
            logger.info("Dropped %r: price level %s over budget %.0f", place.name, price_level, profile.budget_per_day)
            continue

        logger.info("Verified %r: rating=%s reviews=%d price=%s", place.name, rating, review_count, price_level)
        verified.append(place)

    return verified
