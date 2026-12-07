"""
Which place types fit a traveller's activity: "hiking, animals" -> park,
nature_reserve, zoo, ...

The app fetches a small, fixed set of OpenStreetMap place types (PLACE_TYPES).
Instead of a hand-kept synonym list, one LLM call picks the types that fit the
free-text activity. The answer is cached on disk per activity phrase
(.osm_cache/activity_types.json), so the same request always gives the same
pool, whatever novelty strategy is active and whichever model runs later.
Delete that file to have every phrase mapped again.

Returns None when the call fails; the pool filter then matches on the
request's own words only.
"""
import json
import logging
import time
from pathlib import Path

from app.services import llm_client

logger = logging.getLogger(__name__)

# OSM type -> what it is, as shown to the LLM. Must cover osm_pool.CATEGORY_MAP.
PLACE_TYPES: dict[str, str] = {
    "museum": "museum",
    "gallery": "art gallery",
    "arts_centre": "arts centre (exhibitions, performances, workshops)",
    "theatre": "theatre or concert venue",
    "cinema": "cinema",
    "attraction": "tourist attraction or landmark",
    "artwork": "public artwork (statue, sculpture, mural, street art)",
    "viewpoint": "scenic viewpoint",
    "zoo": "zoo, wildlife park or petting farm",
    "aquarium": "aquarium",
    "theme_park": "theme or amusement park",
    "park": "park",
    "garden": "garden (botanical, community or historic)",
    "nature_reserve": "nature reserve",
    "restaurant": "restaurant",
    "cafe": "cafe",
    "food_court": "food court or food hall",
    "marketplace": "market",
    "bar": "bar",
    "pub": "pub",
    "nightclub": "nightclub",
}

CACHE_FILE = Path(__file__).resolve().parents[3] / ".osm_cache" / "activity_types.json"
RETRY_AFTER_S = 60  # after a failed call, don't ask again for this long

SYSTEM = (
    "You match a traveller's stated interests to kinds of places. "
    "From the list of place types, pick every type a traveller with these interests "
    "would want to visit because of them. Leave out types that only loosely relate. "
    'Reply with JSON only: {"types": ["<type>", ...]} using the type names exactly as listed. '
    "Reply with an empty list if no type fits."
)

_mem: dict[str, list[str]] = {}
_failed: dict[str, float] = {}


def _key(activity: str) -> str:
    return " ".join(activity.lower().split())


def _validate(reply) -> list[str]:
    if not isinstance(reply, dict) or not isinstance(reply.get("types"), list):
        raise ValueError('expected {"types": [...]}')
    names = [str(t).strip().lower() for t in reply["types"]]
    known = [t for t in dict.fromkeys(names) if t in PLACE_TYPES]
    if names and not known:
        raise ValueError(f"none of {names} is a listed type; use the names exactly as listed")
    return known


def _load_disk() -> dict[str, list[str]]:
    try:
        return json.loads(CACHE_FILE.read_text())
    except (OSError, ValueError):
        return {}


def _save_disk(key: str, types: list[str]) -> None:
    try:
        data = _load_disk()
        data[key] = types
        CACHE_FILE.parent.mkdir(exist_ok=True)
        CACHE_FILE.write_text(json.dumps(data, indent=1, sort_keys=True))
    except OSError as exc:
        logger.warning("Could not cache activity types for %r: %s", key, exc)


def types_for_activity(activity: str | None) -> list[str] | None:
    """The PLACE_TYPES keys that fit the activity; None if there is no activity or the call failed."""
    key = _key(activity or "")
    if not key:
        return None
    if key in _mem:
        return _mem[key]
    cached = _load_disk().get(key)
    if cached is not None:
        _mem[key] = cached
        return cached
    if time.time() - _failed.get(key, 0.0) < RETRY_AFTER_S:
        return None

    listing = "\n".join(f"- {name}: {what}" for name, what in PLACE_TYPES.items())
    try:
        types = llm_client.chat_json(
            SYSTEM,
            f"Interests: {activity}\n\nPlace types:\n{listing}",
            validate=_validate,
            tag="activity_types",
            temperature=0.0,
            max_tokens=200,
            json_mode=True,
        )
    except Exception as exc:
        logger.warning("Activity-type lookup failed for %r; matching on its words only: %s", key, exc)
        _failed[key] = time.time()
        return None

    logger.info("Activity %r -> place types %s", key, types)
    _mem[key] = types
    _save_disk(key, types)
    return types
