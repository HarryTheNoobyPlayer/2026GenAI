"""
Plain LLM curator: the baseline "llm" novelty strategy.

The model is told the target novelty level in words ("low = popular,
high = unusual") and picks places from the pool. Novelty is NOT measured:
every returned Place gets the nominal score of its band (low 0.2, medium 0.5,
high 0.8), a constant, not a per-place measurement. Do not use these scores
as evidence for B2; use a score-based strategy (verbalised_sampling,
repeated_sampling) for that.

Prompt hygiene:
  - The candidate order is shuffled before prompting. The pool arrives
    relevance-sorted and LLM rankers have position bias (Hou et al. 2023).
  - Pool IDs are replaced by short keys (c1, c2, ...) in the prompt and mapped
    back afterwards. This saves tokens and makes invented IDs easy to catch.
  - The reply must be exactly min(count, len(pool)) unique, known keys;
    anything else is rejected and retried once by chat_json().
"""
import json
import logging
import random
from typing import Any, Callable

from app.models.schemas import TripProfile, Place
from app.services.llm_client import chat_json

logger = logging.getLogger(__name__)

SUMMARY = "Baseline: the LLM picks places for a level described in words. No measured novelty; one LLM call per level."

# Nominal (not measured) novelty score per band.
NOMINAL_NOVELTY_SCORE = {"low": 0.2, "medium": 0.5, "high": 0.8}

# Module-level RNG so tests can swap in a seeded one.
_rng = random.Random()

SYSTEM_PROMPT = """\
You are a travel curator. Pick places from the candidate list for a traveller.

You will receive a JSON object with:
  - trip_profile: destination, dates, activity preferences
  - novelty_level: "low" (popular picks), "medium" (pleasant surprises), or "high" (unusual/niche)
  - count: how many places to pick
  - candidates: list of {id, name, category} to choose from (in random order)

Respond ONLY with a JSON array of the chosen candidate ids, e.g. ["c4", "c1"].
Pick exactly `count` different ids, all from the candidates list. No markdown, no explanation.
"""


def _make_validator(key_to_id: dict[str, str], n: int) -> Callable[[Any], list[str]]:
    def validate(data: Any) -> list[str]:
        if not isinstance(data, list):
            raise ValueError("expected a JSON array of candidate ids")
        keys = [str(k).strip().lower() for k in data]
        unknown = [k for k in keys if k not in key_to_id]
        if unknown:
            raise ValueError(f"unknown candidate ids {unknown}; use only ids from the candidates list")
        dupes = sorted({k for k in keys if keys.count(k) > 1})
        if dupes:
            raise ValueError(f"duplicate ids {dupes}; every id must be different")
        if len(keys) != n:
            raise ValueError(f"expected exactly {n} ids, got {len(keys)}")
        return [key_to_id[k] for k in keys]

    return validate


def curate(profile: TripProfile, pool: list[dict], novelty_level: str, count: int) -> list[Place]:
    if novelty_level not in NOMINAL_NOVELTY_SCORE:
        raise ValueError(f"novelty_level must be one of {tuple(NOMINAL_NOVELTY_SCORE)}, got {novelty_level!r}")
    pool_by_id = {p["id"]: p for p in pool}  # also drops duplicate ids
    n = min(count, len(pool_by_id))
    if n <= 0:
        return []

    shuffled = list(pool_by_id.values())
    _rng.shuffle(shuffled)
    key_to_id = {f"c{i}": p["id"] for i, p in enumerate(shuffled, start=1)}

    prompt = json.dumps({
        "trip_profile": {
            "destination": profile.destination,
            "dates": profile.dates,
            "activity_type": profile.activity_type,
            "travel_style": profile.travel_style,
            "companion_type": profile.companion_type,
            "indoor_outdoor": profile.indoor_outdoor,
            "time_of_day": profile.time_of_day,
            "extra_wishes": profile.extra_wishes,
        },
        "novelty_level": novelty_level,
        "count": n,
        "candidates": [
            {"id": key, "name": p["name"], "category": p.get("category", "")}
            for key, p in zip(key_to_id, shuffled)
        ],
    })

    chosen_ids = chat_json(
        SYSTEM_PROMPT,
        prompt,
        validate=_make_validator(key_to_id, n),
        tag="curator",
        temperature=0.7,
        max_tokens=200,
    )

    score = NOMINAL_NOVELTY_SCORE[novelty_level]
    return [
        Place(
            id=p["id"],
            name=p["name"],
            category=p.get("category", ""),
            description=p.get("description", ""),
            address=p.get("address", ""),
            novelty_level=novelty_level,
            novelty_score=score,
            tags=p.get("tags", []),
            lat=p.get("lat"),
            lon=p.get("lon"),
        )
        for p in (pool_by_id[pid] for pid in chosen_ids)
    ]
