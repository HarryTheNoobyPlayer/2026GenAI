"""Admin panel: KPI maths, the API, the token check and the sessions-table migration."""
import csv
import io
import json
import sqlite3

import pytest
from fastapi.testclient import TestClient

from app.db import database, queries
from app.models.schemas import Place, TripProfile
from app.services import admin_stats


def row(level, score, direction=None, appeal=None, surprise=None, knew=None, session="s1"):
    return {"session_id": session, "place_id": f"{level}{score}", "name": "x", "novelty_level": level,
            "novelty_score": score, "direction": direction, "appeal": appeal, "surprise": surprise,
            "already_knew": knew}


def test_card_stats():
    rows = [
        row("low", 0.1, "right", 5, 1, 1),
        row("low", 0.2, "left", 2, 2, 0),
        row("high", 0.9, "right", 4, 5, 0),
        row("high", 0.8, "left"),   # swiped, not rated
        row("high", 0.7),           # shown only
    ]
    stats = admin_stats.card_stats(rows)
    assert (stats["shown"], stats["swiped"], stats["kept"], stats["rated"]) == (5, 4, 2, 3)
    assert stats["keep_rate"] == 0.5
    assert stats["serendipity_rate"] == pytest.approx(0.333)  # only the 4/5 card counts
    assert stats["already_knew_rate"] == pytest.approx(0.333)
    assert stats["mean_appeal"] == pytest.approx(3.67) and stats["mean_surprise"] == pytest.approx(2.67)

    empty = admin_stats.card_stats([])
    assert empty["keep_rate"] is None and empty["serendipity_rate"] is None and empty["mean_appeal"] is None


def test_novelty_check():
    rising = [row("low", s, "right", 3, n) for s, n in [(0.1, 1), (0.3, 2), (0.5, 3), (0.9, 5)]]
    assert admin_stats.novelty_check(rising)["rho"] == 1.0
    falling = [row("low", s, "right", 3, n) for s, n in [(0.1, 5), (0.5, 3), (0.9, 1)]]
    assert admin_stats.novelty_check(falling)["rho"] == -1.0
    assert admin_stats.novelty_check(rising[:2])["note"] == "needs at least 3 rated cards"
    flat = [row("low", 0.5, "right", 3, n) for n in (1, 2, 3)]
    assert admin_stats.novelty_check(flat)["rho"] is None and "no variation" in admin_stats.novelty_check(flat)["note"]


def test_overview_groups_by_level_and_constraints():
    sessions = [
        {"session_id": "s1", "created_at": "t", "profile": {"destination": "A", "constraint_count": 2},
         "pool_size": 40, "requested_count": 2},
        {"session_id": "s2", "created_at": "t", "profile": {"destination": "B", "constraint_count": 6},
         "pool_size": 10, "requested_count": 4},
    ]
    rows = [
        row("low", 0.1, "right", 5, 4, 0, "s1"), row("high", 0.9, "left", 1, 5, 0, "s1"),
        row("low", 0.2, "right", 4, 4, 0, "s2"),
    ]
    out = admin_stats.overview(sessions, rows)
    assert out["totals"]["sessions"] == 2 and out["totals"]["complete_sessions"] == 2
    assert out["by_level"]["low"]["keep_rate"] == 1.0 and out["by_level"]["high"]["keep_rate"] == 0.0
    assert out["by_level"]["medium"]["shown"] == 0
    two, six = out["by_constraint_count"]
    assert (two["constraint_count"], two["mean_pool_size"], two["fill_rate"]) == (2, 40, 1.0)
    assert (six["constraint_count"], six["mean_pool_size"], six["fill_rate"]) == (6, 10, 0.25)


@pytest.fixture
def client(monkeypatch, tmp_path):
    from app.main import app

    monkeypatch.setattr(database, "DB_PATH", tmp_path / "admin.db")
    monkeypatch.delenv("ADMIN_TOKEN", raising=False)
    database.init_db()
    return TestClient(app)


def seed() -> str:
    profile = TripProfile(destination="Lisbon", dates="3 days", constraint_count=4)
    sid = queries.save_session(profile, {"pool_size": 30, "requested_count": 3,
                                         "novelty_strategy": "verbalised_sampling", "llm_model": "m",
                                         "not_a_column": "ignored"})
    cards = [Place(id=f"p{i}", name=f"Place {i}", category="c", description="", address="",
                   novelty_level=level, novelty_score=score)
             for i, (level, score) in enumerate([("low", 0.1), ("medium", 0.5), ("high", 0.9)])]
    queries.save_cards(sid, cards)
    queries.save_swipe(sid, "p0", "right", "low")
    queries.save_swipe(sid, "p2", "left", "high")
    queries.save_rating(sid, "p0", "low", 2, 1, True)
    queries.save_rating(sid, "p0", "low", 5, 2, False)   # corrected rating: the latest counts
    queries.save_rating(sid, "p1", "medium", 3, 3, False)
    queries.save_rating(sid, "p2", "high", 4, 5, False)
    return sid


