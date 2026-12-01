"""
Repeated sampling: an empirical novelty signal.

A plain picker prompt ("pick the k places you'd most recommend for this
traveller", no novelty instruction) is run N times at temperature 0.9 and we
count how often each candidate is chosen. Places the model picks often are its
habitual, typical recommendations; places it rarely or never picks are novel:

    novelty_score = 1 - pick_frequency

Used two ways:
  * NOVELTY_STRATEGY=repeated_sampling: curate() bands the pool on that score.
  * The eval script calls pick_frequencies() directly to check how well the
    typicality that verbalised sampling *states* matches what the model
    actually *does* (small models may be poorly calibrated).

Cost: this is N x LLM calls per curate() (N = REPEATED_SAMPLING_RUNS, default
20), each carrying the whole candidate list. On Groq's free tier (about 8k
tokens/min) 20 runs of a ~40-candidate prompt exceed the limit, so expect 429
back-off and long waits. It is mainly meant for offline calibration through
the eval script, or a local Ollama model, not live requests on Groq.

Bias controls:
  * The candidate order is shuffled independently for every run, so LLM
    position bias (Hou et al. 2023) averages out instead of masquerading as
    typicality.
  * Candidates are shown under short per-run keys (c1, c2, ...) that are
    mapped back to place ids; this keeps the prompt small and stops the model
    reading anything into OSM ids.

Settings (env):
  REPEATED_SAMPLING_RUNS         runs per call (default 20)
  REPEATED_SAMPLING_K            places picked per run (default 10); the
                                 effective k is min(K, max(1, len(pool) // 3))
                                 so frequencies still spread out on small pools
  REPEATED_SAMPLING_CONCURRENCY  parallel LLM calls (default 4)
"""
import json
import logging
import os
import random
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

from app.models.schemas import Place, TripProfile
from app.services.llm_client import LLMOutputError, chat_json
from app.services.novelty.banding import LEVELS, select_band, to_places

logger = logging.getLogger(__name__)

RUNS = int(os.environ.get("REPEATED_SAMPLING_RUNS", "20"))
K = int(os.environ.get("REPEATED_SAMPLING_K", "10"))
CONCURRENCY = int(os.environ.get("REPEATED_SAMPLING_CONCURRENCY", "4"))

TEMPERATURE = 0.9
DESCRIPTION_CHARS = 100
TAG = "repeated_sampling"
SUMMARY = (
    f"A plain picker runs {RUNS} times; novelty = 1 - pick frequency. "
    f"{RUNS} LLM calls per deck, so slow on a rate-limited provider."
)

SYSTEM_PROMPT = """\
You are a travel advisor. From the candidate places, pick the k places you would
most recommend for this traveller.

You will receive a JSON object with:
  - trip_profile: the traveller's destination, dates and preferences
  - k: how many places to pick
  - candidates: list of {key, name, category, description}

Respond ONLY with a JSON object of the chosen candidate keys:
  {"picks": ["c3", "c7", ...]}
Pick exactly k different keys from the candidate list. No markdown, no explanation.
"""


# ── Prompt building ──────────────────────────────────────────────────────────

