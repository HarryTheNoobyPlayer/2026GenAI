import json
import logging
from app.models.schemas import TripProfile
from app.services.llm_client import get_client, clean_response, LLM_MODEL, LLM_EXTRA_KWARGS

logger = logging.getLogger(__name__)

INTERPRET_SYSTEM = """\
You are a travel-request interpreter. The user gives you a natural language travel request.
Extract a structured trip profile as JSON with these fields:
  destination      (string, required)
  dates            (string, required, e.g. "3 days in December")
  budget_per_day   (number or null, in euros)
  distance_km      (number or null, max distance from city centre)
  activity_type    (string or null, e.g. "museums", "street art", "food")
  travel_style     (string or null, e.g. "relaxed", "adventurous")
  extra_wishes     (string or null, any hyperspecific wishes)
  companion_type   ("solo", "couple", "family", "group", or null)
  indoor_outdoor   (list of zero or more values from: "indoor", "outdoor")
  time_of_day      (list of zero or more values from: "morning", "afternoon", "evening")
  constraint_count (integer: count destination and dates as 2, add 1 for each additional non-null field above, excluding constraint_count itself)

Respond ONLY with valid JSON, no markdown, no explanation.
"""


def interpret(text: str) -> TripProfile:
    response = get_client().chat.completions.create(
        model=LLM_MODEL,
        messages=[
            {"role": "system", "content": INTERPRET_SYSTEM},
            {"role": "user", "content": text},
        ],
        temperature=0.1,
        max_tokens=400,
        **LLM_EXTRA_KWARGS,
    )
    raw = response.choices[0].message.content.strip()
    logger.info("Interpreter raw response: %s", raw)
    data = json.loads(clean_response(raw))
    return TripProfile(**data)
