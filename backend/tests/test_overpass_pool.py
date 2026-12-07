"""Overpass data source (no network: httpx is faked)."""
import random

import pytest

from app.models.schemas import TripProfile
from app.services.data import overpass_pool as ov

CENTRE = (52.3731, 4.8925)

ELEMENTS = [
    {"type": "node", "id": 1, "lat": 52.3735, "lon": 4.8930,
     "tags": {"name": "Belle", "tourism": "artwork", "artwork_type": "statue", "artist_name": "Els Rijerse"}},
    {"type": "way", "id": 2, "center": {"lat": 52.3600, "lon": 4.8852},
     "tags": {"name": "Rijksmuseum", "tourism": "museum", "wikidata": "Q190804", "addr:street": "Museumstraat"}},
    {"type": "node", "id": 3, "lat": 52.40, "lon": 4.90,  # ~3 km north
     "tags": {"name": "Café Noord", "amenity": "cafe"}},
    {"type": "node", "id": 4, "lat": 52.37, "lon": 4.89,  # hotel that also has a restaurant
     "tags": {"name": "Hotel Bistro", "tourism": "hotel", "amenity": "restaurant", "cuisine": "french"}},
    {"type": "node", "id": 5, "lat": 52.37, "lon": 4.89, "tags": {"tourism": "museum"}},  # unnamed
    {"type": "node", "id": 6, "lat": 52.37, "lon": 4.89, "tags": {"name": "Shop", "shop": "bakery"}},  # unwanted
]


