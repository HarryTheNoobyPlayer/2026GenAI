"""
Shared band selection for score-based novelty strategies.

Each strategy produces a novelty score per candidate (0.0 = very typical,
1.0 = very novel). These helpers turn the scores into the cards for one
novelty level.

NOVELTY_BANDING (env):
  rank   (default) Split the scored pool into thirds by novelty rank; low = the
         least novel third. Always fills every band, even when a small model
         clusters its scores in a narrow range.
  fixed  Absolute cut-offs on the score: low < 0.4 <= medium < 0.7 <= high.
         Bands can come out empty; that shows up as a lower fill rate (A6).

The raw score is always kept as Place.novelty_score, so B2 can use it
whichever banding mode is active.
"""
import os
import random

from app.models.schemas import Place

LEVELS = ("low", "medium", "high")
FIXED_CUTOFFS = (0.4, 0.7)
BANDING_MODE = os.environ.get("NOVELTY_BANDING", "rank").lower()


def assign_bands(
    scores: dict[str, float],
    mode: str | None = None,
    rng: random.Random | None = None,
) -> dict[str, str]:
    """Map every scored place id to "low" | "medium" | "high"."""
    mode = (mode or BANDING_MODE).lower()
    rng = rng or random.Random()

    if mode == "fixed":
        lo, hi = FIXED_CUTOFFS
        return {pid: "low" if s < lo else "medium" if s < hi else "high" for pid, s in scores.items()}
    if mode != "rank":
        raise ValueError(f"Unknown NOVELTY_BANDING {mode!r}; use rank|fixed")

    ids = list(scores)
    rng.shuffle(ids)                     # random tie-break (repeated sampling has many ties)
    ids.sort(key=lambda pid: scores[pid])  # stable: ties keep their shuffled order
    n = len(ids)
    return {pid: LEVELS[min(2, i * 3 // n)] for i, pid in enumerate(ids)}


def select_band(
    scores: dict[str, float],
    novelty_level: str,
    count: int,
    mode: str | None = None,
    rng: random.Random | None = None,
) -> list[str]:
    """
    Return up to `count` place ids from the target band, in random order.
    May return fewer than `count` if the band is small; callers must not pad
    from other bands (fill rate is a KPI).
    """
    if novelty_level not in LEVELS:
        raise ValueError(f"novelty_level must be one of {LEVELS}, got {novelty_level!r}")
    rng = rng or random.Random()
    bands = assign_bands(scores, mode, rng)
    in_band = [pid for pid, band in bands.items() if band == novelty_level]
    rng.shuffle(in_band)
    return in_band[:count]


def split_count(count: int, rng: random.Random | None = None) -> dict[str, int]:
    """
    Split `count` cards evenly over the three levels (the measurement phase's
    33/33/33 mix). A remainder goes to randomly chosen levels, so no level is
    favoured across sessions.
    """
    if count < 0:
        raise ValueError(f"count must be >= 0, got {count}")
    base, extra = divmod(count, len(LEVELS))
    quota = {level: base for level in LEVELS}
    for level in (rng or random.Random()).sample(LEVELS, extra):
        quota[level] += 1
    return quota


def select_mixed(
    scores: dict[str, float],
    count: int,
    mode: str | None = None,
    rng: random.Random | None = None,
) -> dict[str, list[str]]:
    """
    Band the scored pool once and return {level: place ids} for a balanced deck
    of `count` cards. A level can come back short if its band is small; it is
    never padded from another band (fill rate is a KPI).
    """
    rng = rng or random.Random()
    bands = assign_bands(scores, mode, rng)
    quota = split_count(count, rng)
    picked: dict[str, list[str]] = {}
    for level in LEVELS:
        in_band = [pid for pid, band in bands.items() if band == level]
        rng.shuffle(in_band)
        picked[level] = in_band[:quota[level]]
    return picked


def to_places(
    pool_by_id: dict[str, dict],
    ids: list[str],
    scores: dict[str, float],
    novelty_level: str,
) -> list[Place]:
    """Build Place objects for the chosen ids, carrying each one's measured novelty score."""
    places = []
    for pid in ids:
        p = pool_by_id[pid]
        places.append(Place(
            id=p["id"],
            name=p["name"],
            category=p.get("category", ""),
            description=p.get("description", ""),
            address=p.get("address", ""),
            novelty_level=novelty_level,
            novelty_score=round(min(1.0, max(0.0, float(scores[pid]))), 3),
            tags=p.get("tags", []),
            lat=p.get("lat"),
            lon=p.get("lon"),
        ))
    return places
