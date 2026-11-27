"""
Curator: picks places from the filtered pool.
Delegates to the active novelty strategy (see services/novelty/__init__.py).
"""
from app.models.schemas import TripProfile, Place
from app.services.novelty import curate as _curate, curate_mixed as _curate_mixed


def curate(profile: TripProfile, pool: list[dict], novelty_level: str, count: int) -> list[Place]:
    """Cards for one level, or a balanced low/medium/high deck when novelty_level is "mixed"."""
    if novelty_level == "mixed":
        return _curate_mixed(profile, pool, count)
    return _curate(profile, pool, novelty_level, count)
