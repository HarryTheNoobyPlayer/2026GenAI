"""Switching the novelty strategy at runtime: the router, PUT /admin/strategy, POST /cards and the preview."""
import json
import math
import random
import re
from collections import Counter

import pytest
from fastapi.testclient import TestClient

from app.db import database, queries
from app.services import novelty
from app.services.novelty import embedding_distance, repeated_sampling

BODY = {"profile": {"destination": "Amsterdam", "dates": "3 days"}}


def _number(candidate: dict) -> int:
    return int(candidate["name"].split()[-1])


def _reply(req: dict) -> str:
    """
    Answer as whichever strategy is asking. Repeated sampling (its request has a
    "k") always picks the k lowest-numbered places; verbalised sampling gets a
    typicality that falls with the place number.
    """
    body = json.loads(req["messages"][1]["content"])
    if "k" in body:
        ranked = sorted(body["candidates"], key=_number)
        return json.dumps({"picks": [c["key"] for c in ranked[: body["k"]]]})
    return json.dumps({"scores": {c["key"]: round(1 - _number(c) / 20, 2) for c in body["candidates"]}})


@pytest.fixture
def numbered_pool():
    return [{"id": f"p{i}", "name": f"Place {i}", "category": "museum", "description": "", "address": "",
             "tags": []} for i in range(15)]


@pytest.fixture(autouse=True)
def start_on_verbalised_sampling(monkeypatch):
    """set_active() changes module state; monkeypatch puts it back after each test."""
    monkeypatch.setattr(novelty, "_STRATEGY", "verbalised_sampling")


@pytest.fixture
def client(monkeypatch, tmp_path, numbered_pool):
    from app.main import app
    from app.routes import admin, cards

    monkeypatch.setattr(database, "DB_PATH", tmp_path / "switch.db")
    monkeypatch.delenv("ADMIN_TOKEN", raising=False)
    database.init_db()
    for route in (admin, cards):
        monkeypatch.setattr(route, "filter_pool", lambda profile: numbered_pool)
    monkeypatch.setattr(cards, "verify_shortlist", lambda shortlist, profile: shortlist)
    return TestClient(app)


# ── Router ───────────────────────────────────────────────────────────────────

def test_set_active_switches_and_rejects_unknown_names():
    assert novelty.active() == "verbalised_sampling"
    assert novelty.set_active("repeated_sampling") == "repeated_sampling"
    assert novelty.active() == "repeated_sampling"
    with pytest.raises(ValueError, match="Unknown NOVELTY_STRATEGY"):
        novelty.set_active("nope")
    assert novelty.active() == "repeated_sampling"  # a rejected switch changes nothing


def test_available_describes_the_registered_strategies():
    listed = {s["name"]: s for s in novelty.available()}
    assert set(listed) == set(novelty._MODULES)
    assert listed["llm"]["measures_score"] is False
    for name in ("verbalised_sampling", "repeated_sampling", "embedding_distance"):
        assert listed[name]["measures_score"] is True and listed[name]["summary"]


def test_strategy_argument_overrides_the_active_one(fake_llm, profile, numbered_pool):
    fake = fake_llm(_reply)
    cards = novelty.curate_mixed(profile, numbered_pool, 9, rng=random.Random(1), strategy="repeated_sampling")

    assert len(fake.calls) == repeated_sampling.RUNS
    assert novelty.active() == "verbalised_sampling"  # the override is for this call only
    assert Counter(c.novelty_level for c in cards) == {"low": 3, "medium": 3, "high": 3}
    always_picked = {f"Place {i}" for i in range(5)}
    for card in cards:
        assert card.novelty_score == (0.0 if card.name in always_picked else 1.0)
        assert (card.novelty_level == "low") == (card.name in always_picked)

    assert novelty.score_pool(profile, numbered_pool, strategy="llm") is None
    with pytest.raises(ValueError, match="Unknown NOVELTY_STRATEGY"):
        novelty.curate(profile, numbered_pool, "low", 3, strategy="nope")


# ── API ──────────────────────────────────────────────────────────────────────

