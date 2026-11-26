"""
The three LLM callers (interpreter, itinerary, llm curator) on top of chat_json():
validation, one retry with error feedback, CALL_LOG records. Fake client only.
"""
import json
import random

import pytest

from app.models.schemas import Place, TripProfile
from app.services import llm_client
from app.services.interpreter import INTERPRET_SYSTEM, count_constraints, interpret
from app.services.itinerary import build_itinerary
from app.services.llm_client import CALL_LOG, LLMOutputError, extract_json
from app.services.novelty import llm_curator
from app.services.novelty.llm_curator import curate


def user_payload(req: dict):
    """The JSON the caller sent as the first user message."""
    return extract_json(req["messages"][1]["content"])


def scripted(*replies):
    """Responder that returns the given replies in order (callables get the request)."""
    it = iter(replies)

    def responder(req):
        r = next(it)
        return r(req) if callable(r) else r
    return responder


def candidate_keys(req: dict) -> list[str]:
    return [c["id"] for c in user_payload(req)["candidates"]]


def pick_first(req: dict) -> str:
    payload = user_payload(req)
    return json.dumps(candidate_keys(req)[: payload["count"]])


# ── Interpreter ──────────────────────────────────────────────────────────────

PROFILE_JSON = {
    "destination": "Lisbon",
    "dates": "4 days in May",
    "budget_per_day": 80,
    "distance_km": None,
    "activity_type": "food",
    "travel_style": "",
    "extra_wishes": None,
    "companion_type": "solo",
    "indoor_outdoor": [],
    "time_of_day": ["evening"],
    "constraint_count": 99,
}


def test_interpreter_success_computes_constraint_count(fake_llm):
    fake = fake_llm(lambda req: json.dumps(PROFILE_JSON))
    profile = interpret("4 days of food in Lisbon in May, solo, €80/day, evenings")

    assert profile.destination == "Lisbon"
    # 2 + budget + activity_type + companion_type + time_of_day; blank string and [] don't count
    assert profile.constraint_count == 6
    req = fake.calls[0]
    assert req["response_format"] == {"type": "json_object"}
    assert "constraint_count" not in INTERPRET_SYSTEM
    rec = CALL_LOG[-1]
    assert (rec.tag, rec.ok, rec.first_try_ok, rec.attempts) == ("interpreter", True, True, 1)


@pytest.mark.parametrize("fields, expected", [
    ({}, 2),
    ({"indoor_outdoor": [], "time_of_day": [], "extra_wishes": "  "}, 2),
    ({"budget_per_day": 0}, 3),  # 0 is a set value, not "missing"
    ({
        "budget_per_day": 50, "distance_km": 3, "activity_type": "museums",
        "travel_style": "relaxed", "extra_wishes": "no stairs", "companion_type": "family",
        "indoor_outdoor": ["indoor"], "time_of_day": ["morning", "afternoon"],
    }, 10),
])
def test_count_constraints(fields, expected):
    assert count_constraints(TripProfile(destination="X", dates="2 days", **fields)) == expected


def test_interpreter_null_lists_are_accepted(fake_llm):
    fake_llm(lambda req: json.dumps({**PROFILE_JSON, "indoor_outdoor": None, "time_of_day": None}))
    profile = interpret("anything")
    assert profile.indoor_outdoor == [] and profile.time_of_day == []
    assert CALL_LOG[-1].first_try_ok is True


def test_interpreter_invalid_json_then_success(fake_llm):
    fake = fake_llm(scripted("Sure! Here is the profile: {destination: Lisbon", json.dumps(PROFILE_JSON)))
    profile = interpret("Lisbon")

    assert profile.destination == "Lisbon"
    rec = CALL_LOG[-1]
    assert rec.ok is True and rec.first_try_ok is False and rec.attempts == 2
    retry_msgs = fake.calls[1]["messages"]
    assert retry_msgs[-1]["role"] == "user" and "invalid" in retry_msgs[-1]["content"]


