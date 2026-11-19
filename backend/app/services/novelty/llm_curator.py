"""
LLM-based curator — Groq placeholder for the eventual Qwen/Ollama novelty algorithm.

To replace with a real novelty strategy (verbalised sampling, repeated sampling, etc.):
  1. Create a new file in services/novelty/ (e.g. verbalised_sampling.py)
  2. Implement curate(profile, pool, novelty_level, count) -> list[Place]
  3. Set NOVELTY_STRATEGY=verbalised_sampling in .env
  4. Register it in services/novelty/__init__.py
"""
import json
import logging
from app.models.schemas import TripProfile, Place
from app.services.llm_client import get_client, clean_response, LLM_MODEL, LLM_EXTRA_KWARGS

logger = logging.getLogger(__name__)

# Novelty score ranges per band
NOVELTY_SCORE_RANGE = {"low": 0.2, "medium": 0.5, "high": 0.8}

SYSTEM_PROMPT = """\
You are a travel curator. Pick places from the candidate list for a traveller.

You will receive a JSON object with:
  - trip_profile: destination, dates, activity preferences
  - novelty_level: "low" (popular picks), "medium" (pleasant surprises), or "high" (unusual/niche)
  - count: how many places to pick
  - candidates: list of {id, name, category} to choose from

Respond ONLY with a JSON array of the chosen place IDs, e.g. ["id1", "id2"].
Pick exactly `count` items. No markdown, no explanation.
"""


def curate(profile: TripProfile, pool: list[dict], novelty_level: str, count: int) -> list[Place]:
    # Send only the minimal fields the LLM needs — keeps prompt small
    slim_candidates = [{"id": p["id"], "name": p["name"], "category": p["category"]} for p in pool]
    pool_by_id = {p["id"]: p for p in pool}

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
        "count": count,
        "candidates": slim_candidates,
    })

    response = get_client().chat.completions.create(
        model=LLM_MODEL,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ],
        temperature=0.7,
        max_tokens=200,
        **LLM_EXTRA_KWARGS,
    )

    raw = response.choices[0].message.content.strip()
    logger.info("LLM curator raw response: %s", raw)

    chosen_ids: list[str] = json.loads(clean_response(raw))
    base_score = NOVELTY_SCORE_RANGE[novelty_level]

    places = []
    for i, place_id in enumerate(chosen_ids[:count]):
        p = pool_by_id.get(place_id)
        if p is None:
            logger.warning("Curator returned unknown id %r — skipping", place_id)
            continue
        places.append(Place(
            id=p["id"],
            name=p["name"],
            category=p.get("category", ""),
            description=p.get("description", ""),
            address=p.get("address", ""),
            novelty_level=novelty_level,
            novelty_score=round(base_score + (i * 0.01), 2),
            tags=p.get("tags", []),
            lat=p.get("lat"),
            lon=p.get("lon"),
        ))

    return places
