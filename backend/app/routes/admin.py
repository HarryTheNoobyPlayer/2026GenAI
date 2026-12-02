"""
Admin panel API: research data (sessions, KPIs, CSV export) and testing tools
(active configuration, switching the novelty strategy, a novelty preview of the
whole candidate pool).

Access: set ADMIN_TOKEN in .env and send it as the X-Admin-Token header. With
no ADMIN_TOKEN the panel is open, which is only acceptable on a local machine.
"""
import csv
import io
import os
import secrets

from fastapi import APIRouter, Depends, Header, HTTPException, Response

from app.db import queries
from app.models.schemas import StrategyChange, TripProfile
from app.services import admin_stats, data, llm_client, novelty
from app.services.novelty import banding
from app.services.pool_filter import filter_pool


def require_admin(x_admin_token: str | None = Header(default=None)) -> None:
    expected = os.environ.get("ADMIN_TOKEN")
    if expected and not secrets.compare_digest((x_admin_token or "").encode(), expected.encode()):
        raise HTTPException(status_code=401, detail="Invalid or missing admin token.")


router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(require_admin)])


def current_config() -> dict:
    return {
        "llm_provider": llm_client.LLM_PROVIDER,
        "llm_model": llm_client.LLM_MODEL,
        "novelty_strategy": novelty.active(),
        "novelty_banding": banding.BANDING_MODE,
        "data_source": data._SOURCE,
    }


@router.get("/overview")
def overview() -> dict:
    return {
        "config": {
            **current_config(),
            "novelty_strategy_default": novelty.default(),
            "novelty_strategies": novelty.available(),
            "token_required": bool(os.environ.get("ADMIN_TOKEN")),
        },
        **admin_stats.overview(queries.list_sessions(), queries.card_rows()),
    }


@router.put("/strategy")
def set_strategy(body: StrategyChange) -> dict:
    """
    Switch the novelty strategy for every deck dealt from now on. Sessions
    already dealt keep the strategy they were logged with. The switch lasts
    until the server restarts, which goes back to NOVELTY_STRATEGY in .env.
    """
    try:
        novelty.set_active(body.strategy)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return current_config()


@router.get("/sessions")
def sessions() -> list[dict]:
    by_session: dict[str, list[dict]] = {}
    for row in queries.card_rows():
        by_session.setdefault(row["session_id"], []).append(row)
    return [admin_stats.session_summary(s, by_session.get(s["session_id"], [])) for s in queries.list_sessions()]


@router.get("/sessions/{session_id}")
def session_detail(session_id: str) -> dict:
    session = next((s for s in queries.list_sessions() if s["session_id"] == session_id), None)
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found.")
    rows = queries.card_rows(session_id)
    survey = queries.get_session_survey(session_id)
    return {"session": session, "summary": admin_stats.card_stats(rows), "cards": rows, "survey": survey}


@router.delete("/sessions/{session_id}")
def delete_session(session_id: str) -> dict:
    if not queries.delete_session(session_id):
        raise HTTPException(status_code=404, detail="Session not found.")
    return {"deleted": session_id}


EXPORT_COLUMNS = [
    "session_id", "created_at", "destination", "constraint_count", "pool_size", "requested_count",
    "novelty_strategy", "novelty_banding", "llm_provider", "llm_model", "data_source",
    "overall_serendipity", "overall_novelty",
    "position", "place_id", "name", "novelty_level", "novelty_score", "shown_at",
    "direction", "appeal", "surprise", "already_knew",
]


@router.get("/export.csv")
def export_csv() -> Response:
    """One row per card shown, with its session's settings, swipe, rating and session survey."""
    sessions = {s["session_id"]: s for s in queries.list_sessions()}
    surveys = {s["session_id"]: queries.get_session_survey(s["session_id"]) or {} for s in sessions.values()}
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=EXPORT_COLUMNS, extrasaction="ignore")
    writer.writeheader()
    position: dict[str, int] = {}
    for row in queries.card_rows():
        session = sessions.get(row["session_id"], {})
        survey = surveys.get(row["session_id"], {})
        position[row["session_id"]] = position.get(row["session_id"], 0) + 1
        writer.writerow({
            **session,
            "destination": session.get("profile", {}).get("destination"),
            "constraint_count": session.get("profile", {}).get("constraint_count"),
            "overall_serendipity": survey.get("overall_serendipity"),
            "overall_novelty": survey.get("overall_novelty"),
            **row,
            "position": position[row["session_id"]],
        })
    return Response(
        content=buffer.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="swipe_to_discover_cards.csv"'},
    )


@router.post("/preview")
def preview(profile: TripProfile, strategy: str | None = None) -> dict:
    """
    Score the whole candidate pool for a profile and show the band of every
    place. Nothing is saved. Costs the strategy's LLM calls (one for verbalised
    sampling, REPEATED_SAMPLING_RUNS for repeated sampling).

    ?strategy=<name> scores with that strategy without switching the active
    one, so the same request can be compared across strategies.
    """
    strategy = strategy or novelty.active()
    if strategy not in {s["name"] for s in novelty.available()}:
        raise HTTPException(status_code=400, detail=f"Unknown strategy {strategy!r}.")
    pool = filter_pool(profile)
    if not pool:
        raise HTTPException(status_code=404, detail="No places found for these constraints.")
    try:
        scores = novelty.score_pool(profile, pool, strategy=strategy)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Scoring error: {exc}")
    if scores is None:
        raise HTTPException(
            status_code=400,
            detail=f"The {strategy!r} strategy measures no novelty score; nothing to preview.",
        )
    bands = banding.assign_bands(scores)
    places = [
        {
            "id": p["id"], "name": p["name"], "category": p.get("category", ""),
            "description": p.get("description", ""),
            "novelty_score": round(scores[p["id"]], 3), "novelty_level": bands[p["id"]],
        }
        for p in pool if p["id"] in scores
    ]
    places.sort(key=lambda p: p["novelty_score"])
    return {
        "config": current_config(),
        "strategy": strategy,
        "pool_size": len(pool),
        "scored": len(places),
        "band_sizes": {level: sum(p["novelty_level"] == level for p in places) for level in banding.LEVELS},
        "places": places,
    }