def test_interpreter_missing_destination_retries_then_gives_up(fake_llm):
    fake = fake_llm(lambda req: json.dumps({**PROFILE_JSON, "destination": None}))
    with pytest.raises(LLMOutputError):
        interpret("somewhere warm")
    assert len(fake.calls) == 2
    rec = CALL_LOG[-1]
    assert rec.ok is False and rec.first_try_ok is False and rec.attempts == 2


# ── LLM curator ──────────────────────────────────────────────────────────────

def test_curator_success(fake_llm, profile, pool):
    fake = fake_llm(pick_first)
    places = curate(profile, pool, "high", 5)

    pool_ids = {p["id"] for p in pool}
    assert len(places) == 5
    assert len({p.id for p in places}) == 5 and {p.id for p in places} <= pool_ids
    assert all(p.novelty_level == "high" and p.novelty_score == 0.8 for p in places)
    assert "response_format" not in fake.calls[0]
    rec = CALL_LOG[-1]
    assert (rec.tag, rec.ok, rec.first_try_ok, rec.attempts) == ("curator", True, True, 1)


@pytest.mark.parametrize("level, score", [("low", 0.2), ("medium", 0.5), ("high", 0.8)])
def test_curator_uses_nominal_band_score(fake_llm, profile, pool, level, score):
    fake_llm(pick_first)
    assert {p.novelty_score for p in curate(profile, pool, level, 4)} == {score}


def test_curator_shuffles_and_short_keys_candidates(fake_llm, profile, pool, monkeypatch):
    monkeypatch.setattr(llm_curator, "_rng", random.Random(0))
    fake = fake_llm(lambda req: '["c1", "c2", "c3"]')
    places = curate(profile, pool, "medium", 3)

    req = fake.calls[0]
    candidates = user_payload(req)["candidates"]
    assert [c["id"] for c in candidates] == [f"c{i}" for i in range(1, len(pool) + 1)]
    assert sorted(c["name"] for c in candidates) == sorted(p["name"] for p in pool)
    assert [c["name"] for c in candidates] != [p["name"] for p in pool]  # shuffled
    assert not any(p["id"] in req["messages"][1]["content"] for p in pool)  # pool ids never sent
    # keys map back to the right pool places, in the model's order
    assert [p.name for p in places] == [c["name"] for c in candidates[:3]]


def test_curator_shuffle_differs_between_calls(fake_llm, profile, pool):
    fake = fake_llm(pick_first)
    for _ in range(3):
        curate(profile, pool, "low", 2)
    orders = {tuple(c["name"] for c in user_payload(r)["candidates"]) for r in fake.calls}
    assert len(orders) > 1


@pytest.mark.parametrize("bad_reply", [
    '["c1", "c2", "c99"]',        # unknown key
    '["c1", "c1", "c2"]',         # duplicate
    '["c1", "c2"]',               # too short
    '["c1", "c2", "c3", "c4"]',   # too long
    '["p001", "p002", "p003"]',   # raw pool ids are not valid keys
    '{"ids": ["c1", "c2", "c3"]}',  # not an array
])
def test_curator_invalid_ids_trigger_retry(fake_llm, profile, pool, bad_reply):
    fake = fake_llm(scripted(bad_reply, '["c4", "c5", "c6"]'))
    places = curate(profile, pool, "medium", 3)

    assert len(places) == 3
    assert len(fake.calls) == 2
    rec = CALL_LOG[-1]
    assert rec.ok is True and rec.first_try_ok is False and rec.attempts == 2


def test_curator_gives_up_after_retry(fake_llm, profile, pool):
    fake = fake_llm(lambda req: '["c1", "c1", "nope"]')
    with pytest.raises(LLMOutputError):
        curate(profile, pool, "low", 3)
    assert len(fake.calls) == 2
    assert CALL_LOG[-1].ok is False


