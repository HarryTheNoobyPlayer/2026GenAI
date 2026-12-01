from fastapi import APIRouter
from app.models.schemas import SwipeRequest, SwipeResponse, AppealRating, SessionSurvey
from app.db.queries import save_swipe, save_rating, save_session_survey

router = APIRouter(prefix="/swipe", tags=["swipe"])


@router.post("", response_model=SwipeResponse)
def record_swipe(body: SwipeRequest) -> SwipeResponse:
    save_swipe(body.session_id, body.place_id, body.direction, body.novelty_level)
    return SwipeResponse(logged=True)


@router.post("/rate", response_model=SwipeResponse)
def record_rating(body: AppealRating) -> SwipeResponse:
    save_rating(
        body.session_id,
        body.place_id,
        body.novelty_level,
        body.appeal,
        body.surprise,
        body.already_knew,
    )
    return SwipeResponse(logged=True)


@router.post("/survey", response_model=SwipeResponse)
def record_survey(body: SessionSurvey) -> SwipeResponse:
    save_session_survey(body.session_id, body.overall_serendipity, body.overall_novelty)
    return SwipeResponse(logged=True)
