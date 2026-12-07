"""LLM lookup of the place types that fit an activity (fake LLM, no network)."""
import json

import pytest

from app.services.data import activity_types, osm_pool

# The real function: conftest replaces the module attribute with a stub for every test.
real_types_for_activity = activity_types.types_for_activity


@pytest.fixture
def lookup(monkeypatch, tmp_path):
    monkeypatch.setattr(activity_types, "CACHE_FILE", tmp_path / "activity_types.json")
    monkeypatch.setattr(activity_types, "_mem", {})
    monkeypatch.setattr(activity_types, "_failed", {})
    return real_types_for_activity


def test_place_types_cover_every_fetched_type():
    assert set(activity_types.PLACE_TYPES) == set(osm_pool.CATEGORY_MAP)


def test_maps_activity_to_listed_types(fake_llm, lookup):
    fake = fake_llm(lambda req: '{"types": ["zoo", "Park", "nature_reserve", "spaceport"]}')
    assert lookup("Hiking, animals") == ["zoo", "park", "nature_reserve"]  # unknown names left out
    call = fake.calls[0]
    assert call["temperature"] == 0.0
    assert "Interests: Hiking, animals" in call["messages"][1]["content"]
    assert "- zoo: zoo, wildlife park or petting farm" in call["messages"][1]["content"]


def test_cached_in_memory_and_on_disk(fake_llm, lookup, monkeypatch):
    fake = fake_llm(lambda req: '{"types": ["museum"]}')
    assert lookup("museums") == ["museum"]
    assert lookup("  Museums ") == ["museum"]  # same phrase after normalising
    assert len(fake.calls) == 1
    assert json.loads(activity_types.CACHE_FILE.read_text()) == {"museums": ["museum"]}

    monkeypatch.setattr(activity_types, "_mem", {})  # a restart: the disk cache answers
    assert lookup("museums") == ["museum"]
    assert len(fake.calls) == 1


def test_empty_list_when_nothing_fits(fake_llm, lookup):
    fake_llm(lambda req: '{"types": []}')
    assert lookup("underwater basket weaving") == []


def test_only_unknown_names_retries_then_gives_none(fake_llm, lookup):
    fake = fake_llm(lambda req: '{"types": ["spaceport"]}')
    assert lookup("space travel") is None
    assert len(fake.calls) == 2  # one retry with the error shown
    assert lookup("space travel") is None  # failure remembered for a while: no new call
    assert len(fake.calls) == 2
    assert not activity_types.CACHE_FILE.exists()  # failures are not cached on disk


def test_no_activity_makes_no_call(fake_llm, lookup):
    fake = fake_llm(lambda req: '{"types": ["museum"]}')
    assert lookup(None) is None and lookup("  ") is None
    assert fake.calls == []