def effective_k(pool_size: int, k: int | None = None) -> int:
    """Places picked per run: min(k or K, max(1, pool_size // 3))."""
    k = K if k is None else k
    if k < 1:
        raise ValueError(f"k must be >= 1, got {k}")
    return min(k, max(1, pool_size // 3))


def _truncate(text: str, limit: int = DESCRIPTION_CHARS) -> str:
    text = " ".join((text or "").split())
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0] or text[:limit]
    return cut.rstrip(" ,.;:") + "…"


def _profile_fields(profile: TripProfile) -> dict[str, Any]:
    """The trip-profile fields relevant to picking, minus empty ones."""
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
    return {name: value for name, value in fields.items() if value not in (None, "", [])}


def _build_prompt(profile_fields: dict[str, Any], ordered: list[dict], k: int) -> tuple[str, dict[str, str]]:
    """User message for one run plus its key -> place id map. `ordered` is already shuffled."""
    key_to_id: dict[str, str] = {}
    candidates = []
    for i, p in enumerate(ordered, start=1):
        key = f"c{i}"
        key_to_id[key] = p["id"]
        candidates.append({
            "key": key,
            "name": p["name"],
            "category": p.get("category", ""),
            "description": _truncate(p.get("description", "")),
        })
    user = json.dumps(
        {"trip_profile": profile_fields, "k": k, "candidates": candidates},
        ensure_ascii=False,
    )
    return user, key_to_id


def _make_validator(key_to_id: dict[str, str], k: int):
    def validate(data: Any) -> list[str]:
        if not isinstance(data, dict) or not isinstance(data.get("picks"), list):
            raise ValueError('reply must be a JSON object {"picks": [...]}')
        picks = data["picks"]
        if not all(isinstance(key, str) for key in picks):
            raise ValueError("every pick must be a candidate key string such as \"c3\"")
        keys = [key.strip().lower() for key in picks]
        unknown = [key for key in keys if key not in key_to_id]
        if unknown:
            raise ValueError(f"unknown candidate keys: {unknown}")
        if len(set(keys)) != len(keys):
            raise ValueError("picks must not repeat a key")
        if len(keys) != k:
            raise ValueError(f"pick exactly {k} keys, got {len(keys)}")
        return [key_to_id[key] for key in keys]
    return validate


def _one_run(profile_fields: dict[str, Any], ordered: list[dict], k: int) -> list[str]:
    user, key_to_id = _build_prompt(profile_fields, ordered, k)
    return chat_json(
        SYSTEM_PROMPT,
        user,
        validate=_make_validator(key_to_id, k),
        tag=TAG,
        json_mode=True,
        temperature=TEMPERATURE,
        max_tokens=200,
    )


# ── Public API ───────────────────────────────────────────────────────────────

def pick_frequencies(
    profile: TripProfile,
    pool: list[dict],
    *,
    runs: int | None = None,
    k: int | None = None,
    rng: random.Random | None = None,
) -> dict[str, float]:
    """
    Run the plain picker `runs` times and return, for every pool place id, the
    fraction of successful runs in which it was picked (0.0-1.0).

    This makes `runs` LLM calls (plus up to one retry each). Each run sees the
    candidates in a fresh random order. A run whose reply is still invalid
    after chat_json's retry is skipped and the frequencies are computed over
    the successful runs; if fewer than half succeed, LLMOutputError is raised.
    API/transport errors propagate.

    runs, k: override REPEATED_SAMPLING_RUNS / REPEATED_SAMPLING_K. k is still
    capped at max(1, len(pool) // 3). rng: seed the shuffles (tests, eval).
    """
    runs = RUNS if runs is None else runs
    if runs < 1:
        raise ValueError(f"runs must be >= 1, got {runs}")
    rng = rng or random.Random()

    unique = list({p["id"]: p for p in pool}.values())
    if not unique:
        return {}
    k = effective_k(len(unique), k)
    profile_fields = _profile_fields(profile)

    # Draw every run's order up front so a seeded rng gives reproducible shuffles
    # regardless of thread scheduling.
    orders = []
    for _ in range(runs):
        order = list(unique)
        rng.shuffle(order)
        orders.append(order)

    counts = {p["id"]: 0 for p in unique}
    succeeded = 0
    start = time.perf_counter()
    with ThreadPoolExecutor(max_workers=max(1, min(CONCURRENCY, runs))) as executor:
        futures = [executor.submit(_one_run, profile_fields, order, k) for order in orders]
        try:
            for future in as_completed(futures):
                try:
                    picked = future.result()
                except LLMOutputError as exc:
                    logger.warning("%s: run skipped: %s", TAG, exc)
                    continue
                succeeded += 1
                for pid in picked:
                    counts[pid] += 1
        except BaseException:
            for future in futures:
                future.cancel()  # don't start queued runs after an API error
            raise

    logger.info(
        "%s: %d/%d runs ok, k=%d, %d candidates, %.1fs",
        TAG, succeeded, runs, k, len(unique), time.perf_counter() - start,
    )
    if succeeded * 2 < runs:
        raise LLMOutputError(f"{TAG}: only {succeeded}/{runs} runs produced valid picks")
    return {pid: count / succeeded for pid, count in counts.items()}


def novelty_scores(profile: TripProfile, pool: list[dict]) -> dict[str, float]:
    """{pool place id: novelty in [0, 1]} with novelty = 1 - pick frequency (RUNS LLM calls)."""
    return {pid: 1.0 - freq for pid, freq in pick_frequencies(profile, pool).items()}


def curate(profile: TripProfile, pool: list[dict], novelty_level: str, count: int) -> list[Place]:
    """
    Strategy entry point: novelty = 1 - pick frequency, then select the target
    band (banding.py breaks the many ties among never-picked places randomly).
    May return fewer than `count` places; never pads from other bands.

    Makes REPEATED_SAMPLING_RUNS LLM calls (default 20); see the module
    docstring for the Groq rate-limit caveat.
    """
    if novelty_level not in LEVELS:  # fail before spending N LLM calls
        raise ValueError(f"novelty_level must be one of {LEVELS}, got {novelty_level!r}")
    if not pool:
        return []
    scores = novelty_scores(profile, pool)
    ids = select_band(scores, novelty_level, count)
    return to_places({p["id"]: p for p in pool}, ids, scores, novelty_level)
