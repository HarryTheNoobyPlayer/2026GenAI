"""Repeated-sampling strategy: frequencies, shuffling, k, failures, banding."""
import importlib
import json
import random
import threading

import pytest

from app.services import llm_client
from app.services.llm_client import LLMOutputError, extract_json
from app.services.novelty import repeated_sampling as rs


def _request(req: dict) -> dict:
    """The parsed first user message: {"trip_profile", "k", "candidates"}."""
    return extract_json(req["messages"][1]["content"])


def _is_retry(req: dict) -> bool:
    return len(req["messages"]) > 2


def _reply(req: dict, names: list[str]) -> str:
    """Pick the candidates with these names, answering with their per-run keys."""
    key_by_name = {c["name"]: c["key"] for c in _request(req)["candidates"]}
    return json.dumps({"picks": [key_by_name[n] for n in names]})


class Schedule:
    """Thread-safe responder: the n-th first attempt picks schedule[n % len(schedule)] (by name)."""

    def __init__(self, schedule: list[list[str]], fail_first: set[int] = frozenset(), fail_retries: bool = True):
        self.schedule = schedule
        self.fail_first = fail_first
        self.fail_retries = fail_retries
        self.n = 0
        self.lock = threading.Lock()

    def __call__(self, req: dict) -> str:
        if _is_retry(req):
            return '{"picks": []}' if self.fail_retries else _reply(req, self.schedule[0])
        with self.lock:
            n, self.n = self.n, self.n + 1
        if n in self.fail_first:
            return "not json at all"
        return _reply(req, self.schedule[n % len(self.schedule)])


@pytest.fixture
def names(pool) -> list[str]:
    return [p["name"] for p in pool]


@pytest.fixture
def ids_by_name(pool) -> dict[str, str]:
    return {p["name"]: p["id"] for p in pool}


# ── Frequencies ──────────────────────────────────────────────────────────────

def test_exact_frequencies(fake_llm, profile, pool, names, ids_by_name):
    # 15 places -> k = 5. Even runs pick names[0:5], odd runs names[0:3] + names[5:7].
    fake = fake_llm(Schedule([names[0:5], names[0:3] + names[5:7]]))
    freqs = rs.pick_frequencies(profile, pool, runs=4, rng=random.Random(1))

    expected = {p["id"]: 0.0 for p in pool}
    for n in names[0:3]:
        expected[ids_by_name[n]] = 1.0
    for n in names[3:7]:
        expected[ids_by_name[n]] = 0.5
    assert freqs == expected
    assert len(fake.calls) == 4


def test_call_settings_and_prompt(fake_llm, profile, pool):
    pool[0]["description"] = "word " * 60  # 300 chars
    fake = fake_llm(lambda req: _reply(req, [c["name"] for c in _request(req)["candidates"][:5]]))
    rs.pick_frequencies(profile, pool, runs=2)

    req = fake.calls[0]
    assert req["temperature"] == 0.9
    assert req["response_format"] == {"type": "json_object"}
    body = _request(req)
    assert body["trip_profile"] == {"destination": "Amsterdam", "dates": "3 days", "companion_type": "couple"}
    assert "novelty" not in req["messages"][0]["content"].lower()
    assert "novelty" not in req["messages"][1]["content"].lower()
    # short keys only, no place ids
    assert [c["key"] for c in body["candidates"]] == [f"c{i}" for i in range(1, 16)]
    assert "p001" not in req["messages"][1]["content"]
    assert all(set(c) == {"key", "name", "category", "description"} for c in body["candidates"])
    assert max(len(c["description"]) for c in body["candidates"]) <= 101
    assert [r.tag for r in llm_client.CALL_LOG] == ["repeated_sampling"] * 2


def test_shuffle_differs_across_runs(fake_llm, profile, pool, names):
    orders = []
    lock = threading.Lock()

    def responder(req):
        cands = _request(req)["candidates"]
        with lock:
            orders.append(tuple(c["name"] for c in cands))
        return _reply(req, names[:5])

    fake_llm(responder)
    rs.pick_frequencies(profile, pool, runs=6, rng=random.Random(0))

    assert len(orders) == 6
    assert all(sorted(o) == sorted(names) for o in orders)
    assert len(set(orders)) == 6


