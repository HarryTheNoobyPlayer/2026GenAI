"""Places verifier: matching, drop rules and caching, with Google faked (no network)."""
import pytest

from app.models.schemas import TripProfile
from app.services import places_verifier as pv
from app.services.data import osm_pool

# Two places 1 km apart in Amsterdam.
GARDEN = {"id": "osm_n1", "name": "Oranjehof", "lat": 52.3600, "lon": 4.8850}
CAFE = {"id": "osm_n2", "name": "Cafe Kat", "lat": 52.3690, "lon": 4.8850}


def google(name, lat, lon, **fields):
    return {"displayName": {"text": name}, "location": {"latitude": lat, "longitude": lon},
            "types": ["point_of_interest", "establishment"], "businessStatus": "OPERATIONAL", **fields}


@pytest.fixture
def fake_google(monkeypatch, tmp_path):
    """Install a {place name: [google results]} table; returns the list of queries made."""
    monkeypatch.setenv("GOOGLE_PLACES_API_KEY", "test-key")
    monkeypatch.setattr(pv, "CACHE_DIR", tmp_path)
    queries: list[str] = []

    def install(table: dict[str, list[dict]]):
        def post(url, headers, json, timeout):
            queries.append(json["textQuery"])
            name = next(n for n in table if json["textQuery"].startswith(n))
            return type("Resp", (), {"status_code": 200, "raise_for_status": lambda self: None,
                                     "json": lambda self: {"places": table[name]}})()
        monkeypatch.setattr(pv.httpx, "post", post)
        return queries
    return install


@pytest.fixture
def trip():
    return TripProfile(destination="Amsterdam", dates="3 days", budget_per_day=100)


def test_keeps_matching_open_place(fake_google, trip):
    fake_google({"Oranjehof": [google("Oranjehof", 52.3601, 4.8851, rating=4.6, userRatingCount=40)]})
    assert pv.verify_pool([GARDEN], trip) == [GARDEN]


def test_drops_place_google_cannot_find(fake_google, trip):
    fake_google({"Oranjehof": []})
    assert pv.verify_pool([GARDEN], trip) == []


def test_drops_closed_place(fake_google, trip):
    fake_google({"Oranjehof": [google("Oranjehof", 52.3601, 4.8851, businessStatus="CLOSED_PERMANENTLY")]})
    assert pv.verify_pool([GARDEN], trip) == []


def test_far_away_namesake_is_not_a_match(fake_google, trip):
    # Same name, 1 km away: a different place, so this one counts as not found.
    fake_google({"Oranjehof": [google("Oranjehof", 52.3690, 4.8850)]})
    assert pv.verify_pool([GARDEN], trip) == []


def test_nearby_place_with_other_name_is_not_a_match(fake_google, trip):
    fake_google({"Oranjehof": [google("Albert Heijn", 52.3602, 4.8852)]})
    assert pv.verify_pool([GARDEN], trip) == []


def test_city_result_is_not_a_place(fake_google, trip):
    viewpoint = {"id": "osm_n3", "name": "Amsterdam", "lat": 52.3600, "lon": 4.8850}
    city = google("Amsterdam", 52.3601, 4.8851, types=["locality", "political"])
    fake_google({"Amsterdam": [city]})
    assert pv.verify_pool([viewpoint], trip) == []


def test_low_rating_and_over_budget_dropped(fake_google):
    fake_google({
        "Oranjehof": [google("Oranjehof", 52.3601, 4.8851, rating=2.9, userRatingCount=50)],
        "Cafe Kat": [google("Café Kat", 52.3690, 4.8850, priceLevel="PRICE_LEVEL_VERY_EXPENSIVE")],
    })
    assert pv.verify_pool([GARDEN, CAFE], TripProfile(destination="Amsterdam", dates="3 days", budget_per_day=50)) == []


def test_api_error_keeps_place_and_is_not_cached(fake_google, monkeypatch, trip):
    fake_google({})

    def fail(*args, **kwargs):
        raise RuntimeError("billing not enabled")
    monkeypatch.setattr(pv.httpx, "post", fail)
    assert pv.verify_pool([GARDEN], trip) == [GARDEN]
    assert not list(pv.CACHE_DIR.iterdir())


def test_results_are_cached(fake_google, trip):
    queries = fake_google({"Oranjehof": [google("Oranjehof", 52.3601, 4.8851)]})
    pv.verify_pool([GARDEN], trip)
    pv.verify_pool([GARDEN], trip)
    assert len(queries) == 1


