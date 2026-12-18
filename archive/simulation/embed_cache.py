"""
Disk cache for embedding_distance, without touching the app.

The same embedding model returns the same vector for the same text, and most places
recur across ladder profiles (C3 and C4 pools are identical, C2 is shared by a city's
three themes). The Gemini free tier allows 1,000 embedded texts per day, so the
simulation embeds each text once and reuses the vector. Installed by replacing
embedding_distance.default_embedder, which novelty_scores() looks up at call time.
"""
import hashlib
import json
from pathlib import Path

import httpx

from simulation.throttle import DailyLimitReached


def install(cache_path: Path) -> dict:
    from app.services.novelty import embedding_distance as ed

    model = ed.GEMINI_MODEL if ed.EMBEDDING_PROVIDER == "gemini" else ed.EMBEDDING_MODEL
    original = ed.default_embedder
    cache: dict[str, list[float]] = (
        json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.exists() else {})
    stats = {"hits": 0, "misses": 0, "model": model}

    def key(text: str) -> str:
        return hashlib.sha1(f"{ed.EMBEDDING_PROVIDER}|{model}|{text}".encode("utf-8")).hexdigest()

    def cached_embedder(texts: list[str]) -> list[list[float]]:
        missing = list(dict.fromkeys(t for t in texts if key(t) not in cache))
        stats["hits"] += len(texts) - len(missing)
        stats["misses"] += len(missing)
        if missing:
            try:
                vectors = original(missing)
            except httpx.HTTPStatusError as exc:
                body = exc.response.text if exc.response is not None else ""
                if exc.response is not None and exc.response.status_code == 429 and "PerDay" in body:
                    raise DailyLimitReached(f"embedding requests per day ({model})") from exc
                raise
            for text, vector in zip(missing, vectors):
                cache[key(text)] = vector
            cache_path.write_text(json.dumps(cache), encoding="utf-8")
        return [cache[key(t)] for t in texts]

    ed.default_embedder = cached_embedder
    return stats
