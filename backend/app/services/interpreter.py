"""
Interpreter: free-text travel request -> TripProfile (LLM step 1).

The model extracts the fields; constraint_count is computed here in code
(count_constraints) because it is the RQ2 independent variable and must not
depend on the model's arithmetic.
"""
import logging
from typing import Any

from app.models.schemas import TripProfile
from app.services.llm_client import chat_json

logger = logging.getLogger(__name__)

INTERPRET_SYSTEM = """\
You are a travel-request interpreter. The user gives you a natural language travel request.
Extract a structured trip profile as a JSON object with these fields:
  destination      (string, required)
  dates            (string, required, e.g. "3 days in December"; if no dates or duration are given, use "unspecified", never null)
  budget_per_day   (number or null, in euros)
  distance_km      (number or null, max distance from city centre)
  activity_type    (string or null, e.g. "museums", "street art", "food")
  travel_style     (string or null, e.g. "relaxed", "adventurous")
  extra_wishes     (string or null, any hyperspecific wishes)
  companion_type   ("solo", "couple", "family", "group", or null)
  indoor_outdoor   (list of zero or more values from: "indoor", "outdoor")
  time_of_day      (list of zero or more values from: "morning", "afternoon", "evening")

Use null (or [] for lists) for anything the user did not mention.
Respond ONLY with the JSON object, no markdown, no explanation.
"""

# Fields beyond destination + dates that each add one constraint when set.
OPTIONAL_CONSTRAINT_FIELDS = (
    "budget_per_day",
    "distance_km",
    "activity_type",
    "travel_style",
    "extra_wishes",
    "companion_type",
    "indoor_outdoor",
    "time_of_day",
)
_LIST_FIELDS = ("indoor_outdoor", "time_of_day")


def _is_set(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, (list, tuple)):
        return len(value) > 0
    return True


def count_constraints(profile: TripProfile) -> int:
    """2 (destination + dates) plus 1 per other field that is set (non-null, non-blank, non-empty list)."""
    return 2 + sum(_is_set(getattr(profile, f)) for f in OPTIONAL_CONSTRAINT_FIELDS)


def _validate(data: Any) -> TripProfile:
    if not isinstance(data, dict):
        raise ValueError("expected a JSON object with the trip profile fields")
    data = dict(data)
    data.pop("constraint_count", None)  # computed below, never taken from the model
    for f in _LIST_FIELDS:
        if data.get(f) is None:
            data[f] = []
    profile = TripProfile.model_validate(data)
    for f in ("destination", "dates"):
        if not getattr(profile, f).strip():
            raise ValueError(f"{f} is required and must not be empty")
    profile.constraint_count = count_constraints(profile)
    return profile


def interpret(text: str) -> TripProfile:
    return chat_json(
        INTERPRET_SYSTEM,
        text,
        validate=_validate,
        tag="interpreter",
        temperature=0.1,
        max_tokens=400,
        json_mode=True,
    )
