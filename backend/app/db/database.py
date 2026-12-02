import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).parent.parent.parent / "swipe.db"


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


# Columns added after the first release; init_db() adds them to an existing swipe.db.
SESSION_META_COLUMNS = {
    "pool_size": "INTEGER",          # candidates after the hard-constraint filter (A6)
    "requested_count": "INTEGER",    # cards asked for; delivered / requested = fill rate (A6)
    "novelty_strategy": "TEXT",
    "novelty_banding": "TEXT",
    "llm_provider": "TEXT",
    "llm_model": "TEXT",
    "data_source": "TEXT",
}


def _migrate(conn: sqlite3.Connection) -> None:
    existing = {row["name"] for row in conn.execute("PRAGMA table_info(sessions)")}
    for column, sql_type in SESSION_META_COLUMNS.items():
        if column not in existing:
            conn.execute(f"ALTER TABLE sessions ADD COLUMN {column} {sql_type}")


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

            CREATE TABLE IF NOT EXISTS session_surveys (
                id                   INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id           TEXT NOT NULL UNIQUE,
                overall_serendipity  INTEGER NOT NULL,
                overall_novelty      INTEGER NOT NULL,
                submitted_at         TEXT DEFAULT (datetime('now')),
                FOREIGN KEY (session_id) REFERENCES sessions(session_id)
            );
        """)
        _migrate(conn)
