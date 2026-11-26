"""
Itinerary builder: kept places -> day-by-day timed schedule (LLM step 6).

Output goes through chat_json(); a reply that does not build an
ItineraryResponse, or that schedules a place the user did not keep, is
rejected and retried once.
"""
import json
import logging
from typing import Any, Callable

from app.models.schemas import TripProfile, Place, ItineraryResponse
from app.services.llm_client import chat_json

logger = logging.getLogger(__name__)

ITINERARY_SYSTEM = """\
You are a travel itinerary planner. Given a trip profile and a list of places the traveller
wants to visit, create a practical day-by-day itinerary with realistic timings.

Group places logically by day (by neighbourhood, travel time, or theme).
Assume a typical tourist day starts at 09:00 and ends by 22:00.
Allow realistic visit durations: 1–2 hours for museums, 30–60 min for cafes/bars, 1–3 hours for parks.
Leave 15–30 min travel time between places.

For each day provide:
  day        (integer, starting at 1)
  theme      (short label, e.g. "Culture & History", "Food & Markets")
  places     (list of place objects, in visit order)
  tips       (one practical sentence: transport advice, what to bring, best time to arrive, etc.)

Each place object must have:
  name        (string, copied exactly from kept_places; never add other places)
  start_time  (string, e.g. "09:00")
  end_time    (string, e.g. "11:00")
  notes       (string, one short sentence: what to do or see there)

Also provide a one-sentence summary of the whole trip.

Respond ONLY with valid JSON in this exact shape:
{
  "destination": "<city>",
  "days": [
    {
      "day": 1,
      "theme": "...",
      "places": [
        {"name": "...", "start_time": "09:00", "end_time": "11:00", "notes": "..."},
        ...
      ],
      "tips": "..."
    }
  ],
  "summary": "..."
}
No markdown, no explanation.
"""


def _norm(name: str) -> str:
    return " ".join(name.split()).casefold()


def _make_validator(profile: TripProfile, kept_places: list[Place]) -> Callable[[Any], ItineraryResponse]:
    canonical = {_norm(p.name): p.name for p in kept_places}

    def validate(data: Any) -> ItineraryResponse:
        if not isinstance(data, dict):
            raise ValueError("expected a JSON object with destination, days and summary")
        data = dict(data)
        data.setdefault("destination", profile.destination)
        data.setdefault("summary", "")
        days = data.get("days")
        if not isinstance(days, list) or not days:
            raise ValueError("'days' must be a non-empty list")
        data["days"] = [{"tips": "", **d} if isinstance(d, dict) else d for d in days]
        itinerary = ItineraryResponse.model_validate(data)

        unknown = []
        for day in itinerary.days:
            for slot in day.places:
                match = canonical.get(_norm(slot.name))
                if match is None:
                    unknown.append(slot.name)
                else:
                    slot.name = match  # tolerate case/whitespace drift, return the exact kept name
        if unknown:
            raise ValueError(
                f"these places were not in kept_places: {unknown}. "
                f"Use only these names, exactly as given: {sorted(canonical.values())}"
            )
        return itinerary

    return validate


def build_itinerary(profile: TripProfile, kept_places: list[Place]) -> ItineraryResponse:
    if not kept_places:
        return ItineraryResponse(
            destination=profile.destination,
            days=[],
            summary="No places were kept — try swiping right on a few more next time!",
        )

    prompt = json.dumps({
        "trip_profile": profile.model_dump(),
        "kept_places": [
            {"name": p.name, "category": p.category, "description": p.description, "address": p.address}
            for p in kept_places
        ],
    })

    return chat_json(
        ITINERARY_SYSTEM,
        prompt,
        validate=_make_validator(profile, kept_places),
        tag="itinerary",
        temperature=0.4,
        max_tokens=1500,
        json_mode=True,
    )
