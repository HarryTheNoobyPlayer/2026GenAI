"""
Novelty strategy router.

The active strategy is the curation algorithm:
  llm                  plain LLM picker, no measured novelty (control)
  verbalised_sampling  LLM states how typical each place is; novelty = 1 - typicality
  repeated_sampling    plain picker run N times; novelty = 1 - pick frequency
  embedding_distance   cosine distance from user preference vector; no LLM call

NOVELTY_STRATEGY in .env is the strategy the server starts with. set_active()
switches it while the server runs (admin panel, PUT /admin/strategy). The switch
lives in this process only: a restart goes back to .env. Every session logs the
strategy that dealt its cards.

Score-based strategies share services/novelty/banding.py (NOVELTY_BANDING=rank|fixed).

Entry points. Each takes strategy=<name> to run one strategy for that call
whatever the active one is; None (default) means the active strategy:
  curate(profile, pool, novelty_level, count)  cards for one novelty level
  curate_mixed(profile, pool, count)           a balanced low/medium/high deck in random
                                               order (the measurement-phase 33/33/33 mix)
  score_pool(profile, pool)                    the novelty score of every place in the pool

Adding a new strategy:
  1. Create services/novelty/<name>.py with curate(profile, pool, novelty_level, count) -> list[Place]
     and, if it measures a per-place score, novelty_scores(profile, pool) -> {place id: 0..1}.
     An optional SUMMARY string (one line) is shown in the admin panel's strategy picker.
  2. Register it in _MODULES below
  3. Pick it in the admin panel, or set NOVELTY_STRATEGY=<name> in .env
"""
import importlib
import logging
import os
import random
from types import ModuleType

from app.models.schemas import TripProfile, Place
from app.services.novelty import banding

logger = logging.getLogger(__name__)

_DEFAULT = os.environ.get("NOVELTY_STRATEGY", "llm")  # the strategy the server starts with
_STRATEGY = _DEFAULT                                  # the active strategy; set_active() changes it

_MODULES = {
    "llm": "app.services.novelty.llm_curator",
    "verbalised_sampling": "app.services.novelty.verbalised_sampling",
    "repeated_sampling": "app.services.novelty.repeated_sampling",
    "embedding_distance": "app.services.novelty.embedding_distance",
}


def _strategy(name: str | None = None) -> ModuleType:
    """The module of the named strategy, or of the active one when name is None."""
    name = _STRATEGY if name is None else name
    if name not in _MODULES:
        raise ValueError(f"Unknown NOVELTY_STRATEGY: {name!r}. Available: {', '.join(_MODULES)}.")
    return importlib.import_module(_MODULES[name])


# ── Which strategy is running ────────────────────────────────────────────────

def active() -> str:
    """Name of the strategy that deals new decks."""
    return _STRATEGY


def default() -> str:
    """Name of the strategy from .env, which a restart goes back to."""
    return _DEFAULT


def set_active(name: str) -> str:
    """
    Switch the strategy for every later call, until the process restarts.
    Raises ValueError for a name that is not registered; the active strategy
    is then left as it was.
    """
    global _STRATEGY
    _strategy(name)
    if name != _STRATEGY:
        logger.info("novelty strategy switched: %s -> %s", _STRATEGY, name)
    _STRATEGY = name
    return name


def available() -> list[dict]:
    """Every registered strategy: its name, one-line summary, and whether it measures a per-place score."""
    strategies = []
    for name in _MODULES:
        module = _strategy(name)
        strategies.append({
            "name": name,
            "summary": getattr(module, "SUMMARY", ""),
            "measures_score": hasattr(module, "novelty_scores"),
        })
    return strategies


# ── Curation ─────────────────────────────────────────────────────────────────

def curate(
    profile: TripProfile,
    pool: list[dict],
    novelty_level: str,
    count: int,
    strategy: str | None = None,
) -> list[Place]:
    return _strategy(strategy).curate(profile, pool, novelty_level, count)


def score_pool(profile: TripProfile, pool: list[dict], strategy: str | None = None) -> dict[str, float] | None:
    """{place id: novelty 0..1} for the whole pool, or None if the strategy measures no score."""
    module = _strategy(strategy)
    if not hasattr(module, "novelty_scores"):
        return None
    return module.novelty_scores(profile, pool)


def curate_mixed(
    profile: TripProfile,
    pool: list[dict],
    count: int,
    rng: random.Random | None = None,
    strategy: str | None = None,
) -> list[Place]:
    """
    A deck of up to `count` cards split evenly over low / medium / high, shuffled
    so position does not reveal the level. Every Place keeps its own
    novelty_level and novelty_score.

    Score-based strategies measure the pool once and band it, so this costs the
    same LLM calls as a single-level curate(). The llm baseline is called once
    per level on the places not yet picked.
    """
    module = _strategy(strategy)
    rng = rng or random.Random()
    places: list[Place] = []

    if hasattr(module, "novelty_scores"):
        scores = module.novelty_scores(profile, pool)
        pool_by_id = {p["id"]: p for p in pool}
        for level, ids in banding.select_mixed(scores, count, rng=rng).items():
            places += banding.to_places(pool_by_id, ids, scores, level)
    else:
        remaining = list(pool)
        for level, n in banding.split_count(count, rng).items():
            if n == 0 or not remaining:
                continue
            picked = module.curate(profile, remaining, level, n)
            places += picked
            taken = {p.id for p in picked}
            remaining = [p for p in remaining if p["id"] not in taken]

    rng.shuffle(places)
    return places
