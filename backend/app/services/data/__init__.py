"""
Data source router.

Set DATA_SOURCE in .env to choose the pool backend:
  mock      — hardcoded Amsterdam places (default, no network needed)
  osm       — Nominatim search, ~16 requests per city (rate-limited)
  overpass  — one Overpass query per city, all named POIs (recommended)

Adding a new source:
  1. Create services/data/<name>.py with get_candidate_pool(profile, cap) -> list[dict]
     (up to `cap` places, most relevant first)
  2. Register it below
  3. Set DATA_SOURCE=<name> in .env
"""
import os
from app.models.schemas import TripProfile

_SOURCE = os.environ.get("DATA_SOURCE", "mock")


def get_candidate_pool(profile: TripProfile, cap: int) -> list[dict]:
    if _SOURCE == "overpass":
        from app.services.data.overpass_pool import get_candidate_pool as _get
    elif _SOURCE == "osm":
        from app.services.data.osm_pool import get_candidate_pool as _get
    else:
        from app.services.data.mock_pool import get_candidate_pool as _get
    return _get(profile, cap)
