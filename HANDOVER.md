# Phase 3 Handover — Implementing a Novelty Algorithm

> **Status (November 2026).** Strategies 1 and 2 are implemented and registered
> (`verbalised_sampling`, `repeated_sampling`), with shared banding in `banding.py`.
> Strategy 3 (embedding distance) exists as an **eval-only** signal
> (`python -m eval.run_eval --suite calibration --embedding`), not as a live strategy,
> because it measures a different construct. Strategies 4 and 5 are deliberately not
> built: the novelty–appeal trade-off is the thing the study measures (analyse it post
> hoc from the ratings), and a bandit would break the balanced measurement mix.
>
> The measurement-phase deck is in place: `POST /cards` defaults to
> `novelty_level: "mixed"` (even low/medium/high split, shuffled), the UI no longer lets
> the user pick or see a level, and every shown card gets an appeal / surprise /
> already-knew rating. The provider switch below is now `LLM_PROVIDER` in `.env`
> (`groq | ollama | opencode-go`); no code change is needed.

This document is for the developer taking over Phase 3. It explains exactly where to plug in a real novelty strategy to replace the current LLM placeholder, what the interface contract is, and what the research design expects.

---

## Context

The app currently curates place recommendations using a Groq LLM call that picks places from a pool based on a natural-language description of novelty ("low = popular, high = unusual"). This is a placeholder. The research question requires a **measurable** novelty signal — something we can correlate against user surprise ratings to validate that our system is actually delivering what it claims.

The pipeline is already modular. You do not need to touch routes, schemas, or the frontend. You only need to:

1. Write a new file in `backend/app/services/novelty/`
2. Register it in `backend/app/services/novelty/__init__.py`
3. Set `NOVELTY_STRATEGY=your_strategy` in `.env`

---

## The Interface Contract

Your strategy must expose a single function with this exact signature:

```python
from app.models.schemas import TripProfile, Place

def curate(
    profile: TripProfile,
    pool: list[dict],
    novelty_level: str,       # "low" | "medium" | "high"
    count: int,               # how many places to return
) -> list[Place]:
    ...
```

### Inputs

**`profile`** — the user's confirmed trip profile. Relevant fields:
```python
profile.destination       # str, e.g. "Singapore"
profile.dates             # str, e.g. "3 days"
profile.activity_type     # str | None
profile.travel_style      # str | None
profile.companion_type    # "solo" | "couple" | "family" | "group" | None
profile.indoor_outdoor    # list[str], e.g. ["indoor"] or ["indoor", "outdoor"]
profile.time_of_day       # list[str], e.g. ["morning", "evening"]
profile.extra_wishes      # str | None
```

**`pool`** — a list of up to 40 candidate place dicts, already filtered by hard constraints and relevance-ranked. Each dict has:
```python
{
    "id":          str,   # e.g. "nom_255902267"
    "name":        str,
    "category":    str,   # "museum" | "food" | "outdoor" | "bar" | "cultural" | "market" | "street art" | "attraction"
    "description": str,
    "address":     str,
    "tags":        list[str],
    "lat":         float | None,
    "lon":         float | None,
}
```

**`novelty_level`** — the system-assigned novelty band. This is the experimental variable. Your algorithm must respect it — do not let users influence it.

**`count`** — how many places to return (typically 10).

### Output

A list of `Place` objects. Import from `app.models.schemas`:

```python
from app.models.schemas import Place

Place(
    id=...,             # str, copy from pool dict
    name=...,           # str
    category=...,       # str
    description=...,    # str
    address=...,        # str
    novelty_level=...,  # must equal the novelty_level argument
    novelty_score=...,  # float 0.0–1.0 — your measured novelty signal
    tags=...,           # list[str]
    lat=...,            # float | None
    lon=...,            # float | None
)
```

**`novelty_score` is critical for the research.** It is logged to SQLite alongside every card shown and must reflect your algorithm's actual measurement, not a hardcoded constant. The B2 KPI (Spearman correlation between `novelty_score` and user surprise ratings) validates whether your strategy works.

---

## Registering Your Strategy

Open `backend/app/services/novelty/__init__.py` and add your strategy:

```python
def curate(profile, pool, novelty_level, count):
    if _STRATEGY == "llm":
        from app.services.novelty.llm_curator import curate as _curate
    elif _STRATEGY == "verbalised_sampling":
        from app.services.novelty.verbalised_sampling import curate as _curate
    elif _STRATEGY == "your_strategy":                        # ← add here
        from app.services.novelty.your_strategy import curate as _curate
    else:
        raise ValueError(f"Unknown NOVELTY_STRATEGY: {_STRATEGY!r}")
    return _curate(profile, pool, novelty_level, count)
```

Then set in `.env`:
```
NOVELTY_STRATEGY=your_strategy
```

---

## Planned Strategies (from the research design)

The research document proposes six strategies. They are ordered roughly from easiest to hardest to implement.

### 1. Verbalised Sampling (`verbalised_sampling.py`) — Recommended first

Ask the LLM to state how typical each candidate is on a 0–1 probability, then select places from the target typicality band.

**How:**
- Send the pool to the LLM with a prompt asking it to return `{id, typicality_probability}` for each place (1.0 = very typical tourist pick, 0.0 = very unusual)
- Band mapping: low novelty → typicality 0.6–1.0, medium → 0.3–0.6, high → 0.0–0.3
- `novelty_score = 1 - typicality_probability`

**Strength:** One LLM call per batch; gives a direct novelty dial.

**Risk:** Small models may be poorly calibrated. Test on 10–20 requests before the study. The `C3. Variety of picks` KPI (unique places ÷ total picks over 20 runs) can validate it.

