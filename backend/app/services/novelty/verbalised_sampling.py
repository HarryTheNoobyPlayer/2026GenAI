"""
Verbalised sampling: the "verbalised_sampling" novelty strategy (HANDOVER strategy 1).

One LLM call states, for every candidate in the pool, the probability that a
standard travel recommender or guidebook would put it in a top-10 list for this
traveller and destination (verbalised sampling, Zhang et al. 2025: the model
verbalises a probability per option instead of just picking one).

    typicality = that probability       (0.0 = obscure, 1.0 = obvious pick)
    novelty    = 1 - typicality         (logged as Place.novelty_score, used for B2)

The cards for the requested novelty level are then chosen with the shared
banding helpers (NOVELTY_BANDING=rank|fixed, see banding.py).

Prompt hygiene:
  - Candidate order is shuffled (LLM rankers have position bias) and pool IDs
    are replaced by short keys (c1, c2, ...) that are mapped back afterwards.
  - The prompt never mentions the requested novelty level, so the measurement
    does not depend on the experimental condition.
  - The definition of typicality (TYPICALITY_DEFINITION) is the quantity the
    repeated-sampling strategy estimates empirically, so the two can be compared
    for calibration. Keep them in step if you change it.
"""
import json
import logging
import math
import random
import statistics
from typing import Any, Callable

from app.models.schemas import Place, TripProfile
from app.services.llm_client import chat_json
from app.services.novelty.banding import LEVELS, select_band, to_places

logger = logging.getLogger(__name__)

TAG = "verbalised_sampling"
SUMMARY = "The LLM states how typical each place is; novelty = 1 - typicality. One LLM call per deck."
LIST_SIZE = 10           # "top-10 list" in the typicality definition
MIN_COVERAGE = 0.9       # share of candidates the reply must score
DESCRIPTION_CHARS = 100  # descriptions are cut to about this length
MAX_POOL = 40            # the pool filter trims to 40; larger pools still work

TYPICALITY_DEFINITION = (
    f"the probability that a standard travel recommender or guidebook would include "
    f"this place in a top-{LIST_SIZE} list for this traveller and destination"
)

SYSTEM_PROMPT = f"""\
You estimate how typical travel recommendations are.

A standard travel recommender or guidebook is making a top-{LIST_SIZE} list of places
for the traveller described below. For EACH candidate place, state the probability
(0.0 to 1.0) that it would be included in that top-{LIST_SIZE} list.

Anchors:
  1.0 = virtually every guide would list it for this trip (a famous highlight)
  0.5 = a coin flip: some guides list it, others leave it out
  0.0 = virtually no guide would list it (obscure, niche, off the beaten path)

Rules:
  - Judge each candidate on its own. These are inclusion probabilities, not shares
    of one total, so they do not need to sum to 1.
  - Take the traveller's profile into account (companions, style, interests, timing).
  - Be specific: use two decimals and tell candidates apart instead of giving many
    the same value.
  - The candidate order is random and means nothing.

You will receive a JSON object with:
  - trip_profile: the traveller and destination
  - candidates: list of {{key, name, category, description, tags}}

Respond ONLY with a JSON object that maps every candidate key to its probability:
{{"scores": {{"c1": 0.83, "c2": 0.07}}}}
Include every key exactly once. No markdown, no explanation.
"""


# ── Prompt building ──────────────────────────────────────────────────────────

def _truncate(text: Any, limit: int = DESCRIPTION_CHARS) -> str:
    """Collapse whitespace and cut to about `limit` characters at a word boundary."""
    text = " ".join(str(text or "").split())
    if len(text) <= limit:
        return text
    cut = text[: limit - 1]
    space = cut.rfind(" ")
    if space > limit * 0.6:
        cut = cut[:space]
    return cut.rstrip(" ,.;:-") + "…"


def _profile_fields(profile: TripProfile) -> dict[str, Any]:
    """The trip fields that shape what a guidebook would recommend; empty ones are left out."""
    fields = {
        "destination": profile.destination,
        "dates": profile.dates,
        "activity_type": profile.activity_type,
        "travel_style": profile.travel_style,
        "companion_type": profile.companion_type,
        "indoor_outdoor": profile.indoor_outdoor,
        "time_of_day": profile.time_of_day,
        "budget_per_day": profile.budget_per_day,
        "extra_wishes": profile.extra_wishes,
    }
    return {k: v for k, v in fields.items() if v not in (None, "", [])}


def _max_tokens(n: int) -> int:
    # About 10-12 tokens per '"c17": 0.35,' entry when the model adds newlines and
    # indentation, plus the wrapper object. 40 candidates -> 600.
    return max(200, 40 + 14 * n)


# ── Reply validation ─────────────────────────────────────────────────────────

