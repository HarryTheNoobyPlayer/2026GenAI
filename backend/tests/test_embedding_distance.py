"""Embedding-distance novelty. No embedding model needed: the embedder is injected or patched."""
import pytest

from app.models.schemas import TripProfile
from app.services.novelty import embedding_distance as ed

POOL = [
    {"id": "a", "name": "Art museum", "category": "museum", "description": "paintings", "tags": ["art"]},
    {"id": "b", "name": "Modern art gallery", "category": "museum", "description": "", "tags": []},
    {"id": "c", "name": "Windmill brewery", "category": "bar", "description": "craft beer", "tags": ["beer"]},
]
VECTORS = {"a": [1.0, 0.0], "b": [0.8, 0.6], "c": [0.0, 2.0]}


def embedder(reference_vector=None):
    calls = []

    def embed(texts):
        calls.append(texts)
        vectors = [VECTORS[p["id"]] for p in POOL]
        return vectors + ([reference_vector] if len(texts) == len(POOL) + 1 else [])

    embed.calls = calls
    return embed


def test_distance_to_stated_preferences():
    profile = TripProfile(destination="Amsterdam", dates="3 days", activity_type="art", travel_style="slow")
    embed = embedder([3.0, 0.0])
    scores = ed.novelty_scores(profile, POOL, embed=embed)

    assert scores == pytest.approx({"a": 0.0, "b": 0.2, "c": 1.0})
    assert embed.calls[0][-1] == "art. slow"  # the preference text is embedded last
    assert embed.calls[0][0] == "Art museum. museum. paintings. art"
    assert ed.reference_used(profile) == "preferences"


def test_falls_back_to_pool_centroid_without_preferences():
    profile = TripProfile(destination="Amsterdam", dates="3 days")
    embed = embedder()
    scores = ed.novelty_scores(profile, POOL, embed=embed)

    assert len(embed.calls[0]) == len(POOL)  # nothing extra embedded
    assert all(0.0 <= s <= 1.0 for s in scores.values())
    assert scores["b"] < scores["a"] and scores["b"] < scores["c"]  # b sits between the other two
    assert ed.reference_used(profile) == "centroid"
    with pytest.raises(ValueError, match="no interests"):
        ed.novelty_scores(profile, POOL, embed=embed, reference="preferences")


def test_edge_cases():
    profile = TripProfile(destination="Amsterdam", dates="3 days", activity_type="art")
    assert ed.novelty_scores(profile, [], embed=embedder()) == {}
    assert ed.novelty_scores(profile, POOL, embed=embedder([-1.0, 0.0]))["a"] == 1.0  # clipped to [0, 1]
    with pytest.raises(ValueError, match="reference must be"):
        ed.novelty_scores(profile, POOL, embed=embedder(), reference="nearest")
    with pytest.raises(ValueError, match="expected 4 embeddings"):
        ed.novelty_scores(profile, POOL, embed=lambda texts: [[1.0, 0.0]])
    with pytest.raises(ValueError, match="all-zero"):
        ed.novelty_scores(profile, POOL, embed=lambda texts: [[0.0, 0.0]] * len(texts))


# ── Gemini backend ────────────────────────────────────────────────────────────

class FakeGeminiResponse:
    """Minimal stand-in for an httpx.Response from the Gemini batchEmbedContents endpoint."""
    def __init__(self, texts):
        import math
        # Return a unique unit vector per text so scores are deterministic.
        self._texts = texts

    def raise_for_status(self):
        pass

    def json(self):
        vectors = []
        for i, _ in enumerate(self._texts):
            # i-th standard basis vector padded to dim 4
            v = [1.0 if j == i % 4 else 0.0 for j in range(4)]
            vectors.append({"values": v})
        return {"embeddings": vectors}


def test_gemini_embedder_sends_batch_request(monkeypatch):
    """_gemini_embedder posts one request with all texts and returns one vector per text."""
    captured = {}

    def fake_post(url, json, headers, timeout):
        captured["url"] = url
        captured["n_requests"] = len(json["requests"])
        captured["first_text"] = json["requests"][0]["content"]["parts"][0]["text"]
        return FakeGeminiResponse(json["requests"])

    monkeypatch.setenv("EMBEDDING_API_KEY", "test-key")
    monkeypatch.setattr("httpx.post", fake_post)

    texts = ["place one", "place two", "place three"]
    vectors = ed._gemini_embedder(texts)

    assert captured["url"].endswith(":batchEmbedContents")
    assert captured["n_requests"] == 3
    assert captured["first_text"] == "place one"
    assert len(vectors) == 3
    assert len(vectors[0]) == 4  # dimension from FakeGeminiResponse


def test_gemini_embedder_raises_without_api_key(monkeypatch):
    monkeypatch.delenv("EMBEDDING_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with pytest.raises(ValueError, match="EMBEDDING_API_KEY"):
        ed._gemini_embedder(["any text"])


def test_curate_uses_gemini_backend_end_to_end(monkeypatch):
    """curate() with EMBEDDING_PROVIDER=gemini scores places and returns a banded list."""
    profile = TripProfile(destination="Amsterdam", dates="3 days", activity_type="art")

    # Patch _gemini_embedder to return controllable vectors without hitting the API.
    # Place "a" gets a vector close to the preference vector → low novelty.
    # Place "c" gets an orthogonal vector → high novelty.
    pref_vec  = [1.0, 0.0, 0.0, 0.0]
    place_vecs = {
        "a": [1.0, 0.0, 0.0, 0.0],   # identical to pref → distance ≈ 0 → low novelty
        "b": [0.6, 0.8, 0.0, 0.0],   # partial overlap → medium
        "c": [0.0, 0.0, 1.0, 0.0],   # orthogonal → high novelty
    }

    def fake_gemini(texts):
        # Last text is the preference string when profile has interests.
        vectors = [place_vecs[p["id"]] for p in POOL]
        if len(texts) == len(POOL) + 1:
            vectors.append(pref_vec)
        return vectors

    monkeypatch.setenv("EMBEDDING_PROVIDER", "gemini")
    monkeypatch.setattr(ed, "_gemini_embedder", fake_gemini)
    # Also patch default_embedder to route through our fake.
    monkeypatch.setattr(ed, "default_embedder", fake_gemini)

    places = ed.curate(profile, POOL, novelty_level="high", count=1)

    assert len(places) == 1
    assert places[0].id == "c"           # highest novelty score
    assert places[0].novelty_level == "high"
    assert places[0].novelty_score > 0.5


def test_curate_falls_back_to_centroid_on_error(monkeypatch):
    """If the primary scoring raises, curate() retries with centroid reference."""
    profile = TripProfile(destination="Amsterdam", dates="3 days", activity_type="art")
    call_count = {"n": 0}

    def flaky_embedder(texts):
        call_count["n"] += 1
        if call_count["n"] == 1:
            raise ConnectionError("embedding model unreachable")
        # On retry (centroid, no preference text appended) return valid vectors.
        return [VECTORS[p["id"]] for p in POOL]

    monkeypatch.setattr(ed, "default_embedder", flaky_embedder)

    places = ed.curate(profile, POOL, novelty_level="low", count=1)

    assert call_count["n"] == 2       # first attempt failed, second succeeded
    assert len(places) == 1
    assert places[0].novelty_level == "low"
