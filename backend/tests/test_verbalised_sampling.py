"""Tests for the verbalised sampling novelty strategy (fake LLM, no network)."""
import json
import logging
import random

import pytest

from app.services import llm_client
from app.services.llm_client import LLMOutputError, extract_json
from app.services.novelty import banding
from app.services.novelty import verbalised_sampling as vs


# ── Helpers ──────────────────────────────────────────────────────────────────

def typicality_table(pool: list[dict]) -> dict[str, float]:
    """Distinct, exactly representable values: p001 = 15/16 (most typical) ... p015 = 1/16."""
    n = len(pool)
    return {p["id"]: (n + 1 - i) / 16 for i, p in enumerate(pool, start=1)}


def prompt_payload(req: dict) -> dict:
    return extract_json(req["messages"][1]["content"])


def candidates(req: dict) -> list[dict]:
    return prompt_payload(req)["candidates"]


def scorer(pool, table, *, drop=(), override=None, extra=None):
    """Responder that scores each prompted candidate from `table`, keyed by its short key."""
    name_to_id = {p["name"]: p["id"] for p in pool}
    override = override or {}

    def respond(req):
        scores = {}
        for c in candidates(req):
            pid = name_to_id[c["name"]]
            if pid in drop:
                continue
            scores[c["key"]] = override.get(pid, table[pid])
        scores.update(extra or {})
        return json.dumps({"scores": scores})

    return respond


def in_sequence(*responders):
    """Use responders[i] for the i-th call."""
    state = {"i": 0}

    def respond(req):
        r = responders[min(state["i"], len(responders) - 1)]
        state["i"] += 1
        return r(req)

    return respond


# ── score_typicality ─────────────────────────────────────────────────────────

def test_scores_map_back_to_pool_ids(fake_llm, profile, pool):
    table = typicality_table(pool)
    fake = fake_llm(scorer(pool, table))

    result = vs.score_typicality(profile, pool)

    assert result == pytest.approx(table)
    assert len(fake.calls) == 1
    req = fake.calls[0]
    assert req["temperature"] == 0.2
    assert req["response_format"] == {"type": "json_object"}
    rec = llm_client.CALL_LOG[-1]
    assert rec.tag == "verbalised_sampling" and rec.first_try_ok


def test_prompt_shuffles_and_uses_short_keys(fake_llm, profile, pool):
    table = typicality_table(pool)
    fake = fake_llm(scorer(pool, table))

    vs.score_typicality(profile, pool, rng=random.Random(1))
    vs.score_typicality(profile, pool, rng=random.Random(2))

    first, second = (candidates(req) for req in fake.calls)
    pool_names = [p["name"] for p in pool]
    for cands in (first, second):
        assert [c["key"] for c in cands] == [f"c{i}" for i in range(1, len(pool) + 1)]
        assert sorted(c["name"] for c in cands) == sorted(pool_names)
        assert [c["name"] for c in cands] != pool_names  # shuffled away from relevance order
    assert [c["name"] for c in first] != [c["name"] for c in second]

    content = fake.calls[0]["messages"][1]["content"]
    assert not any(p["id"] in content for p in pool)  # real ids never reach the model


def test_prompt_content(fake_llm, pool):
    from app.models.schemas import TripProfile

    profile = TripProfile(
        destination="Amsterdam", dates="3 days", companion_type="family",
        activity_type="art", time_of_day=["morning"],
    )
    pool[0]["description"] = "A very long description " * 20
    fake = fake_llm(scorer(pool, typicality_table(pool)))

    vs.score_typicality(profile, pool)

    payload = prompt_payload(fake.calls[0])
    assert payload["trip_profile"] == {
        "destination": "Amsterdam", "dates": "3 days", "activity_type": "art",
        "companion_type": "family", "time_of_day": ["morning"],
    }
    by_name = {c["name"]: c for c in payload["candidates"]}
    long_one = by_name[pool[0]["name"]]
    assert len(long_one["description"]) <= vs.DESCRIPTION_CHARS + 1
    assert long_one["description"].endswith("…")
    assert set(long_one) == {"key", "name", "category", "description", "tags"}
    assert by_name[pool[1]["name"]]["tags"] == pool[1]["tags"]
    system = fake.calls[0]["messages"][0]["content"]
    assert "top-10" in system and "probability" in system
    assert "novelty" not in system.lower()  # the condition must not leak into the measurement


