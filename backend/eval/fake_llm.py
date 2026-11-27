"""
Offline stand-in for the OpenAI-compatible client, used by `run_eval --fake`.

Install with llm_client.set_client(FakeLLM(seed=...)). It recognises the four
prompt types from the user message and returns plausible replies:

  interpreter   free text in      -> TripProfile JSON from keyword heuristics
  typicality    VS candidates     -> {"scores": {key: p}} = latent typicality + noise
  picker        RS candidates + k -> {"picks": [...]}, weighted towards typical places
  curator       baseline + level  -> ["c3", ...], weighted by the novelty level

Each place has a stable latent typicality derived from its name, so VS scores,
repeated-sampling pick frequencies and the baseline's picks all correlate with
it (non-degenerate, positive calibration). A seeded RNG adds noise. With
probability `invalid_rate` a reply is broken (bad JSON or a schema violation),
which exercises chat_json's retry and the C1 / failure paths.

The numbers it produces say nothing about any real model.
"""
import json
import random
import re
import threading
from types import SimpleNamespace
from typing import Any

from app.services.llm_client import extract_json

_BROKEN_REPLIES = (
    'Sure! Here is the JSON you asked for: {"scores": {"c1": 0.4,',
    "I would recommend c1 and c3, they are both lovely.",
    '```json\n{"picks": ["c1", "c2"\n```',
    "{'destination': 'somewhere'}",
    "",
)

_KNOWN_CITIES = (
    "Amsterdam", "Lisbon", "Copenhagen", "Tokyo", "Berlin", "Paris", "Rome", "Barcelona",
    "London", "Prague", "Kraków", "Krakow", "Vienna", "Santorini", "Edinburgh", "Porto",
    "Madrid", "Brussels", "Dublin", "Athens", "Budapest", "New York",
)
_MONTHS = (
    "january", "february", "march", "april", "may", "june", "july", "august",
    "september", "october", "november", "december",
)
_ACTIVITIES = (  # (keyword in text, label), first match wins
    ("street art", "street art"), ("street food", "street food"), ("museum", "museums"),
    ("wine", "wine tasting"), ("comedy", "comedy"), ("classical music", "classical music"),
    ("history", "history"), ("beach", "beaches"), ("park", "parks"), ("boat", "boat tours"),
    ("food", "food"), ("tapas", "food"), ("bar", "bars"), ("nightlife", "nightlife"),
)
_STYLES = ("relaxed", "chill", "adventurous", "luxury", "quirky", "budget", "cheap")
_COMPANIONS = (  # checked in this order
    ("group", ("friends", "group", "bachelor", "stag")),
    ("family", ("kids", "children", "family", "parents")),
    ("couple", ("girlfriend", "boyfriend", "partner", "husband", "wife", "honeymoon")),
    ("solo", ("solo", "alone", "by myself")),
)
_WISHES = (
    ("touristy", "nothing too touristy"), ("walking", "not too much walking"),
    ("bachelor", "bachelor party"), ("honeymoon", "honeymoon"),
)


def _clip(x: float) -> float:
    return min(1.0, max(0.0, x))


