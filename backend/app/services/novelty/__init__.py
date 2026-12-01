"""
Novelty strategy router.

Set NOVELTY_STRATEGY in .env to choose the curation algorithm:
  llm                  plain LLM picker, no measured novelty (control)
  verbalised_sampling  LLM states how typical each place is; novelty = 1 - typicality
  repeated_sampling    plain picker run N times; novelty = 1 - pick frequency
  embedding_distance   cosine distance from user preference vector; no LLM call

Score-based strategies share services/novelty/banding.py (NOVELTY_BANDING=rank|fixed).

Two entry points:
  curate(profile, pool, novelty_level, count)  cards for one novelty level
  curate_mixed(profile, pool, count)           a balanced low/medium/high deck in random
                                               order (the measurement-phase 33/33/33 mix)

Adding a new strategy:
  1. Create services/novelty/<name>.py with curate(profile, pool, novelty_level, count) -> list[Place]
     and, if it measures a per-place score, novelty_scores(profile, pool) -> {place id: 0..1}
  2. Register it in _MODULES below
  3. Set NOVELTY_STRATEGY=<name> in .env
"""
import importlib
import os
import random
from types import ModuleType

from app.models.schemas import TripProfile, Place
from app.services.novelty import banding

_STRATEGY = os.environ.get("NOVELTY_STRATEGY", "llm")


def set_strategy(name: str) -> None:
    global _STRATEGY
    if name not in _MODULES:
        raise ValueError(f"Unknown NOVELTY_STRATEGY: {name!r}. Known: {list(_MODULES)}")
    _STRATEGY = name

_MODULES = {
    "llm": "app.services.novelty.llm_curator",
    "verbalised_sampling": "app.services.novelty.verbalised_sampling",
    "repeated_sampling": "app.services.novelty.repeated_sampling",
    "embedding_distance": "app.services.novelty.embedding_distance",
}


def _strategy() -> ModuleType:
    if _STRATEGY not in _MODULES:
        raise ValueError(f"Unknown NOVELTY_STRATEGY: {_STRATEGY!r}. See services/novelty/__init__.py.")
    return importlib.import_module(_MODULES[_STRATEGY])


def curate(profile: TripProfile, pool: list[dict], novelty_level: str, count: int) -> list[Place]:
    return _strategy().curate(profile, pool, novelty_level, count)


def score_pool(profile: TripProfile, pool: list[dict]) -> dict[str, float] | None:
    """{place id: novelty 0..1} for the whole pool, or None if the strategy measures no score."""
    strategy = _strategy()
    if not hasattr(strategy, "novelty_scores"):
        return None
    return strategy.novelty_scores(profile, pool)


def curate_mixed(
    profile: TripProfile,
    pool: list[dict],
    count: int,
    rng: random.Random | None = None,
) -> list[Place]:
    """
    A deck of up to `count` cards split evenly over low / medium / high, shuffled
    so position does not reveal the level. Every Place keeps its own
    novelty_level and novelty_score.

    Score-based strategies measure the pool once and band it, so this costs the
    same LLM calls as a single-level curate(). The llm baseline is called once
    per level on the places not yet picked.
    """
    strategy = _strategy()
    rng = rng or random.Random()
    places: list[Place] = []

    if hasattr(strategy, "novelty_scores"):
        scores = strategy.novelty_scores(profile, pool)
        pool_by_id = {p["id"]: p for p in pool}
        for level, ids in banding.select_mixed(scores, count, rng=rng).items():
            places += banding.to_places(pool_by_id, ids, scores, level)
    else:
        remaining = list(pool)
        for level, n in banding.split_count(count, rng).items():
            if n == 0 or not remaining:
                continue
            picked = strategy.curate(profile, remaining, level, n)
            places += picked
            taken = {p.id for p in picked}
            remaining = [p for p in remaining if p["id"] not in taken]

    rng.shuffle(places)
    return places
