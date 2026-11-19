"""
Curator: picks places from the filtered pool at a target novelty level.
Delegates to the active novelty strategy (see services/novelty/__init__.py).
"""
from app.models.schemas import TripProfile, Place
from app.services.novelty import curate as _curate


def curate(profile: TripProfile, pool: list[dict], novelty_level: str, count: int) -> list[Place]:
    return _curate(profile, pool, novelty_level, count)