def test_seeded_shuffles_are_reproducible(fake_llm, profile, pool, names):
    seen: list[list[tuple]] = []
    for _ in range(2):
        orders = []
        fake_llm(lambda req: (orders.append(tuple(c["name"] for c in _request(req)["candidates"])),
                              _reply(req, names[:5]))[1])
        rs.pick_frequencies(profile, pool, runs=4, rng=random.Random(42))
        seen.append(sorted(orders))
    assert seen[0] == seen[1]


@pytest.mark.parametrize("size, k_arg, expected_k", [
    (15, None, 5),   # pool // 3 caps the default K=10
    (2, None, 1),    # never below 1
    (40, None, 10),  # default K
    (15, 3, 3),      # explicit k below the cap
    (15, 8, 5),      # explicit k still capped
])
def test_effective_k(fake_llm, profile, size, k_arg, expected_k):
    pool = [{"id": f"x{i}", "name": f"Place {i}", "category": "museum", "description": "d"} for i in range(size)]
    seen_k = []
    fake = fake_llm(lambda req: (seen_k.append(_request(req)["k"]),
                                 _reply(req, [c["name"] for c in _request(req)["candidates"][:expected_k]]))[1])
    freqs = rs.pick_frequencies(profile, pool, runs=3, k=k_arg)

    assert seen_k == [expected_k] * 3
    assert sum(freqs.values()) == pytest.approx(expected_k)  # each run picks exactly k
    assert set(freqs) == {p["id"] for p in pool}
    assert len(fake.calls) == 3


def test_default_runs_from_module_constant(fake_llm, profile, pool, names, monkeypatch):
    monkeypatch.setattr(rs, "RUNS", 3)
    fake = fake_llm(Schedule([names[:5]]))
    rs.pick_frequencies(profile, pool)
    assert len(fake.calls) == 3


def test_env_overrides(monkeypatch):
    before = (rs.RUNS, rs.K, rs.CONCURRENCY)
    monkeypatch.setenv("REPEATED_SAMPLING_RUNS", "7")
    monkeypatch.setenv("REPEATED_SAMPLING_K", "4")
    monkeypatch.setenv("REPEATED_SAMPLING_CONCURRENCY", "2")
    try:
        mod = importlib.reload(rs)
        assert (mod.RUNS, mod.K, mod.CONCURRENCY) == (7, 4, 2)
    finally:
        monkeypatch.undo()
        importlib.reload(rs)
    assert (rs.RUNS, rs.K, rs.CONCURRENCY) == before


def test_empty_pool_makes_no_calls(fake_llm, profile):
    fake = fake_llm(lambda req: pytest.fail("should not call the LLM"))
    assert rs.pick_frequencies(profile, [], runs=3) == {}
    assert fake.calls == []


# ── Validation and failures ──────────────────────────────────────────────────

@pytest.mark.parametrize("reply", [
    '{"picks": ["c1", "c2", "c3", "c4"]}',             # too few
    '{"picks": ["c1", "c2", "c3", "c4", "c5", "c6"]}',  # too many
    '{"picks": ["c1", "c1", "c2", "c3", "c4"]}',        # duplicate
    '{"picks": ["c1", "c2", "c3", "c4", "c99"]}',       # unknown key
    '{"picks": ["c1", "c2", "c3", "c4", 5]}',           # not a string
    '["c1", "c2", "c3", "c4", "c5"]',                   # bare array
])
def test_invalid_replies_rejected(reply):
    key_to_id = {f"c{i}": f"p{i}" for i in range(1, 16)}
    with pytest.raises(ValueError):
        rs._make_validator(key_to_id, 5)(json.loads(reply))


def test_validator_maps_keys_and_tolerates_case():
    key_to_id = {"c1": "a", "c2": "b", "c3": "c"}
    assert rs._make_validator(key_to_id, 2)({"picks": ["C3", " c1 "]}) == ["c", "a"]