@pytest.fixture
def offline(tmp_path, monkeypatch):
    """Fake geocoder + Overpass; records Overpass calls."""
    calls = []

    class Resp:
        def __init__(self, payload, status=200):
            self.payload, self.status_code = payload, status

        def raise_for_status(self):
            if self.status_code >= 400:
                raise RuntimeError(f"HTTP {self.status_code}")

        def json(self):
            return self.payload

    def fake_get(url, **kwargs):  # Photon
        return Resp({"features": [{"geometry": {"coordinates": [CENTRE[1], CENTRE[0]]}}]})

    def fake_post(url, **kwargs):
        calls.append(url)
        if url == "https://down.example":
            return Resp({}, status=504)
        return Resp({"elements": ELEMENTS})

    monkeypatch.setattr(ov, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(ov, "_mem_cache", {})
    monkeypatch.setattr(ov, "OVERPASS_URLS", ["https://down.example", "https://up.example"])
    monkeypatch.setattr(ov.httpx, "get", fake_get)
    monkeypatch.setattr(ov.httpx, "post", fake_post)
    return calls


def test_query_has_bbox_and_every_wanted_type():
    q = ov._query(ov._bbox(*CENTRE, 6))
    assert q.startswith("[out:json]") and "[bbox:" in q and q.endswith("out center tags qt;")
    for values in ov.WANTED.values():
        assert all(v in q for v in values)


def test_elements_are_normalised(offline):
    data = ov._fetch("Amsterdam")
    by_name = {p["name"]: p for p in data["places"]}
    assert set(by_name) == {"Belle", "Rijksmuseum", "Café Noord", "Hotel Bistro"}  # unnamed + shop dropped
    assert by_name["Belle"]["description"] == "Statue by Els Rijerse in Amsterdam."
    assert by_name["Rijksmuseum"]["id"] == "osm_w2" and by_name["Rijksmuseum"]["notable"] is True
    assert by_name["Rijksmuseum"]["description"] == "Museum on Museumstraat."
    assert by_name["Hotel Bistro"]["category"] == "food"  # wanted amenity wins over unwanted tourism=hotel
    assert 2.5 < by_name["Café Noord"]["distance_km"] < 3.5


def test_endpoint_fallback_and_cache(offline):
    ov._fetch("Amsterdam")
    assert offline == ["https://down.example", "https://up.example"]
    ov._mem_cache.clear()
    ov._fetch("amsterdam ")  # same city, different spelling: served from the disk cache
    assert len(offline) == 2


def test_distance_filter_is_strict(offline):
    pool = ov.get_candidate_pool(TripProfile(destination="Amsterdam", dates="2 days", distance_km=1.0))
    assert {p["name"] for p in pool} == {"Belle", "Hotel Bistro"}


def test_failed_fetch_falls_back_to_mock(offline, monkeypatch):
    monkeypatch.setattr(ov, "OVERPASS_URLS", ["https://down.example"])
    pool = ov.get_candidate_pool(TripProfile(destination="Amsterdam", dates="2 days"))
    assert all(p["id"].startswith("p0") for p in pool)  # mock ids
    assert not list(ov.CACHE_DIR.iterdir())  # nothing cached


def test_cap_per_type_mixes_notable_and_other():
    places = [{"id": f"r{i}", "osm_type": "restaurant", "category": "food", "notable": i < 3} for i in range(50)]
    places += [{"id": f"z{i}", "osm_type": "zoo", "category": "attraction", "notable": False} for i in range(2)]
    out = ov._cap_per_type(places, cap=10, rng=random.Random(0))
    restaurants = [p for p in out if p["osm_type"] == "restaurant"]
    assert len(restaurants) == 10 and sum(p["notable"] for p in restaurants) == 3
    assert sum(p["notable"] for p in restaurants[:5]) == 3  # the notable ones come early, mixed with others
    assert {"z0", "z1"} <= {p["id"] for p in out[:4]}  # round-robin: small types aren't buried


def test_cap_per_type_puts_the_most_famous_first_in_three_tiers():
    museums = [{"id": f"m{i}", "osm_type": "museum", "category": "museum", "notable": True, "fame": i} for i in range(9)]
    museums += [{"id": f"x{i}", "osm_type": "museum", "category": "museum", "notable": False, "fame": 0} for i in range(20)]
    for seed in range(5):  # whatever the shuffle, the landmarks are always in
        out = ov._cap_per_type(list(museums), cap=9, rng=random.Random(seed))
        assert [p["id"] for p in out[0::3]] == ["m8", "m7", "m6"]           # top third, most famous first
        assert {p["id"] for p in out[1::3]} <= {f"m{i}" for i in range(6)}   # other notable places
        assert all(not p["notable"] for p in out[2::3])                      # places without a wiki link


def test_fame_defaults_to_osm_name_translations(offline, monkeypatch):
    elements = [dict(e) for e in ELEMENTS]
    elements[1] = {**elements[1], "tags": {**elements[1]["tags"], "name:en": "Rijksmuseum", "name:ja": "x", "name:ru": "y"}}

    class Resp:
        status_code = 200

        def raise_for_status(self):
            pass

        def json(self):
            return {"elements": elements}

    monkeypatch.setattr(ov.httpx, "post", lambda url, **kw: Resp())
    data = ov._fetch("Amsterdam")
    fame = {p["name"]: p["fame"] for p in data["places"]}
    assert data["fame_source"] == "osm" and data["version"] == ov.CACHE_VERSION
    assert fame == {"Belle": 0, "Rijksmuseum": 3, "Café Noord": 0, "Hotel Bistro": 0}


def test_fame_from_wikidata_when_a_contact_is_set(monkeypatch):
    asked = []

    class Resp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"entities": {"Q1": {"sitelinks": {"enwiki": {}, "nlwiki": {}, "dewiki": {}}},
                                 "Q2": {"sitelinks": {}}, "Q9": {"missing": ""}}}

    def fake_get(url, **kwargs):
        asked.append((kwargs["params"]["ids"], kwargs["headers"]["User-Agent"]))
        return Resp()

    monkeypatch.setattr(ov.httpx, "get", fake_get)
    places = [{"wikidata": "Q1", "name_langs": 1}, {"wikidata": "Q2;Q7", "name_langs": 9}, {"wikidata": None},
              {"wikidata": "not-an-id"}, {"wikidata": "Q9"}]

    assert ov._add_fame(places) == "osm" and asked == []          # no contact: Wikimedia is never called
    assert [p["fame"] for p in places] == [1, 9, 0, 0, 0]

    monkeypatch.setattr(ov, "WIKIDATA_CONTACT", "https://example.org/project")
    assert ov._add_fame(places) == "wikidata"
    assert [p["fame"] for p in places] == [3, 0, 0, 0, 0]
    (ids, agent), = asked
    assert ids == "Q1|Q2|Q9" and agent.endswith("(https://example.org/project)")

    def down(url, **kwargs):
        raise RuntimeError("wikidata down")

    monkeypatch.setattr(ov.httpx, "get", down)
    assert ov._add_fame(places) == "osm" and [p["fame"] for p in places] == [1, 9, 0, 0, 0]


