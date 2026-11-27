"""Embedding-distance novelty (eval-only signal). No embedding model needed: the embedder is injected."""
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
