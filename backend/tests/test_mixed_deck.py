"""Balanced low/medium/high deck: banding helpers, the strategy router and POST /cards."""
import json
import random
from collections import Counter

import pytest
from fastapi.testclient import TestClient

from app.services import novelty
from app.services.novelty import banding


def test_split_count_is_even_and_sums():
    assert banding.split_count(9) == {"low": 3, "medium": 3, "high": 3}
    for count in range(0, 21):
        quota = banding.split_count(count, random.Random(count))
        assert sum(quota.values()) == count
        assert max(quota.values()) - min(quota.values()) <= 1


def test_split_count_remainder_rotates_over_levels():
    extra = Counter()
    for seed in range(300):
        quota = banding.split_count(10, random.Random(seed))
        extra[max(quota, key=quota.get)] += 1
    assert set(extra) == {"low", "medium", "high"}


def test_select_mixed_takes_each_level_from_its_own_band():
    scores = {f"p{i}": i / 14 for i in range(15)}
    picked = banding.select_mixed(scores, 9, mode="rank", rng=random.Random(1))
    assert {level: len(ids) for level, ids in picked.items()} == {"low": 3, "medium": 3, "high": 3}
    assert max(scores[p] for p in picked["low"]) < min(scores[p] for p in picked["medium"])
    assert max(scores[p] for p in picked["medium"]) < min(scores[p] for p in picked["high"])
    all_ids = [p for ids in picked.values() for p in ids]
    assert len(set(all_ids)) == 9


def test_select_mixed_never_pads_a_short_band():
    scores = {"a": 0.1, "b": 0.2, "c": 0.9}  # fixed cut-offs: two low, none medium, one high
    picked = banding.select_mixed(scores, 6, mode="fixed", rng=random.Random(0))
    assert sorted(picked["low"]) == ["a", "b"] and picked["medium"] == [] and picked["high"] == ["c"]


def _vs_reply(req):
    """Typicality falls with the candidate's position in the pool, whatever key it got."""
    candidates = json.loads(req["messages"][1]["content"])["candidates"]
    return json.dumps({"scores": {c["key"]: round(1 - int(c["name"].split()[-1]) / 20, 2) for c in candidates}})


@pytest.fixture
def numbered_pool():
    return [{"id": f"p{i}", "name": f"Place {i}", "category": "museum", "description": "", "address": "",
             "tags": []} for i in range(15)]


def test_curate_mixed_score_strategy_one_call(monkeypatch, fake_llm, profile, numbered_pool):
    monkeypatch.setattr(novelty, "_STRATEGY", "verbalised_sampling")
    fake = fake_llm(_vs_reply)
    cards = novelty.curate_mixed(profile, numbered_pool, 9, rng=random.Random(3))

    assert len(fake.calls) == 1  # the pool is scored once, not once per level
    assert Counter(c.novelty_level for c in cards) == {"low": 3, "medium": 3, "high": 3}
    assert len({c.id for c in cards}) == 9
    by_level = {lvl: [c.novelty_score for c in cards if c.novelty_level == lvl] for lvl in banding.LEVELS}
    assert max(by_level["low"]) < min(by_level["medium"]) <= max(by_level["medium"]) < min(by_level["high"])


def test_curate_mixed_is_shuffled(monkeypatch, fake_llm, profile, numbered_pool):
    monkeypatch.setattr(novelty, "_STRATEGY", "verbalised_sampling")
    fake_llm(_vs_reply)
    orders = {tuple(c.novelty_level for c in novelty.curate_mixed(profile, numbered_pool, 9, rng=random.Random(s)))
              for s in range(8)}
    assert len(orders) > 1
    assert ("low",) * 3 + ("medium",) * 3 + ("high",) * 3 not in orders


def test_curate_mixed_llm_baseline_no_duplicates(monkeypatch, fake_llm, profile, numbered_pool):
    monkeypatch.setattr(novelty, "_STRATEGY", "llm")

    def reply(req):
        body = json.loads(req["messages"][1]["content"])
        return json.dumps([c["id"] for c in body["candidates"][: body["count"]]])

    fake = fake_llm(reply)
    cards = novelty.curate_mixed(profile, numbered_pool, 9, rng=random.Random(0))
    assert len(fake.calls) == 3
    assert Counter(c.novelty_level for c in cards) == {"low": 3, "medium": 3, "high": 3}
    assert len({c.id for c in cards}) == 9


def test_unknown_strategy(monkeypatch, profile, numbered_pool):
    monkeypatch.setattr(novelty, "_STRATEGY", "nope")
    with pytest.raises(ValueError, match="Unknown NOVELTY_STRATEGY"):
        novelty.curate_mixed(profile, numbered_pool, 9)


def test_cards_route_defaults_to_mixed_deck(monkeypatch, tmp_path, fake_llm, numbered_pool):
    from app.db import database
    from app.main import app
    from app.routes import cards as cards_route

    monkeypatch.setattr(database, "DB_PATH", tmp_path / "test.db")
    database.init_db()
    monkeypatch.setattr(novelty, "_STRATEGY", "verbalised_sampling")
    monkeypatch.setattr(cards_route, "filter_pool", lambda profile: numbered_pool)
    monkeypatch.setattr(cards_route, "verify_shortlist", lambda cards, profile: cards)
    fake_llm(_vs_reply)

    client = TestClient(app)
    body = {"profile": {"destination": "Amsterdam", "dates": "3 days"}}  # no novelty_level sent
    res = client.post("/cards", json=body)
    assert res.status_code == 200, res.text
    data = res.json()
    assert Counter(c["novelty_level"] for c in data["cards"]) == {"low": 3, "medium": 3, "high": 3}

    with database.get_conn() as conn:
        rows = conn.execute("SELECT novelty_level, novelty_score FROM cards WHERE session_id = ?",
                            (data["session_id"],)).fetchall()
    assert len(rows) == 9 and len({r["novelty_score"] for r in rows}) > 3  # measured, not nominal

    assert client.post("/cards", json={**body, "novelty_level": "high", "count": 4}).json()["cards"][0]["novelty_level"] == "high"
    assert client.post("/cards", json={**body, "novelty_level": "extreme"}).status_code == 422