def test_admin_api(client):
    sid = seed()

    over = client.get("/admin/overview").json()
    assert over["config"]["token_required"] is False
    assert {"llm_provider", "llm_model", "novelty_strategy", "novelty_banding", "data_source"} <= set(over["config"])
    assert over["totals"]["sessions"] == 1 and over["totals"]["shown"] == 3 and over["totals"]["rated"] == 3
    assert over["by_level"]["low"]["mean_appeal"] == 5.0
    assert over["novelty_check"] == {"n": 3, "rho": 1.0, "p": 0.0, "note": None}
    assert over["by_constraint_count"][0]["fill_rate"] == 1.0

    (listed,) = client.get("/admin/sessions").json()
    assert (listed["destination"], listed["cards"], listed["kept"], listed["complete"]) == ("Lisbon", 3, 1, True)
    assert listed["novelty_strategy"] == "verbalised_sampling" and listed["pool_size"] == 30

    detail = client.get(f"/admin/sessions/{sid}").json()
    assert [c["name"] for c in detail["cards"]] == ["Place 0", "Place 1", "Place 2"]  # deck order
    assert detail["cards"][0]["appeal"] == 5 and detail["cards"][1]["direction"] is None
    assert detail["session"]["profile"]["destination"] == "Lisbon"

    exported = list(csv.DictReader(io.StringIO(client.get("/admin/export.csv").text)))
    assert len(exported) == 3 and exported[2]["position"] == "3"
    assert exported[0]["destination"] == "Lisbon" and exported[0]["constraint_count"] == "4"
    assert exported[2]["novelty_score"] == "0.9" and exported[2]["surprise"] == "5"

    assert client.get("/admin/sessions/nope").status_code == 404
    assert client.delete(f"/admin/sessions/{sid}").json() == {"deleted": sid}
    assert client.get("/admin/sessions").json() == [] and queries.card_rows() == []
    assert client.delete(f"/admin/sessions/{sid}").status_code == 404


def test_admin_token(client, monkeypatch):
    monkeypatch.setenv("ADMIN_TOKEN", "s3cret")
    assert client.get("/admin/overview").status_code == 401
    assert client.get("/admin/overview", headers={"X-Admin-Token": "wrong"}).status_code == 401
    res = client.get("/admin/overview", headers={"X-Admin-Token": "s3cret"})
    assert res.status_code == 200 and res.json()["config"]["token_required"] is True
    assert client.get("/health").status_code == 200  # the participant API stays open


def test_preview(client, monkeypatch, fake_llm):
    from app.routes import admin
    from app.services import novelty

    pool = [{"id": f"p{i}", "name": f"Place {i}", "category": "museum", "description": "", "tags": []}
            for i in range(9)]
    monkeypatch.setattr(admin, "filter_pool", lambda profile: pool)
    monkeypatch.setattr(novelty, "_STRATEGY", "verbalised_sampling")
    fake_llm(lambda req: json.dumps({"scores": {
        c["key"]: round(1 - int(c["name"].split()[-1]) / 10, 2)
        for c in json.loads(req["messages"][1]["content"])["candidates"]}}))

    body = {"destination": "Lisbon", "dates": "3 days"}
    data = client.post("/admin/preview", json=body).json()
    assert data["pool_size"] == 9 and data["band_sizes"] == {"low": 3, "medium": 3, "high": 3}
    assert [p["name"] for p in data["places"]] == [f"Place {i}" for i in range(9)]  # sorted by novelty
    assert data["places"][0]["novelty_level"] == "low" and data["places"][-1]["novelty_level"] == "high"
    assert queries.list_sessions() == []  # a preview is never logged

    monkeypatch.setattr(novelty, "_STRATEGY", "llm")
    assert client.post("/admin/preview", json=body).status_code == 400
    monkeypatch.setattr(admin, "filter_pool", lambda profile: [])
    assert client.post("/admin/preview", json=body).status_code == 404


def test_init_db_migrates_an_old_sessions_table(monkeypatch, tmp_path):
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE sessions (session_id TEXT PRIMARY KEY, profile_json TEXT NOT NULL, "
                 "created_at TEXT DEFAULT (datetime('now')))")
    conn.execute("INSERT INTO sessions (session_id, profile_json) VALUES ('old', ?)",
                 (TripProfile(destination="Rome", dates="2 days").model_dump_json(),))
    conn.commit()
    conn.close()

    monkeypatch.setattr(database, "DB_PATH", path)
    database.init_db()
    database.init_db()  # idempotent
    (old,) = queries.list_sessions()
    assert old["profile"]["destination"] == "Rome" and old["pool_size"] is None
    assert queries.save_session(TripProfile(destination="Oslo", dates="1 day"), {"pool_size": 7})
    assert {s["pool_size"] for s in queries.list_sessions()} == {None, 7}
