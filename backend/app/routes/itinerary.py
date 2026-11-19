from fastapi import APIRouter, HTTPException
from app.models.schemas import ItineraryRequest, ItineraryResponse
from app.services.itinerary import build_itinerary

router = APIRouter(prefix="/itinerary", tags=["itinerary"])


@router.post("", response_model=ItineraryResponse)
def create_itinerary(body: ItineraryRequest) -> ItineraryResponse:
    try:
        return build_itinerary(body.profile, body.kept_places)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Itinerary error: {exc}")
