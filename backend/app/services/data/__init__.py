"""
Data source router.

Set DATA_SOURCE in .env to choose the pool backend:
  mock   — hardcoded places (default, no API keys needed)
  osm    — live Overpass API fetch

Adding a new source:
  1. Create services/data/<name>.py with get_candidate_pool(profile) -> list[dict]
  2. Register it in the _SOURCES dict below
  3. Set DATA_SOURCE=<name> in .env
"""
import os
from app.models.schemas import TripProfile

_SOURCE = os.environ.get("DATA_SOURCE", "mock")


def get_candidate_pool(profile: TripProfile) -> list[dict]:
    if _SOURCE == "osm":
        from app.services.data.osm_pool import get_candidate_pool as _get
    else:
        from app.services.data.mock_pool import get_candidate_pool as _get
    return _get(profile)
