import json
import logging
from app.models.schemas import TripProfile, Place, PlaceSlot, ItineraryDay, ItineraryResponse
from app.services.llm_client import get_client, clean_response, LLM_MODEL, LLM_EXTRA_KWARGS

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
  name        (string, exactly as given)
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

    response = get_client().chat.completions.create(
        model=LLM_MODEL,
        messages=[
            {"role": "system", "content": ITINERARY_SYSTEM},
            {"role": "user", "content": prompt},
        ],
        temperature=0.4,
        max_tokens=1500,
        **LLM_EXTRA_KWARGS,
    )

    raw = response.choices[0].message.content.strip()
    logger.info("Itinerary raw response: %s", raw[:300])
    data = json.loads(clean_response(raw))

    return ItineraryResponse(
        destination=data.get("destination", profile.destination),
        days=[
            ItineraryDay(
                day=d["day"],
                theme=d["theme"],
                places=[PlaceSlot(**slot) for slot in d.get("places", [])],
                tips=d.get("tips", ""),
            )
            for d in data.get("days", [])
        ],
        summary=data.get("summary", ""),
    )
