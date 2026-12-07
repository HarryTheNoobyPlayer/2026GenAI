from fastapi import APIRouter, HTTPException
from app.models.schemas import CardsRequest, CardsResponse
from app.services.pool_filter import filter_pool
from app.services.curator import curate
from app.db.queries import save_session, save_cards
from app.services import data, llm_client, novelty
from app.services.novelty import banding

router = APIRouter(prefix="/cards", tags=["cards"])


@router.post("", response_model=CardsResponse)
def get_cards(body: CardsRequest) -> CardsResponse:
    # Already checked against Google Places (see pool_filter), so the deck is
    # dealt only from places that exist and are open.
    pool = filter_pool(body.profile)
    if not pool:
        raise HTTPException(status_code=404, detail="No places found for these constraints.")

    # Read once: a switch in the admin panel while this request runs must not
    # make the session log a strategy other than the one that dealt its cards.
    strategy = novelty.active()
    try:
        cards = curate(body.profile, pool, body.novelty_level, body.count, strategy=strategy)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Curator error: {exc}")

    session_id = save_session(body.profile, {
        "pool_size": len(pool),
        "requested_count": body.count,
        "novelty_strategy": strategy,
        "novelty_banding": banding.BANDING_MODE,
        "llm_provider": llm_client.LLM_PROVIDER,
        "llm_model": llm_client.LLM_MODEL,
        "data_source": data._SOURCE,
    })
    save_cards(session_id, cards)

    return CardsResponse(
        session_id=session_id,
        cards=cards,
        pool_size=len(pool),
        constraint_count=body.profile.constraint_count,
    )

