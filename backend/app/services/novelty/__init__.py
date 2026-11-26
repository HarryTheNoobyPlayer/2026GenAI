"""
Novelty strategy router.

Set NOVELTY_STRATEGY in .env to choose the curation algorithm:
  llm                  plain LLM picker, no measured novelty (baseline)
  verbalised_sampling  LLM states how typical each place is; novelty = 1 - typicality
  repeated_sampling    plain picker run N times; novelty = 1 - pick frequency

Score-based strategies share services/novelty/banding.py (NOVELTY_BANDING=rank|fixed).

Adding a new strategy:
  1. Create services/novelty/<name>.py with curate(profile, pool, novelty_level, count) -> list[Place]
  2. Register it below
  3. Set NOVELTY_STRATEGY=<name> in .env
"""
import os
from app.models.schemas import TripProfile, Place

_STRATEGY = os.environ.get("NOVELTY_STRATEGY", "llm")


def curate(profile: TripProfile, pool: list[dict], novelty_level: str, count: int) -> list[Place]:
    if _STRATEGY == "llm":
        from app.services.novelty.llm_curator import curate as _curate
    elif _STRATEGY == "verbalised_sampling":
        from app.services.novelty.verbalised_sampling import curate as _curate
    elif _STRATEGY == "repeated_sampling":
        from app.services.novelty.repeated_sampling import curate as _curate
    else:
        raise ValueError(f"Unknown NOVELTY_STRATEGY: {_STRATEGY!r}. See services/novelty/__init__.py.")
    return _curate(profile, pool, novelty_level, count)
