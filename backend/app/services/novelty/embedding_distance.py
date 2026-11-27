"""
Embedding distance: a second, independent novelty signal (HANDOVER strategy 3).

Every candidate place is embedded and compared with a reference vector:

    novelty_score = cosine distance to the reference, clipped to [0, 1]

Reference (`reference=` argument):
  preferences  the traveller's stated interests (activity_type, travel_style,
               extra_wishes). Novelty then means "far from what they asked for".
  centroid     the mean of all candidate vectors. Novelty then means "unlike
               the rest of the pool". Used when the profile states no interests.
  auto         (default) preferences if the profile states any, else centroid.

This is NOT registered as a NOVELTY_STRATEGY. It measures a different thing
from verbalised / repeated sampling (semantic distance, not how typical a pick
is), so serving it live would add a second definition of novelty to the study.
The eval script uses it offline (--embedding) to see how far the signals agree.

No LLM call. Needs an embedding model behind an OpenAI-compatible endpoint:
  EMBEDDING_BASE_URL  default http://localhost:11434/v1 (Ollama)
  EMBEDDING_MODEL     default nomic-embed-text  (`ollama pull nomic-embed-text`)
  EMBEDDING_API_KEY   only for hosted endpoints
"""
import logging
import math
import os
from typing import Callable

from app.models.schemas import TripProfile

logger = logging.getLogger(__name__)

EMBEDDING_BASE_URL = os.environ.get("EMBEDDING_BASE_URL") or "http://localhost:11434/v1"
EMBEDDING_MODEL = os.environ.get("EMBEDDING_MODEL") or "nomic-embed-text"
REFERENCES = ("auto", "preferences", "centroid")

Embedder = Callable[[list[str]], list[list[float]]]

_client = None


def default_embedder(texts: list[str]) -> list[list[float]]:
    """Embed `texts` with EMBEDDING_MODEL; one vector per text, in order."""
    global _client
    if _client is None:
        from openai import OpenAI
        _client = OpenAI(
            api_key=os.environ.get("EMBEDDING_API_KEY") or "ollama",
            base_url=EMBEDDING_BASE_URL,
            timeout=float(os.environ.get("LLM_TIMEOUT", "120")),
        )
    response = _client.embeddings.create(model=EMBEDDING_MODEL, input=texts)
    return [item.embedding for item in sorted(response.data, key=lambda item: item.index)]


def place_text(place: dict) -> str:
    parts = [place.get("name", ""), place.get("category", ""), place.get("description", "")]
    parts.append(", ".join(place.get("tags") or []))
    return ". ".join(part.strip() for part in parts if part and part.strip())


def preference_text(profile: TripProfile) -> str | None:
    """The traveller's stated interests, or None if the profile states none."""
    parts = [profile.activity_type, profile.travel_style, profile.extra_wishes]
    text = ". ".join(part.strip() for part in parts if part and part.strip())
    return text or None


def _unit(vector: list[float]) -> list[float]:
    norm = math.sqrt(sum(x * x for x in vector))
    if norm == 0.0:
        raise ValueError("embedding model returned an all-zero vector")
    return [x / norm for x in vector]


def _centroid(vectors: list[list[float]]) -> list[float]:
    return [sum(column) / len(vectors) for column in zip(*vectors)]


def novelty_scores(
    profile: TripProfile,
    pool: list[dict],
    *,
    embed: Embedder | None = None,
    reference: str = "auto",
) -> dict[str, float]:
    """
    Return {pool place id: novelty in [0, 1]} = cosine distance to the reference.

    reference: see the module docstring. "preferences" raises ValueError when the
    profile states no interests. embed: override the embedding call (tests, eval).
    """
    if reference not in REFERENCES:
        raise ValueError(f"reference must be one of {REFERENCES}, got {reference!r}")
    places = list({p["id"]: p for p in pool}.values())
    if not places:
        return {}

    wanted = preference_text(profile)
    if reference == "preferences" and wanted is None:
        raise ValueError("the profile states no interests; use reference='centroid'")
    use_preferences = wanted is not None and reference != "centroid"

    texts = [place_text(p) for p in places] + ([wanted] if use_preferences else [])
    vectors = (embed or default_embedder)(texts)
    if len(vectors) != len(texts):
        raise ValueError(f"expected {len(texts)} embeddings, got {len(vectors)}")
    vectors = [_unit(list(v)) for v in vectors]

    if use_preferences:
        place_vectors, ref = vectors[:-1], vectors[-1]
    else:
        place_vectors = vectors
        ref = _unit(_centroid(place_vectors))

    scores = {
        p["id"]: min(1.0, max(0.0, 1.0 - sum(a * b for a, b in zip(vector, ref))))
        for p, vector in zip(places, place_vectors)
    }
    logger.info(
        "embedding_distance: %d places, reference=%s, min=%.3f max=%.3f",
        len(scores), "preferences" if use_preferences else "centroid",
        min(scores.values()), max(scores.values()),
    )
    return scores


def reference_used(profile: TripProfile, reference: str = "auto") -> str:
    """Which reference novelty_scores() uses for this profile."""
    if reference == "centroid" or preference_text(profile) is None:
        return "centroid"
    return "preferences"
