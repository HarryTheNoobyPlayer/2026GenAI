import json
import uuid
from app.db.database import get_conn
from app.models.schemas import TripProfile, Place


def save_session(profile: TripProfile) -> str:
    session_id = str(uuid.uuid4())
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO sessions (session_id, profile_json) VALUES (?, ?)",
            (session_id, profile.model_dump_json()),
        )
    return session_id


def save_cards(session_id: str, cards: list[Place]) -> None:
    with get_conn() as conn:
        conn.executemany(
            "INSERT INTO cards (session_id, place_id, name, novelty_level, novelty_score) VALUES (?,?,?,?,?)",
            [(session_id, c.id, c.name, c.novelty_level, c.novelty_score) for c in cards],
        )


def save_swipe(session_id: str, place_id: str, direction: str, novelty_level: str) -> None:
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO swipes (session_id, place_id, direction, novelty_level) VALUES (?,?,?,?)",
            (session_id, place_id, direction, novelty_level),
        )


def save_rating(session_id: str, place_id: str, novelty_level: str, appeal: int, surprise: int, already_knew: bool) -> None:
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO ratings (session_id, place_id, novelty_level, appeal, surprise, already_knew) VALUES (?,?,?,?,?,?)",
            (session_id, place_id, novelty_level, appeal, surprise, int(already_knew)),
        )