def test_failed_runs_are_skipped(fake_llm, profile, pool, names, ids_by_name):
    # First attempt of one run is garbage and so is its retry -> 3 of 4 runs succeed.
    fake = fake_llm(Schedule([names[:5]], fail_first={0}))
    freqs = rs.pick_frequencies(profile, pool, runs=4)

    picked = {ids_by_name[n] for n in names[:5]}
    assert all(freqs[pid] == 1.0 for pid in picked)  # 3/3, not 3/4
    assert all(freqs[pid] == 0.0 for pid in freqs if pid not in picked)
    assert len(fake.calls) == 5  # 4 runs + 1 retry
    assert sum(not r.ok for r in llm_client.CALL_LOG) == 1


def test_run_recovered_on_retry_counts(fake_llm, profile, pool, names, ids_by_name):
    fake = fake_llm(Schedule([names[:5]], fail_first={0, 1}, fail_retries=False))
    freqs = rs.pick_frequencies(profile, pool, runs=4)
    assert all(freqs[ids_by_name[n]] == 1.0 for n in names[:5])
    assert len(fake.calls) == 6
    assert all(r.ok for r in llm_client.CALL_LOG)


def test_half_success_is_enough(fake_llm, profile, pool, names):
    fake_llm(Schedule([names[:5]], fail_first={0, 1}))
    freqs = rs.pick_frequencies(profile, pool, runs=4)
    assert sum(freqs.values()) == pytest.approx(5)


def test_raises_when_most_runs_fail(fake_llm, profile, pool, names):
    fake_llm(Schedule([names[:5]], fail_first={0, 1, 2}))
    with pytest.raises(LLMOutputError, match="1/4"):
        rs.pick_frequencies(profile, pool, runs=4)


def test_api_errors_propagate(fake_llm, profile, pool):
    def responder(req):
        raise RuntimeError("429 rate limited")

    fake_llm(responder)
    with pytest.raises(RuntimeError, match="rate limited"):
        rs.pick_frequencies(profile, pool, runs=4)


# ── curate(): banding ────────────────────────────────────────────────────────

@pytest.fixture
def three_tier(fake_llm, names, monkeypatch):
    """3 runs, k=5: names[0:5] picked 2/3, names[5:10] 1/3, names[10:15] never."""
    monkeypatch.setattr(rs, "RUNS", 3)
    return fake_llm(Schedule([names[0:5], names[0:5], names[5:10]]))


@pytest.mark.parametrize("level, tier, score", [
    ("low", slice(0, 5), 0.333),      # most picked = least novel
    ("medium", slice(5, 10), 0.667),
    ("high", slice(10, 15), 1.0),     # never picked = most novel
])
def test_curate_selects_band(three_tier, profile, pool, names, ids_by_name, level, tier, score):
    places = rs.curate(profile, pool, level, 10)

    assert len(places) == 5  # band is a third of the pool; no padding up to count
    assert {p.id for p in places} == {ids_by_name[n] for n in names[tier]}
    assert all(p.novelty_level == level for p in places)
    assert all(p.novelty_score == score for p in places)
    assert len(three_tier.calls) == 3


def test_curate_respects_count(three_tier, profile, pool, names, ids_by_name):
    places = rs.curate(profile, pool, "high", 3)
    assert len(places) == 3
    assert {p.id for p in places} <= {ids_by_name[n] for n in names[10:15]}


def test_curate_copies_place_fields(three_tier, profile, pool):
    by_id = {p["id"]: p for p in pool}
    for place in rs.curate(profile, pool, "medium", 5):
        src = by_id[place.id]
        assert (place.name, place.category, place.address, place.tags, place.lat, place.lon) == (
            src["name"], src["category"], src["address"], src["tags"], src["lat"], src["lon"])


def test_curate_rejects_bad_level_before_calling_llm(fake_llm, profile, pool):
    fake = fake_llm(lambda req: pytest.fail("should not call the LLM"))
    with pytest.raises(ValueError):
        rs.curate(profile, pool, "extreme", 5)
    assert fake.calls == []


def test_curate_empty_pool(fake_llm, profile):
    fake = fake_llm(lambda req: pytest.fail("should not call the LLM"))
    assert rs.curate(profile, [], "low", 5) == []
    assert fake.calls == []