def test_admin_switch_changes_the_strategy_of_new_decks(client, fake_llm):
    fake = fake_llm(_reply)
    config = client.get("/admin/overview").json()["config"]
    assert config["novelty_strategy"] == "verbalised_sampling"
    assert config["novelty_strategy_default"] == novelty.default()
    assert {s["name"] for s in config["novelty_strategies"]} >= {
        "llm", "verbalised_sampling", "repeated_sampling", "embedding_distance"}

    first = client.post("/cards", json=BODY).json()
    assert len(fake.calls) == 1

    res = client.put("/admin/strategy", json={"strategy": "repeated_sampling"})
    assert res.status_code == 200 and res.json()["novelty_strategy"] == "repeated_sampling"
    assert client.get("/admin/overview").json()["config"]["novelty_strategy"] == "repeated_sampling"

    second = client.post("/cards", json=BODY).json()
    assert len(fake.calls) == 1 + repeated_sampling.RUNS
    assert {c["novelty_score"] for c in second["cards"]} == {0.0, 1.0}

    logged = {s["session_id"]: s["novelty_strategy"] for s in queries.list_sessions()}
    assert logged == {first["session_id"]: "verbalised_sampling", second["session_id"]: "repeated_sampling"}

    assert client.put("/admin/strategy", json={"strategy": "nope"}).status_code == 400
    assert novelty.active() == "repeated_sampling"


def test_embedding_distance_is_switchable_and_makes_no_llm_call(client, fake_llm, monkeypatch):
    def embed(texts):
        """Place i sits i/14 of a quarter turn away from the traveller's interests."""
        vectors = []
        for text in texts:
            match = re.search(r"Place (\d+)", text)
            angle = int(match.group(1)) / 14 * math.pi / 2 if match else 0.0
            vectors.append([math.cos(angle), math.sin(angle)])
        return vectors

    monkeypatch.setattr(embedding_distance, "default_embedder", embed)
    fake = fake_llm(_reply)
    body = {"profile": {**BODY["profile"], "activity_type": "art"}}

    assert client.put("/admin/strategy", json={"strategy": "embedding_distance"}).status_code == 200
    data = client.post("/cards", json=body).json()

    assert fake.calls == []
    assert Counter(c["novelty_level"] for c in data["cards"]) == {"low": 3, "medium": 3, "high": 3}
    for card in data["cards"]:  # places 0-4 are nearest the interests, 10-14 farthest
        assert card["novelty_level"] == ("low", "medium", "high")[int(card["name"].split()[-1]) // 5]
    (session,) = queries.list_sessions()
    assert session["novelty_strategy"] == "embedding_distance"

    assert client.put("/admin/strategy", json={"strategy": "llm"}).status_code == 200
    scored = client.post("/admin/preview?strategy=embedding_distance", json=body["profile"]).json()
    assert scored["strategy"] == "embedding_distance"
    assert scored["band_sizes"] == {"low": 5, "medium": 5, "high": 5}


def test_switch_needs_the_admin_token(client, monkeypatch):
    monkeypatch.setenv("ADMIN_TOKEN", "s3cret")
    assert client.put("/admin/strategy", json={"strategy": "llm"}).status_code == 401
    assert novelty.active() == "verbalised_sampling"
    ok = client.put("/admin/strategy", json={"strategy": "llm"}, headers={"X-Admin-Token": "s3cret"})
    assert ok.status_code == 200 and novelty.active() == "llm"


def test_preview_scores_with_a_chosen_strategy_without_switching(client, fake_llm):
    fake = fake_llm(_reply)
    profile = BODY["profile"]

    data = client.post("/admin/preview?strategy=repeated_sampling", json=profile).json()
    assert data["strategy"] == "repeated_sampling" and len(fake.calls) == repeated_sampling.RUNS
    assert data["band_sizes"] == {"low": 5, "medium": 5, "high": 5}
    assert {p["name"] for p in data["places"] if p["novelty_level"] == "low"} == {f"Place {i}" for i in range(5)}
    assert novelty.active() == "verbalised_sampling"

    assert client.post("/admin/preview", json=profile).json()["strategy"] == "verbalised_sampling"
    assert client.post("/admin/preview?strategy=llm", json=profile).status_code == 400   # measures no score
    assert client.post("/admin/preview?strategy=nope", json=profile).status_code == 400
    assert queries.list_sessions() == []