def _make_validator(key_to_id: dict[str, str]) -> Callable[[Any], dict[str, float]]:
    n = len(key_to_id)

    def validate(data: Any) -> dict[str, float]:
        if not isinstance(data, dict) or not isinstance(data.get("scores"), dict):
            raise ValueError('expected a JSON object of the form {"scores": {"c1": 0.83, ...}}')

        result: dict[str, float] = {}
        unknown: list[str] = []
        bad: list[str] = []
        for raw_key, value in data["scores"].items():
            key = str(raw_key).strip().lower()
            if key not in key_to_id:
                unknown.append(str(raw_key))
                continue
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
                or not 0.0 <= value <= 1.0
            ):
                bad.append(f"{raw_key}={value!r}")
                continue
            result[key_to_id[key]] = float(value)

        if bad:
            raise ValueError(
                f"every probability must be a number between 0.0 and 1.0; invalid: {', '.join(bad[:10])}"
            )
        if unknown:
            logger.warning("%s: ignoring unknown candidate keys %s", TAG, unknown[:10])
        if len(result) < MIN_COVERAGE * n:
            missing = [k for k, pid in key_to_id.items() if pid not in result]
            raise ValueError(
                f"only {len(result)} of {n} candidates scored; include every key. "
                f"Missing: {', '.join(missing[:20])}"
            )
        return result

    return validate


# ── Logging ──────────────────────────────────────────────────────────────────

def _log_distribution(scores: dict[str, float], n_candidates: int, destination: str) -> None:
    """Small models are often poorly calibrated, so record what the scores look like."""
    vals = sorted(scores.values())
    if not vals:
        return
    if len(vals) >= 2:
        q1, median, q3 = statistics.quantiles(vals, n=4, method="inclusive")
        sd = statistics.stdev(vals)
    else:
        q1 = median = q3 = vals[0]
        sd = 0.0
    hist = [0] * 5  # bins of width 0.2; 1.0 goes in the top bin
    for v in vals:
        hist[min(4, int(v * 5))] += 1
    logger.info(
        "%s: typicality for %s, %d/%d scored: min=%.2f q1=%.2f median=%.2f q3=%.2f max=%.2f "
        "mean=%.2f sd=%.2f distinct=%d hist[0-.2|.2-.4|.4-.6|.6-.8|.8-1]=%s",
        TAG, destination, len(vals), n_candidates, vals[0], q1, median, q3, vals[-1],
        statistics.fmean(vals), sd, len(set(vals)), "|".join(map(str, hist)),
    )


# ── Public API ───────────────────────────────────────────────────────────────

def score_typicality(
    profile: TripProfile,
    pool: list[dict],
    *,
    rng: random.Random | None = None,
) -> dict[str, float]:
    """
    Return {pool place id: typicality in [0, 1]} from one LLM call over the whole pool.

    Typicality is TYPICALITY_DEFINITION. Candidates the model left out of an
    otherwise valid reply (at most 10%) are missing from the result. Raises
    llm_client.LLMOutputError if no valid reply arrives after the retry.
    """
    rng = rng or random.Random()

    candidates: list[dict] = []
    seen: set[str] = set()
    for p in pool:
        if p["id"] in seen:
            logger.warning("%s: duplicate pool id %r ignored", TAG, p["id"])
            continue
        seen.add(p["id"])
        candidates.append(p)
    if not candidates:
        return {}
    if len(candidates) > MAX_POOL:
        logger.warning("%s: pool has %d candidates (expected <= %d)", TAG, len(candidates), MAX_POOL)

    rng.shuffle(candidates)
    key_to_id = {f"c{i}": p["id"] for i, p in enumerate(candidates, start=1)}

    user = json.dumps({
        "trip_profile": _profile_fields(profile),
        "candidates": [
            {
                "key": key,
                "name": p["name"],
                "category": p.get("category", ""),
                "description": _truncate(p.get("description", "")),
                "tags": list(p.get("tags") or []),
            }
            for key, p in zip(key_to_id, candidates)
        ],
    }, ensure_ascii=False)

    scores = chat_json(
        SYSTEM_PROMPT,
        user,
        validate=_make_validator(key_to_id),
        tag=TAG,
        json_mode=True,
        temperature=0.2,
        max_tokens=_max_tokens(len(candidates)),
    )

    missing = [pid for pid in key_to_id.values() if pid not in scores]
    if missing:
        logger.warning("%s: %d candidate(s) left unscored and dropped: %s", TAG, len(missing), missing)
    _log_distribution(scores, len(candidates), profile.destination)
    return scores


def novelty_scores(profile: TripProfile, pool: list[dict]) -> dict[str, float]:
    """{pool place id: novelty in [0, 1]} with novelty = 1 - typicality (one LLM call)."""
    return {pid: 1.0 - t for pid, t in score_typicality(profile, pool).items()}


def curate(profile: TripProfile, pool: list[dict], novelty_level: str, count: int) -> list[Place]:
    """
    Score the pool, set novelty = 1 - typicality, and return up to `count` places
    from the requested band. May return fewer than `count` (never padded from
    other bands: fill rate is a KPI).
    """
    if novelty_level not in LEVELS:
        raise ValueError(f"novelty_level must be one of {LEVELS}, got {novelty_level!r}")

    novelty = novelty_scores(profile, pool)
    ids = select_band(novelty, novelty_level, count)
    places = to_places({p["id"]: p for p in pool}, ids, novelty, novelty_level)
    logger.info(
        "%s: %s band -> %d/%d places (from %d scored)",
        TAG, novelty_level, len(places), count, len(novelty),
    )
    return places
