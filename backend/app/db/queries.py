import json
import uuid
from app.db.database import SESSION_META_COLUMNS, get_conn
from app.models.schemas import TripProfile, Place


def save_session(profile: TripProfile, meta: dict | None = None) -> str:
    """meta: optional SESSION_META_COLUMNS values (pool size, strategy, model, ...)."""
    session_id = str(uuid.uuid4())
    meta = {k: v for k, v in (meta or {}).items() if k in SESSION_META_COLUMNS}
    columns = ["session_id", "profile_json", *meta]
    with get_conn() as conn:
        conn.execute(
            f"INSERT INTO sessions ({', '.join(columns)}) VALUES ({', '.join('?' * len(columns))})",
            (session_id, profile.model_dump_json(), *meta.values()),
        )
    return session_id


def save_cards(session_id: str, cards: list[Place]) -> None:
    with get_conn() as conn:
        conn.executemany(
            "INSERT INTO cards (session_id, place_id, name, novelty_level, novelty_score) VALUES (?,?,?,?,?)",
            [(session_id, c.id, c.name, c.novelty_level, c.novelty_score) for c in cards],
        )


def save_session_survey(session_id: str, overall_serendipity: int, overall_novelty: int) -> None:
    with get_conn() as conn:
        conn.execute(
            """INSERT INTO session_surveys (session_id, overall_serendipity, overall_novelty)
               VALUES (?, ?, ?)
               ON CONFLICT(session_id) DO UPDATE SET
                 overall_serendipity=excluded.overall_serendipity,
                 overall_novelty=excluded.overall_novelty,
                 submitted_at=datetime('now')""",
            (session_id, overall_serendipity, overall_novelty),
        )


def get_session_survey(session_id: str) -> dict | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM session_surveys WHERE session_id = ?", (session_id,)
        ).fetchone()
    return dict(row) if row else None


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


# ── Admin panel (read side) ──────────────────────────────────────────────────

def list_sessions() -> list[dict]:
    """Every session, newest first, with its profile parsed into 'profile'."""
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM sessions ORDER BY created_at DESC, rowid DESC").fetchall()
    sessions = []
    for row in rows:
        session = dict(row)
        session["profile"] = json.loads(session.pop("profile_json"))
        sessions.append(session)
    return sessions


def card_rows(session_id: str | None = None) -> list[dict]:
    """
    One row per card shown, in deck order, with its swipe and rating (None if
    there is none yet). If a card was swiped or rated twice, the latest counts.
    """
    sql = """
        SELECT c.session_id, c.place_id, c.name, c.novelty_level, c.novelty_score, c.shown_at,
               (SELECT s.direction FROM swipes s
                 WHERE s.session_id = c.session_id AND s.place_id = c.place_id
                 ORDER BY s.id DESC LIMIT 1) AS direction,
               r.appeal, r.surprise, r.already_knew
        FROM cards c
        LEFT JOIN ratings r ON r.id = (
            SELECT MAX(r2.id) FROM ratings r2
             WHERE r2.session_id = c.session_id AND r2.place_id = c.place_id)
    """
    params: tuple = ()
    if session_id is not None:
        sql += " WHERE c.session_id = ?"
        params = (session_id,)
    with get_conn() as conn:
        return [dict(row) for row in conn.execute(sql + " ORDER BY c.id", params)]


def delete_session(session_id: str) -> bool:
    """Remove a session and everything logged for it. Returns False if it did not exist."""
    with get_conn() as conn:
        for table in ("ratings", "swipes", "cards"):
            conn.execute(f"DELETE FROM {table} WHERE session_id = ?", (session_id,))
        return conn.execute("DELETE FROM sessions WHERE session_id = ?", (session_id,)).rowcount > 0
