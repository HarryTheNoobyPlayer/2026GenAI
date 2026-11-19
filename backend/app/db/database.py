import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).parent.parent.parent / "swipe.db"


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with get_conn() as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS sessions (
                session_id   TEXT PRIMARY KEY,
                profile_json TEXT NOT NULL,
                created_at   TEXT DEFAULT (datetime('now'))
            );

            CREATE TABLE IF NOT EXISTS cards (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id      TEXT NOT NULL,
                place_id        TEXT NOT NULL,
                name            TEXT NOT NULL,
                novelty_level   TEXT NOT NULL,
                novelty_score   REAL NOT NULL,
                shown_at        TEXT DEFAULT (datetime('now')),
                FOREIGN KEY (session_id) REFERENCES sessions(session_id)
            );

            CREATE TABLE IF NOT EXISTS swipes (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id      TEXT NOT NULL,
                place_id        TEXT NOT NULL,
                direction       TEXT NOT NULL,
                novelty_level   TEXT NOT NULL,
                swiped_at       TEXT DEFAULT (datetime('now')),
                FOREIGN KEY (session_id) REFERENCES sessions(session_id)
            );

            CREATE TABLE IF NOT EXISTS ratings (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id      TEXT NOT NULL,
                place_id        TEXT NOT NULL,
                novelty_level   TEXT NOT NULL,
                appeal          INTEGER NOT NULL,
                surprise        INTEGER NOT NULL,
                already_knew    INTEGER NOT NULL,
                rated_at        TEXT DEFAULT (datetime('now')),
                FOREIGN KEY (session_id) REFERENCES sessions(session_id)
            );
        """)