def test_no_key_passes_pool_through(monkeypatch, trip):
    monkeypatch.delenv("GOOGLE_PLACES_API_KEY", raising=False)
    assert pv.verify_pool([GARDEN, CAFE], trip) == [GARDEN, CAFE]


# ── Relevance floor and activity synonyms (osm_pool) ─────────────────────────

def _place(i, category, tags):
    return {"id": f"p{i}", "name": f"Place {i}", "category": category, "tags": tags}


def test_relevance_floor_drops_unrelated_filler():
    profile = TripProfile(destination="Amsterdam", dates="3 days", activity_type="museums")
    museums = [_place(i, "museum", ["museum"]) for i in range(osm_pool.MIN_POOL)]
    bars = [_place(100 + i, "bar", ["bar"]) for i in range(30)]
    pool = osm_pool._trim_pool(museums + bars, profile, osm_pool.POOL_CAP)
    assert {p["category"] for p in pool} == {"museum"}


def test_relevance_floor_keeps_filler_when_too_few_relevant():
    profile = TripProfile(destination="Amsterdam", dates="3 days", activity_type="museums")
    museums = [_place(i, "museum", ["museum"]) for i in range(3)]
    bars = [_place(100 + i, "bar", ["bar"]) for i in range(30)]
    pool = osm_pool._trim_pool(museums + bars, profile, osm_pool.POOL_CAP)
    assert len(pool) == 3 + 16  # every museum, bars up to the per-type cap


def test_type_cap_limits_one_type_to_forty_percent():
    profile = TripProfile(destination="Amsterdam", dates="3 days", activity_type="hiking, animals")
    zoos = [_place(i, "attraction", ["attraction", "zoo"]) | {"osm_type": "zoo"} for i in range(30)]
    parks = [_place(100 + i, "outdoor", ["outdoor", "park"]) | {"osm_type": "park"} for i in range(30)]
    pool = osm_pool._trim_pool(zoos + parks, profile, osm_pool.POOL_CAP, types=["zoo", "park"])
    assert len(pool) == 32
    assert sum(p["osm_type"] == "zoo" for p in pool) == 16
    assert sum(p["osm_type"] == "park" for p in pool) == 16


def test_type_cap_gives_way_to_keep_min_pool():
    profile = TripProfile(destination="Amsterdam", dates="3 days")
    zoos = [_place(i, "attraction", ["attraction", "zoo"]) | {"osm_type": "zoo"} for i in range(30)]
    pool = osm_pool._trim_pool(zoos, profile, cap=20)  # cap per type: 8
    assert len(pool) == osm_pool.MIN_POOL


def test_rate_limit_is_retried(fake_google, monkeypatch, trip):
    fake_google({})
    replies = iter([429, 429, 200])
    sleeps: list[float] = []

    def post(url, headers, json, timeout):
        code = next(replies)
        return type("Resp", (), {
            "status_code": code,
            "text": "Too many requests",
            "raise_for_status": lambda self: None,
            "json": lambda self: {"places": [google("Oranjehof", 52.3601, 4.8851)]},
        })()
    monkeypatch.setattr(pv.httpx, "post", post)
    monkeypatch.setattr(pv.time, "sleep", sleeps.append)
    assert pv.verify_pool([GARDEN], trip) == [GARDEN]
    assert sleeps == [1, 2]


def test_daily_quota_pauses_lookups_but_uses_the_cache(fake_google, monkeypatch, trip):
    queries = fake_google({"Oranjehof": []})
    pv.verify_pool([GARDEN], trip)  # cached: Google has no listing
    assert len(queries) == 1

    calls: list[str] = []

    def over_quota(url, headers, json, timeout):
        calls.append(json["textQuery"])
        return type("Resp", (), {
            "status_code": 429,
            "text": "Quota exceeded for limit 'SearchTextRequest per day'",
            "json": lambda self: {"error": {"message": "Quota exceeded per day"}},
            "raise_for_status": lambda self: None,
        })()
    monkeypatch.setattr(pv.httpx, "post", over_quota)
    monkeypatch.setattr(pv, "_paused_until", 0.0)
    monkeypatch.setattr(pv, "WORKERS", 1)
    monkeypatch.setattr(pv.time, "sleep", lambda s: pytest.fail("no retry on a daily quota"))
    other = {"id": "osm_n9", "name": "Hortus", "lat": 52.3667, "lon": 4.9081}

    # The cached garden is still dropped; the new places are kept unverified, one call only.
    assert pv.verify_pool([GARDEN, CAFE, other], trip) == [CAFE, other]
    assert len(calls) == 1
