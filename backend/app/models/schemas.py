from pydantic import BaseModel, Field
from typing import Literal


class TripProfile(BaseModel):
    destination: str
    dates: str
    budget_per_day: float | None = None
    distance_km: float | None = None
    activity_type: str | None = None
    travel_style: str | None = None
    extra_wishes: str | None = None
    companion_type: Literal["solo", "couple", "family", "group"] | None = None
    indoor_outdoor: list[Literal["indoor", "outdoor"]] = []
    time_of_day: list[Literal["morning", "afternoon", "evening"]] = []
    constraint_count: int = Field(
        default=2,
        description="Number of active constraints (min 2 = destination + dates)",
    )


class InterpretRequest(BaseModel):
    text: str


class InterpretResponse(BaseModel):
    profile: TripProfile
    raw_text: str


class Place(BaseModel):
    id: str
    name: str
    category: str
    description: str
    address: str
    novelty_level: Literal["low", "medium", "high"]
    novelty_score: float = Field(ge=0.0, le=1.0)
    tags: list[str] = []
    lat: float | None = None
    lon: float | None = None


class CardsRequest(BaseModel):
    profile: TripProfile
    # System-assigned, never shown to or chosen by the user. "mixed" (default) is the
    # measurement-phase deck: count split evenly over low / medium / high, shuffled.
    novelty_level: Literal["low", "medium", "high", "mixed"] = "mixed"
    count: int = Field(default=9, ge=1, le=20)


class CardsResponse(BaseModel):
    session_id: str
    cards: list[Place]
    pool_size: int
    constraint_count: int


class SwipeRequest(BaseModel):
    session_id: str
    place_id: str
    direction: Literal["right", "left"]
    novelty_level: Literal["low", "medium", "high"]


class SwipeResponse(BaseModel):
    logged: bool


class ItineraryRequest(BaseModel):
    profile: TripProfile
    kept_places: list[Place]


class PlaceSlot(BaseModel):
    name: str
    start_time: str
    end_time: str
    notes: str = ""


class ItineraryDay(BaseModel):
    day: int
    theme: str
    places: list[PlaceSlot]
    tips: str


class ItineraryResponse(BaseModel):
    destination: str
    days: list[ItineraryDay]
    summary: str


class StrategyChange(BaseModel):
    strategy: str


class AppealRating(BaseModel):
    session_id: str
    place_id: str
    novelty_level: Literal["low", "medium", "high"]
    appeal: int = Field(ge=1, le=5)
    surprise: int = Field(ge=1, le=5)
    already_knew: bool


class SessionSurvey(BaseModel):
    session_id: str
    overall_serendipity: int = Field(ge=1, le=5)
    overall_novelty: int = Field(ge=1, le=5)
