from fastapi import APIRouter, HTTPException
from app.models.schemas import CardsRequest, CardsResponse
from app.services.pool_filter import filter_pool
from app.services.curator import curate
from app.services.places_verifier import verify_shortlist
from app.db.queries import save_session, save_cards

router = APIRouter(prefix="/cards", tags=["cards"])


@router.post("", response_model=CardsResponse)
def get_cards(body: CardsRequest) -> CardsResponse:
    pool = filter_pool(body.profile)
    if not pool:
        raise HTTPException(status_code=404, detail="No places found for these constraints.")

    try:
        cards = curate(body.profile, pool, body.novelty_level, body.count)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Curator error: {exc}")

    cards = verify_shortlist(cards, body.profile)

    session_id = save_session(body.profile)
    save_cards(session_id, cards)

    return CardsResponse(
        session_id=session_id,
        cards=cards,
        pool_size=len(pool),
        constraint_count=body.profile.constraint_count,
    )