def test_curator_count_capped_at_pool_size(fake_llm, profile, pool):
    small = pool[:4]
    fake = fake_llm(pick_first)
    places = curate(profile, small, "medium", 10)
    assert user_payload(fake.calls[0])["count"] == 4
    assert len(places) == 4


def test_curator_empty_pool_skips_llm(fake_llm, profile):
    fake = fake_llm(pick_first)
    assert curate(profile, [], "medium", 5) == []
    assert fake.calls == []


# ── Itinerary ────────────────────────────────────────────────────────────────

def as_places(pool_dicts):
    return [Place(**p, novelty_level="medium", novelty_score=0.5) for p in pool_dicts]


def itinerary_reply(names, destination="Amsterdam"):
    return json.dumps({
        "destination": destination,
        "days": [{
            "day": 1,
            "theme": "Mixed",
            "places": [
                {"name": n, "start_time": f"{9 + 2 * i:02d}:00", "end_time": f"{10 + 2 * i:02d}:30", "notes": "Look around."}
                for i, n in enumerate(names)
            ],
            "tips": "Rent a bike.",
        }],
        "summary": "A day out.",
    })


def test_itinerary_success(fake_llm, profile, pool):
    kept = as_places(pool[:3])
    fake = fake_llm(lambda req: itinerary_reply([p.name for p in kept]))
    result = build_itinerary(profile, kept)

    assert result.destination == "Amsterdam"
    assert [s.name for s in result.days[0].places] == [p.name for p in kept]
    assert fake.calls[0]["response_format"] == {"type": "json_object"}
    rec = CALL_LOG[-1]
    assert (rec.tag, rec.ok, rec.first_try_ok, rec.attempts) == ("itinerary", True, True, 1)


def test_itinerary_rejects_place_not_kept(fake_llm, profile, pool):
    kept = as_places(pool[:2])
    good = [p.name for p in kept]
    fake = fake_llm(scripted(itinerary_reply(good + ["Anne Frank House"]), itinerary_reply(good)))
    result = build_itinerary(profile, kept)

    assert [s.name for s in result.days[0].places] == good
    rec = CALL_LOG[-1]
    assert rec.first_try_ok is False and rec.attempts == 2
    assert "Anne Frank House" in fake.calls[1]["messages"][-1]["content"]


def test_itinerary_gives_up_on_unknown_places(fake_llm, profile, pool):
    kept = as_places(pool[:2])
    fake_llm(lambda req: itinerary_reply(["Anne Frank House"]))
    with pytest.raises(LLMOutputError):
        build_itinerary(profile, kept)
    assert CALL_LOG[-1].ok is False


def test_itinerary_tolerates_case_and_whitespace(fake_llm, profile, pool):
    kept = as_places(pool[:1])  # "The Rijksmuseum"
    fake_llm(lambda req: itinerary_reply(["  the   RIJKSMUSEUM "]))
    result = build_itinerary(profile, kept)
    assert result.days[0].places[0].name == "The Rijksmuseum"
    assert CALL_LOG[-1].first_try_ok is True


@pytest.mark.parametrize("bad_reply", [
    '{"destination": "Amsterdam", "days": [], "summary": "x"}',
    '{"destination": "Amsterdam", "days": [{"day": 1, "places": []}], "summary": "x"}',  # no theme
    '[{"day": 1}]',
])
def test_itinerary_structural_errors_retry(fake_llm, profile, pool, bad_reply):
    kept = as_places(pool[:1])
    fake_llm(scripted(bad_reply, itinerary_reply([kept[0].name])))
    build_itinerary(profile, kept)
    assert CALL_LOG[-1].attempts == 2


def test_itinerary_empty_kept_skips_llm(fake_llm, profile):
    fake = fake_llm(lambda req: "{}")
    result = build_itinerary(profile, [])
    assert result.days == [] and result.destination == "Amsterdam"
    assert fake.calls == []
    assert llm_client.CALL_LOG == []