**Switching to Ollama:** Change `LLM_MODEL` in `.env` to your local Ollama endpoint. The shared `llm_client.py` handles the client; `LLM_EXTRA_KWARGS` already suppresses Qwen thinking mode. See `services/llm_client.py`.

---

### 2. Repeated Sampling (`repeated_sampling.py`)

Run the plain LLM curator prompt N times (e.g. 20 runs, temperature > 0) and count how often each place is picked. Rarely picked places are novel.

**How:**
- Run `curate()` from `llm_curator.py` 20 times with `temperature=0.9`
- Count pick frequency per place across runs
- `novelty_score = 1 - (pick_count / N)`
- Select from the target novelty band

**Strength:** Empirical measure of the model's habits; validates verbalised sampling calibration.

**Risk:** 20× LLM calls per request — slow and expensive on Groq. Run offline as a pre-computation step, cache results to SQLite, then use them at request time.

---

### 3. Embedding Distance (`embedding_distance.py`)

Embed places and the user's stated preferences; select places at a target distance band from the preference centroid.

**How:**
- Use `nomic-embed-text` via Ollama or `sentence-transformers` locally
- Embed each place's `name + category + description + tags`
- Embed the user's `activity_type + travel_style + extra_wishes`
- Compute cosine distance between each place and the preference vector
- Band mapping: low novelty → closest places, high → farthest
- `novelty_score = cosine_distance`

**Strength:** Objective, personal to each user, automatic per card. No LLM call needed for curation.

**Risk:** Needs an embedding model. Distance in semantic space ≠ felt surprise. Install `sentence-transformers` and add to `requirements.txt`.

---

### 4. Pareto Frontier (`pareto_frontier.py`)

Score each candidate on novelty AND predicted appeal; keep only Pareto-optimal candidates and recommend along the frontier.

**How:**
- Requires novelty scores from one of the above strategies
- Requires appeal prediction — either from verbalised sampling (ask LLM for appeal score too) or from prior swipe data
- Filter to Pareto-optimal set: no other place beats this one on both novelty and appeal
- Sample from the frontier at the target novelty position

**Strength:** Directly matches the research question (novelty–appeal trade-off); makes it plottable.

**Note:** This selects from scores produced by another strategy. It is a wrapper, not a standalone.

---

### 5. Adaptive Bandit (`adaptive_bandit.py`)

A Thompson-sampling bandit treats each novelty band as an arm. After enough swipes, it adjusts the mix of novelty levels shown based on the user's keep/skip behaviour.

**How:**
- Maintain `alpha[band]` and `beta[band]` per user (stored in SQLite)
- Keep swipe → `alpha[band] += 1`, skip → `beta[band] += 1`
- At each round, sample from Beta(alpha, beta) for each band; show more cards from the band with the highest sample
- `novelty_score` comes from whichever base strategy is active

**Important:** Use this in the **adaptive phase** of the study only, not the measurement phase. During measurement you need a fixed balanced mix to get a clean novelty–appeal curve. The measurement phase should use a fixed 33/33/33 split across novelty bands.

---

## Switching from Groq to Ollama

When ready to use a local Qwen model:

1. Install Ollama and pull the model: `ollama pull qwen3:4b`
2. Ollama exposes an OpenAI-compatible endpoint at `http://localhost:11434/v1`
3. In `.env`:
   ```
   GROQ_API_KEY=ollama          # dummy value, not used
   LLM_MODEL=qwen3:4b
   ```
4. In `backend/app/services/llm_client.py`, change `get_client()` to point at the Ollama base URL:
   ```python
   from groq import Groq
   _client = Groq(
       api_key="ollama",
       base_url="http://localhost:11434/v1",
   )
   ```
5. Update `LLM_EXTRA_KWARGS` if needed — Qwen 3 via Ollama may not support `reasoning_effort`.

**Week 1 test** (from the research design): Before building the full study, run 10–20 realistic requests through the interpreter on both a 1.7B and 4B model. Check `B3. Interpreter accuracy` (correct fields ÷ total fields on labelled requests). If accuracy is below ~85%, stick with the 4B model or the Groq API.

---

## SQLite Schema Reference

All data is in `backend/swipe.db`. Relevant tables:

```sql
sessions  (session_id, profile_json, created_at)
cards     (session_id, place_id, name, novelty_level, novelty_score, shown_at)
swipes    (session_id, place_id, direction, novelty_level, swiped_at)
ratings   (session_id, place_id, novelty_level, appeal, surprise, already_knew, rated_at)
```

To compute the B2 KPI (novelty validity check):
```python
import sqlite3
from scipy.stats import spearmanr

conn = sqlite3.connect("swipe.db")
rows = conn.execute("""
    SELECT c.novelty_score, r.surprise
    FROM cards c JOIN ratings r
      ON c.session_id = r.session_id AND c.place_id = r.place_id
""").fetchall()
scores, surprises = zip(*rows)
corr, p = spearmanr(scores, surprises)
# Target: clearly positive correlation
```

---

## Checklist Before the Study

- [ ] `C1. Valid outputs` ≥ 95% first-try success rate (check interpreter + curator separately)
- [ ] `C2. Waiting time` 95th percentile ≤ 10 seconds
- [ ] `C3. Variety of picks` — run same request 20× and check unique places ÷ 200
- [ ] `B2. Novelty check` — verify `novelty_score` correlates positively with surprise in a pilot
- [ ] `B3. Interpreter accuracy` — label 10–20 requests and check field accuracy
- [ ] Google Places billing enabled (for `B1. Constraint compliance`)
- [x] Novelty level fixed at equal split (33/33/33) for measurement phase
