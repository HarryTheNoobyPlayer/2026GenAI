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
    assert [p["notable"] for p in restaurants[:6]] == [True, False] * 3  # alternating while notables last
    assert {"z0", "z1"} <= {p["id"] for p in out[:4]}  # round-robin: small types aren't buried