class FakeLLM:
    def __init__(self, seed: int = 0, invalid_rate: float = 0.08, noise_sd: float = 0.1):
        self.rng = random.Random(seed)
        self.invalid_rate = invalid_rate
        self.noise_sd = noise_sd
        self.calls = 0
        self.invalid_replies = 0
        self._latent: dict[str, float] = {}
        self._lock = threading.Lock()  # repeated sampling calls from worker threads
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def stats(self) -> dict[str, Any]:
        return {"calls": self.calls, "invalid_replies": self.invalid_replies, "invalid_rate": self.invalid_rate}

    # ── client interface ──────────────────────────────────────────────────

    def _create(self, *, messages: list[dict], **_: Any) -> SimpleNamespace:
        with self._lock:
            self.calls += 1
            content = self._reply(messages)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))])

    def _reply(self, messages: list[dict]) -> str:
        user = messages[1]["content"]  # the original request; retries append after it
        kind, payload = self._classify(user)
        if self.rng.random() < self.invalid_rate:
            self.invalid_replies += 1
            return self._invalid(kind, payload)
        if kind == "interpreter":
            return json.dumps(self._interpret(user))
        if kind == "typicality":
            return json.dumps(self._typicality(payload))
        if kind == "picker":
            return json.dumps({"picks": self._weighted_sample(payload["candidates"], payload["k"], "key")})
        return json.dumps(self._curator(payload))

    @staticmethod
    def _classify(user: str) -> tuple[str, Any]:
        try:
            payload = extract_json(user)
        except Exception:
            payload = None
        if isinstance(payload, dict) and isinstance(payload.get("candidates"), list):
            if "novelty_level" in payload:
                return "curator", payload
            if "k" in payload:
                return "picker", payload
            return "typicality", payload
        return "interpreter", None

    # ── replies ───────────────────────────────────────────────────────────

    def latent(self, name: str) -> float:
        """Stable 'true' typicality of a place, independent of the run seed."""
        if name not in self._latent:
            self._latent[name] = random.Random(f"typicality:{name}").betavariate(1.3, 1.3)
        return self._latent[name]

    def _typicality(self, payload: dict) -> dict:
        return {"scores": {
            c["key"]: round(_clip(self.latent(c["name"]) + self.rng.gauss(0, self.noise_sd)), 2)
            for c in payload["candidates"]
        }}

    def _weighted_sample(self, candidates: list[dict], k: int, key_field: str, level: str | None = None) -> list[str]:
        """k distinct keys without replacement (Efraimidis-Spirakis), weighted by latent typicality."""
        def weight(c: dict) -> float:
            t = self.latent(c["name"])
            if level == "high":
                return 0.05 + (1 - t) ** 2
            if level == "medium":
                return 0.05 + 1 - abs(t - 0.5)
            return 0.05 + t ** 2  # picker and "low"
        keyed = sorted(candidates, key=lambda c: self.rng.random() ** (1 / weight(c)), reverse=True)
        return [c[key_field] for c in keyed[:k]]

    def _curator(self, payload: dict) -> list[str]:
        return self._weighted_sample(payload["candidates"], payload["count"], "id", payload["novelty_level"])

    @staticmethod
    def _interpret(text: str) -> dict:
        text = text.replace("/no_think", "").strip()
        low = text.lower()

        destination = next((c for c in _KNOWN_CITIES if c.lower() in low), None)
        if destination is None:
            m = re.search(r"\b(?:in|to|visit)\s+([A-Z][^\s,.!?]+)", text)
            destination = m.group(1) if m else "Unknown"

        parts = []
        m = re.search(r"\b(\d+|one|two|three|four|five|six|seven|a)\s+(days?|nights?|weeks?)\b", low)
        if m:
            parts.append(f"{m.group(1)} {m.group(2)}")
        else:
            parts += [w for w in ("weekend", "tomorrow", "saturday", "christmas", "next month") if w in low][:1]
        month = next((mo for mo in _MONTHS if re.search(rf"\b{mo}\b", low)), None)
        if month:
            parts.append(f"in {month.capitalize()}")
        dates = " ".join(parts) or "not specified"

        budget = None
        m = re.search(r"[€£$]\s*(\d+(?:\.\d+)?)", text) or re.search(
            r"(\d+(?:\.\d+)?)\s*(?:euros?|eur\b|pounds?|per person)", low)
        if m:
            budget = float(m.group(1))
        m = re.search(r"(\d+(?:\.\d+)?)\s*km\b", low)
        distance = float(m.group(1)) if m else None

        companion = next((label for label, words in _COMPANIONS if any(w in low for w in words)), None)
        time_of_day = [t for t, words in (
            ("morning", ("morning",)), ("afternoon", ("afternoon",)), ("evening", ("evening", "night", "sunset")),
        ) if any(w in low for w in words)]
        indoor_outdoor = [v for v in ("indoor", "outdoor") if v in low]

        return {
            "destination": destination,
            "dates": dates,
            "budget_per_day": budget,
            "distance_km": distance,
            "activity_type": next((label for kw, label in _ACTIVITIES if kw in low), None),
            "travel_style": next((s for s in _STYLES if s in low), None),
            "extra_wishes": next((wish for kw, wish in _WISHES if kw in low), None),
            "companion_type": companion,
            "indoor_outdoor": indoor_outdoor,
            "time_of_day": time_of_day,
        }

    def _invalid(self, kind: str, payload: Any) -> str:
        """Half unparseable text, half parseable JSON that breaks the caller's schema."""
        if self.rng.random() < 0.5:
            return self.rng.choice(_BROKEN_REPLIES)
        if kind == "interpreter":
            return json.dumps({"destination": "Paris", "dates": "", "companion_type": "with friends"})
        keys = [c.get("key") or c.get("id") for c in payload["candidates"]]
        if kind == "typicality":  # too few keys scored
            return json.dumps({"scores": {k: 0.5 for k in keys[: len(keys) // 2]}})
        if kind == "picker":
            return json.dumps({"picks": keys[: max(0, payload["k"] - 1)] + ["c999"]})
        return json.dumps(keys[: payload["count"]] + ["c999"])


def fake_embed(texts: list[str], dim: int = 64) -> list[list[float]]:
    """Offline stand-in for an embedding model: a hashed bag of words (deterministic)."""
    import hashlib
    import re

    vectors = []
    for text in texts:
        vector = [0.0] * dim
        for word in re.findall(r"[a-z0-9]+", text.lower()):
            vector[int(hashlib.md5(word.encode()).hexdigest(), 16) % dim] += 1.0
        if not any(vector):
            vector[0] = 1.0
        vectors.append(vector)
    return vectors
