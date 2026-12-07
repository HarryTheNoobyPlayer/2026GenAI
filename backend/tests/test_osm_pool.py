"""OSM place normalisation: card text built from real Nominatim fields (no network)."""
from app.services.data import osm_pool

STATUE = {
    "place_id": 1, "name": "Belle", "type": "artwork", "lat": "52.37", "lon": "4.89",
    "address": {"road": "Oudekerksplein", "quarter": "Burgwallen-Oude Zijde", "suburb": "Centrum", "city": "Amsterdam"},
    "extratags": {"artist_name": "Els Rijerse", "artwork_type": "statue", "start_date": "2007",
                  "inscription": "Respect sex workers all over the world.", "wheelchair": "yes"},
}
RESTAURANT = {
    "place_id": 2, "name": "Restaurant 40", "type": "restaurant", "lat": "52.37", "lon": "4.89",
    "address": {"road": "Warmoesstraat", "house_number": "40", "quarter": "Burgwallen-Oude Zijde",
                "suburb": "Centrum", "city": "Amsterdam"},
    "extratags": {"opening_hours": "Th-Sa 18:00-00:00", "cuisine": "italian;pizza", "website": "https://example.org"},
}
BARE = {"place_id": 3, "name": "Grizzly", "type": "arts_centre", "lat": "52.37", "lon": "4.89", "address": {}, "extratags": None}


def test_artwork_description_uses_artist_area_year_and_inscription():
    place = osm_pool._to_place(STATUE, "artwork", "Amsterdam")
    assert place["description"] == (
        'Statue by Els Rijerse in Burgwallen-Oude Zijde (2007). '
        'Inscription: "Respect sex workers all over the world."'
    )
    assert place["tags"] == ["street art", "statue", "wheelchair accessible"]
    assert place["address"] == "Oudekerksplein, Centrum, Amsterdam"


def test_restaurant_description_uses_cuisine_and_opening_hours():
    place = osm_pool._to_place(RESTAURANT, "restaurant", "Amsterdam")
    assert place["description"] == "Italian, pizza restaurant in Burgwallen-Oude Zijde. Open Th-Sa 18:00-00:00."
    assert place["tags"] == ["food", "restaurant", "italian", "pizza"]
    assert place["address"] == "Warmoesstraat 40, Centrum, Amsterdam"
    assert place["opening_hours"] == "Th-Sa 18:00-00:00"


def test_bare_place_falls_back_to_readable_label_and_destination():
    place = osm_pool._to_place(BARE, "arts_centre", "Amsterdam")
    assert place["description"] == "Arts centre in Amsterdam."
    assert "amenity" not in place["tags"]


def test_failed_fetch_is_not_cached(tmp_path, monkeypatch):
    monkeypatch.setattr(osm_pool, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(osm_pool, "_nominatim", lambda params: [])
    monkeypatch.setattr(osm_pool, "_mem_cache", {})
    assert osm_pool._fetch_places("Nowhere") == []
    assert osm_pool._load_cache("Nowhere") is None
    assert not list(tmp_path.iterdir())


def test_rate_limit_stops_fetch_after_first_request(tmp_path, monkeypatch):
    calls = []

    class Resp:
        status_code = 629

    def fake_get(*args, **kwargs):
        calls.append(kwargs["params"]["q"])
        return Resp()

    monkeypatch.setattr(osm_pool, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(osm_pool, "_mem_cache", {})
    monkeypatch.setattr(osm_pool.time, "sleep", lambda s: None)
    monkeypatch.setattr(osm_pool.httpx, "get", fake_get)
    assert osm_pool._fetch_places("Amsterdam") == []
    assert calls == ["Amsterdam"]  # gave up at once, no retries, no category searches


# ── Activity-type filter ─────────────────────────────────────────────────────

def _p(pid, category, *tags):
    return {"id": pid, "name": pid, "category": category, "tags": [category, *tags]}


PLACES = [
    _p("rijks", "museum", "museum"), _p("foam", "museum", "gallery"),
    _p("dapper", "market", "marketplace"), _p("pizza", "food", "restaurant", "italian"),
    _p("mural", "street art", "mural"), _p("pub", "bar", "pub"), _p("vondel", "outdoor", "park"),
    _p("paradiso", "cultural", "arts centre"),
]


def _filtered(activity, types=None):
    from app.models.schemas import TripProfile
    profile = TripProfile(destination="Amsterdam", dates="3 days", activity_type=activity)
    return {p["id"] for p in osm_pool._apply_filters(PLACES, profile, types)}


def test_activity_filter_handles_plurals():
    # "museums" is the interpreter prompt's own example; it used to match nothing and be ignored.
    assert _filtered("museums") == {"rijks", "foam"}
    assert _filtered("Museum") == {"rijks", "foam"}
    assert _filtered("galleries") == {"foam"}
    assert _filtered("markets") == {"dapper"}


def test_activity_filter_phrase_and_words():
    assert _filtered("street art") == {"mural"}                 # whole phrase wins over its words
    assert _filtered("museums and food") == {"rijks", "foam", "pizza"}
    assert _filtered("restaurants") == {"pizza"}
    assert _filtered("italian") == {"pizza"}
    assert _filtered("underwater basket weaving") == {p["id"] for p in PLACES}  # no match: filter skipped


def test_activity_filter_adds_places_of_the_fitting_types():
    # Types come from activity_types (an LLM lookup); here they are given directly.
    assert _filtered("nightlife", ["bar", "pub", "nightclub"]) == {"pub"}
    assert _filtered("nature", ["park", "garden", "nature_reserve"]) == {"vondel"}
    assert _filtered("street art", ["artwork", "arts_centre"]) == {"mural", "paradiso"}
    # Without types (lookup failed) only the words match.
    assert _filtered("nightlife") == {p["id"] for p in PLACES}


def test_fits_types_uses_the_osm_type_when_there_is_one():
    farm = {"id": "f", "name": "Kinderboerderij", "category": "attraction", "tags": ["attraction", "zoo"],
            "osm_type": "zoo"}
    assert osm_pool._fits_types(farm, ["zoo", "park"])
    assert not osm_pool._fits_types(farm, ["attraction"])  # its type is zoo, not attraction


def test_relevance_prefers_activity_matches():
    from app.models.schemas import TripProfile
    profile = TripProfile(destination="Amsterdam", dates="3 days", activity_type="museums")
    scores = {p["id"]: osm_pool._relevance_score(p, profile) for p in PLACES}
    assert scores["rijks"] == scores["foam"] > scores["dapper"] == 0.0