def test_sizes_max_tokens_for_40_candidates(fake_llm, profile):
    big_pool = [
        {"id": f"x{i}", "name": f"Place {i}", "category": "museum", "description": "d", "tags": []}
        for i in range(40)
    ]
    table = {p["id"]: i / 40 for i, p in enumerate(big_pool)}
    fake = fake_llm(scorer(big_pool, table))

    result = vs.score_typicality(profile, big_pool)

    assert result == pytest.approx(table)
    assert fake.calls[0]["max_tokens"] >= 40 * 12


@pytest.mark.parametrize("bad_value", [1.5, -0.1, 83, "0.5", None, True])
def test_invalid_value_triggers_retry(fake_llm, profile, pool, bad_value):
    table = typicality_table(pool)
    fake = fake_llm(in_sequence(
        scorer(pool, table, override={"p003": bad_value}),
        scorer(pool, table),
    ))

    result = vs.score_typicality(profile, pool)

    assert len(fake.calls) == 2
    assert result == pytest.approx(table)
    feedback = fake.calls[1]["messages"][-1]["content"]
    assert "between 0.0 and 1.0" in feedback
    rec = llm_client.CALL_LOG[-1]
    assert rec.ok and not rec.first_try_ok and rec.attempts == 2


def test_low_coverage_triggers_retry_then_drops_missing(fake_llm, profile, pool):
    table = typicality_table(pool)
    fake = fake_llm(in_sequence(
        scorer(pool, table, drop={"p001", "p002", "p003"}),  # 12/15 = 80% < 90%
        scorer(pool, table, drop={"p004"}),                  # 14/15 = 93% is enough
    ))

    result = vs.score_typicality(profile, pool)

    assert len(fake.calls) == 2
    assert "only 12 of 15" in fake.calls[1]["messages"][-1]["content"]
    assert set(result) == set(table) - {"p004"}
    assert result == pytest.approx({k: v for k, v in table.items() if k != "p004"})


def test_wrong_shape_triggers_retry(fake_llm, profile, pool):
    table = typicality_table(pool)
    fake = fake_llm(in_sequence(lambda req: '{"c1": 0.5}', scorer(pool, table)))

    assert vs.score_typicality(profile, pool) == pytest.approx(table)
    assert len(fake.calls) == 2


def test_unknown_keys_ignored_with_warning(fake_llm, profile, pool, caplog):
    table = typicality_table(pool)
    fake = fake_llm(scorer(pool, table, extra={"c99": 0.5, "p001": 7}))

    with caplog.at_level(logging.WARNING, logger=vs.__name__):
        result = vs.score_typicality(profile, pool)

    assert len(fake.calls) == 1
    assert result == pytest.approx(table)
    assert "unknown candidate keys" in caplog.text


def test_keys_are_case_and_space_tolerant(fake_llm, profile, pool):
    table = typicality_table(pool)
    base = scorer(pool, table)

    def respond(req):
        scores = json.loads(base(req))["scores"]
        return json.dumps({"scores": {f" {k.upper()} ": v for k, v in scores.items()}})

    fake_llm(respond)
    assert vs.score_typicality(profile, pool) == pytest.approx(table)


def test_raises_after_two_bad_replies(fake_llm, profile, pool):
    table = typicality_table(pool)
    fake = fake_llm(scorer(pool, table, override={"p001": 2.0}))

    with pytest.raises(LLMOutputError):
        vs.score_typicality(profile, pool)
    assert len(fake.calls) == 2


def test_empty_pool_makes_no_call(fake_llm, profile):
    fake = fake_llm(lambda req: pytest.fail("no LLM call expected"))
    assert vs.score_typicality(profile, []) == {}
    assert fake.calls == []