def test_old_cache_is_refetched_and_kept_if_that_fails(offline, monkeypatch):
    import json as _json
    path = ov._cache_path("Amsterdam")
    old = {"centre": list(CENTRE), "radius_km": 6, "places": [
        {"id": "osm_old", "name": "Old", "category": "museum", "tags": ["museum"], "osm_type": "museum",
         "notable": False, "distance_km": 0.1}]}
    path.write_text(_json.dumps(old))

    monkeypatch.setattr(ov, "OVERPASS_URLS", ["https://down.example"])
    data = ov._fetch("Amsterdam")                      # refetch fails: the old places still serve
    assert [p["name"] for p in data["places"]] == ["Old"] and data["places"][0]["fame"] == 0

    monkeypatch.setattr(ov, "OVERPASS_URLS", ["https://up.example"])
    ov._mem_cache.clear()
    data = ov._fetch("Amsterdam")                      # refetch works: new format replaces it
    assert data["version"] == ov.CACHE_VERSION and "Old" not in {p["name"] for p in data["places"]}
    assert _json.loads(path.read_text())["version"] == ov.CACHE_VERSION


# ── English names ────────────────────────────────────────────────────────────

def _el(i, **tags):
    return {"type": "node", "id": 100 + i, "lat": 35.68, "lon": 139.76, "tags": {"tourism": "museum", **tags}}


def test_english_name_is_preferred_over_the_local_script():
    centre = (35.68, 139.76)
    cases = [
        ({"name": "東京国立博物館", "name:en": "Tokyo National Museum"}, "Tokyo National Museum", True),
        ({"name": "浅草寺", "int_name": "Sensō-ji"}, "Sensō-ji", True),
        ({"name": "根津美術館", "name:ja-Latn": "Nezu Bijutsukan"}, "Nezu Bijutsukan", True),
        ({"name": "天门山", "name:zh-Latn-pinyin": "Tiānmén Shān", "name:ru": "Тяньмэнь"}, "Tiānmén Shān", True),
        ({"name": "三鷹の森", "name:en": "ジブリ"}, "三鷹の森", False),     # a "name:en" that is not Latin is ignored
        ({"name": "江戸東京博物館"}, "江戸東京博物館", False),             # nothing readable: kept, flagged
        ({"name": "Café Müller"}, "Café Müller", True),
    ]
    for i, (tags, shown, latin) in enumerate(cases):
        place = ov._element_to_place(_el(i, **tags), "Tokyo", centre)
        assert (place["name"], place["latin_name"], place["local_name"]) == (shown, latin, tags["name"])


def test_card_text_drops_non_latin_details():
    place = ov._element_to_place(_el(1, **{
        "name": "国立西洋美術館", "name:en": "National Museum of Western Art",
        "addr:street": "上野公園", "addr:housenumber": "7-7", "addr:city": "台東区",
        "description": "西洋美術の美術館", "artist_name": "ル・コルビュジエ",
    }), "Tokyo", (35.68, 139.76))
    assert place["description"] == "Museum in Tokyo." and place["address"] == "Tokyo"

    english = ov._element_to_place(_el(2, **{
        "name": "根津美術館", "name:en": "Nezu Museum", "addr:street": "南青山", "addr:street:en": "Minami-Aoyama",
        "description": "日本の美術", "description:en": "Pre-modern Japanese and East Asian art.",
    }), "Tokyo", (35.68, 139.76))
    assert english["description"] == "Pre-modern Japanese and East Asian art."
    assert english["address"].startswith("Minami-Aoyama")


def test_pool_leaves_out_unreadable_names_when_enough_remain(monkeypatch):
    def place(i, latin):
        return {"id": f"p{i}", "name": f"Place {i}", "category": "museum", "tags": ["museum"],
                "osm_type": ("museum", "gallery", "park", "cafe")[i % 4],  # under the per-type cap
                "notable": False, "fame": 0, "distance_km": 1.0, "latin_name": latin}

    profile = TripProfile(destination="Tokyo", dates="3 days")
    many = [place(i, i < 20) for i in range(60)]
    monkeypatch.setattr(ov, "_fetch", lambda destination: {"places": many})
    assert all(p["latin_name"] for p in ov.get_candidate_pool(profile)) and len(ov.get_candidate_pool(profile)) == 20

    few = [place(i, i < 5) for i in range(30)]
    monkeypatch.setattr(ov, "_fetch", lambda destination: {"places": few})
    assert len(ov.get_candidate_pool(profile)) == 30  # too few readable names: nothing is dropped
