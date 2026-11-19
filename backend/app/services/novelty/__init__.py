"""
Novelty strategy router.

Set NOVELTY_STRATEGY in .env to choose the curation algorithm:
  llm    — Groq LLM placeholder (default)

Adding a new strategy:
  1. Create services/novelty/<name>.py with curate(profile, pool, novelty_level, count) -> list[Place]
  2. Register it in the _STRATEGIES dict below
  3. Set NOVELTY_STRATEGY=<name> in .env

Planned strategies (Phase 3):
  verbalised_sampling  — model states typicality probability per pick
  repeated_sampling    — rarest picks across N runs count as novel
  embedding_distance   — vector distance from user preference profile
"""
import os
from app.models.schemas import TripProfile, Place

_STRATEGY = os.environ.get("NOVELTY_STRATEGY", "llm")


def curate(profile: TripProfile, pool: list[dict], novelty_level: str, count: int) -> list[Place]:
    if _STRATEGY == "llm":
        from app.services.novelty.llm_curator import curate as _curate
    else:
        raise ValueError(f"Unknown NOVELTY_STRATEGY: {_STRATEGY!r}. See services/novelty/__init__.py.")
    return _curate(profile, pool, novelty_level, count)