def test_logs_distribution(fake_llm, profile, pool, caplog):
    fake_llm(scorer(pool, typicality_table(pool)))
    with caplog.at_level(logging.INFO, logger=vs.__name__):
        vs.score_typicality(profile, pool)
    assert "15/15 scored" in caplog.text and "median=" in caplog.text


# ── curate ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("level", ["low", "medium", "high"])
def test_curate_novelty_is_one_minus_typicality(fake_llm, profile, pool, monkeypatch, level):
    monkeypatch.setattr(banding, "BANDING_MODE", "rank")
    table = typicality_table(pool)
    fake_llm(scorer(pool, table))

    places = vs.curate(profile, pool, level, 10)

    assert places
    pool_by_id = {p["id"]: p for p in pool}
    for place in places:
        assert place.novelty_score == round(1 - table[place.id], 3)  # to_places rounds to 3 dp
        assert place.novelty_level == level
        assert place.name == pool_by_id[place.id]["name"]


@pytest.mark.parametrize("level, expected", [
    ("low", {"p001", "p002", "p003", "p004", "p005"}),     # most typical third
    ("medium", {"p006", "p007", "p008", "p009", "p010"}),
    ("high", {"p011", "p012", "p013", "p014", "p015"}),    # least typical third
])
def test_rank_banding_picks_the_right_third(fake_llm, profile, pool, monkeypatch, level, expected):
    monkeypatch.setattr(banding, "BANDING_MODE", "rank")
    fake = fake_llm(scorer(pool, typicality_table(pool)))

    places = vs.curate(profile, pool, level, 10)

    assert {p.id for p in places} == expected  # 5 < count: not padded from other bands
    assert all(p.novelty_level == level for p in places)
    assert len(fake.calls) == 1


def test_rank_banding_respects_count(fake_llm, profile, pool, monkeypatch):
    monkeypatch.setattr(banding, "BANDING_MODE", "rank")
    fake_llm(scorer(pool, typicality_table(pool)))

    places = vs.curate(profile, pool, "high", 2)

    assert len(places) == 2
    assert {p.id for p in places} <= {"p011", "p012", "p013", "p014", "p015"}


@pytest.mark.parametrize("level, expected", [
    # novelty = k/16 for p00k: low < 0.4 <= medium < 0.7 <= high
    ("low", {"p001", "p002", "p003", "p004", "p005", "p006"}),
    ("medium", {"p007", "p008", "p009", "p010", "p011"}),
    ("high", {"p012", "p013", "p014", "p015"}),
])
def test_fixed_banding_uses_cutoffs(fake_llm, profile, pool, monkeypatch, level, expected):
    monkeypatch.setattr(banding, "BANDING_MODE", "fixed")
    fake_llm(scorer(pool, typicality_table(pool)))

    places = vs.curate(profile, pool, level, 10)

    assert {p.id for p in places} == expected
    assert all(p.novelty_level == level for p in places)


def test_fixed_banding_can_return_nothing(fake_llm, profile, pool, monkeypatch):
    monkeypatch.setattr(banding, "BANDING_MODE", "fixed")
    fake_llm(scorer(pool, {p["id"]: 0.9 for p in pool}))  # everything very typical

    assert vs.curate(profile, pool, "high", 10) == []


def test_curate_skips_unscored_candidates(fake_llm, profile, pool, monkeypatch):
    monkeypatch.setattr(banding, "BANDING_MODE", "rank")
    fake_llm(scorer(pool, typicality_table(pool), drop={"p015"}))

    ids = {p.id for level in ("low", "medium", "high") for p in vs.curate(profile, pool, level, 10)}

    assert "p015" not in ids
    assert len(ids) == 14


def test_curate_rejects_unknown_level_before_calling_llm(fake_llm, profile, pool):
    fake = fake_llm(lambda req: pytest.fail("no LLM call expected"))
    with pytest.raises(ValueError):
        vs.curate(profile, pool, "extreme", 10)
    assert fake.calls == []
