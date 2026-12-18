# Swipe to Discover

AI-powered travel discovery app focused on helping users find hidden gems and off-the-beaten-path places. Users enter a travel request; a pipeline interprets it, fetches real places from OpenStreetMap, and curates recommendations at varying novelty levels. Every swipe is logged as research data.

## Research Focus

**RQ (primary):** Which novelty algorithm produces the highest user-perceived novelty and serendipity in AI-curated travel recommendations?

Algorithms compared: `llm` (control), `verbalised_sampling`, `repeated_sampling`, `embedding_distance`.

**Study design:** Within-subjects. 5 testers each run all 4 algorithms, one per round, in a rotated order (balanced Latin square) on a fixed Amsterdam scenario; protocol in `PILOT.md`. Data collection is complete: 5 testers × 4 rounds = 20 sessions in `pilot-data/` (tester 1, `A01`, ran on an earlier revision with a 40-place pool; the rest had 32). Before each round the admin picks the algorithm in the admin panel (Overview → "Algorithm for new decks"). That switch is in memory: a backend restart goes back to `NOVELTY_STRATEGY` in `.env`, so check the panel after any restart. Testers see identical UI — the algorithm is never revealed. The Overview tab's by-algorithm table shows the sessions run per algorithm.

## Architecture

```
frontend/          React + Vite
backend/           FastAPI + Uvicorn, Python 3.14
  app/
    main.py
    routes/              interpret, cards, swipe, itinerary, admin
    models/schemas.py
    db/                  SQLite
    services/
      llm_client.py      Shared OpenAI-compatible client (LLM_PROVIDER: groq | ollama | opencode-go)
      interpreter.py     LLM: text → TripProfile
      pool_filter.py     Candidates (services/data/) → Google check → trim to 40
      curator.py         Delegates to services/novelty/
      itinerary.py       LLM: kept places → timed itinerary
      places_verifier.py Google Places: exists, open, rating, budget; disk-cached
      data/
        __init__.py      Router — DATA_SOURCE env var
        activity_types.py LLM: activity text → fitting OSM place types, disk-cached
        mock_pool.py     Hardcoded Amsterdam fallback
        osm_pool.py      Live Nominatim fetch, disk-cached
        overpass_pool.py One Overpass query per city (recommended)
      novelty/
        __init__.py             Router — NOVELTY_STRATEGY env var + runtime switch; curate() and curate_mixed()
        llm_curator.py          Control: LLM picks by description, nominal scores
        verbalised_sampling.py  LLM states typicality; novelty = 1 - typicality
        repeated_sampling.py    Picker run N times; novelty = 1 - pick frequency
        embedding_distance.py   Cosine distance from user preference vector; no LLM call
        banding.py              Scores → bands; balanced mixed deck
  eval/                  Model evaluation script (eval/README.md)
  tests/                 pytest, offline (fake LLM)
pilot-data/              Pilot exports + round logs per collection run (A01, A02, B01, C01)
archive/simulation/      Constraint-ladder simulation, archived: incomplete; its owner (Niek) left the team (archive/README.md)
PILOT.md                 Study protocol
NOVELTY_ALGORITHMS.md    Technical write-up of the four algorithms
```

### Pipeline

| Step | Who | What |
|---|---|---|
| 1. Interpret | LLM | Free text → TripProfile (user confirms) |
| 2. Filter | Code | Hard constraints prune OSM pool; 80 relevance-ranked candidates |
| 3. Verify | Code | Google Places drops missing, closed, low-rated, over-budget places; trim to 40 |
| 4. Curate | LLM | Scores the pool for novelty; deals a balanced low/medium/high deck |
| 5. Swipe | User | Right = keep, left = skip; logged to SQLite |
| 6. Rate | User | Appeal + surprise (1–5) and "already knew", for every card shown |
| 7. Itinerary | LLM | Kept places → day-by-day timed schedule |

## Modular Layers

The data source and novelty strategy are swapped via `.env` without touching routes or schemas:

```env
DATA_SOURCE=overpass       # overpass | osm | mock
NOVELTY_STRATEGY=verbalised_sampling   # llm | verbalised_sampling | repeated_sampling | embedding_distance
LLM_PROVIDER=groq          # groq | ollama | opencode-go
LLM_MODEL=qwen/qwen3.8-27b
```

`NOVELTY_STRATEGY` is the strategy the server starts with. It can be switched while the server runs: admin panel → Overview → "Algorithm for new decks" (`PUT /admin/strategy`, `novelty.set_active()`). The switch applies to decks dealt from then on and lasts until the server restarts; every session logs the strategy that dealt it. `curate()`, `curate_mixed()` and `score_pool()` also take `strategy=<name>` to run one strategy for a single call.

Adding a new novelty strategy:
1. Create `services/novelty/<name>.py` with `curate(profile, pool, novelty_level, count) -> list[Place]` (and `novelty_scores(profile, pool)` if it measures a per-place score; optional one-line `SUMMARY` for the admin picker)
2. Register in `_MODULES` in `services/novelty/__init__.py` — it then shows up in the admin panel's strategy picker
3. Pick it in the admin panel, or set `NOVELTY_STRATEGY=<name>` in `.env`

## Admin panel

`http://localhost:5173/#admin` (not linked from the participant UI). Backend: `routes/admin.py`,
KPI maths in `services/admin_stats.py`, page in `frontend/src/components/Admin.jsx`.

- Overview: running config, algorithm switch, A1 keep rate, A4 serendipity, B2 Spearman, A5 by strategy
- Sessions: list, per-session card table (level, score, swipe, ratings), delete a test session
- Novelty preview: scores the whole pool for a request and shows each place's band (not logged); a strategy picker scores the same request with another algorithm without switching the live one
- CSV export: one row per card shown
- `ADMIN_TOKEN` in `.env` protects `/admin/*` (sent as `X-Admin-Token`); unset means open, local use only

Each session row records pool size, requested count, strategy, banding, provider, model and data source.

## Constraints

Hard (filtered by code): destination, dates, budget, distance, activity type, indoor/outdoor
Soft (LLM context): companion type, time of day, travel style, extra wishes
System (not user-controlled): novelty level and algorithm — these are the experimental variables

## Key Concepts

**Novelty levels:** low / medium / high — set by the system, not the user. The frontend must never ask for or display a level. `POST /cards` defaults to `novelty_level: "mixed"`: the count is split evenly over the three levels and shuffled. Each card keeps its own level and measured `novelty_score`. The active algorithm is logged per session so results can be compared across strategies.

**Activity matching:** no synonym lists. `data/activity_types.py` asks the LLM once which of the ~21 fetched OSM place types fit the activity text ("hiking, animals" → park, zoo, …), at temperature 0, cached per phrase in `backend/.osm_cache/activity_types.json` so every strategy gets the same pool. A place matches if it is one of those types or its tags contain the request's words; if the lookup fails, words only.

**Relevance-ranked trim:** places are scored against the profile (activity type, companion type, time of day, travel style). The data source returns the top 80 candidates; after the Google check, `pool_filter` trims to 40. No place type (zoo, garden, restaurant…) may exceed 40% of the pool, and places matching nothing in the profile are left out; both give way only to keep 15 places. Fits within Groq's 8k token/min rate limit.

**OSM disk cache:** Nominatim is rate-limited to 1 req/s; a full city fetch takes ~20s. Results are cached to `backend/.osm_cache/` and reused across server restarts.

**Google Places verifier:** runs on the candidates before the deck is dealt, so dropped places are replaced. Drops places with no Google listing within 250 m sharing a name word (cities and streets don't count), closed places, rating < 3.5 (with ≥ 10 reviews) and price level over budget. Results cached 30 days in `backend/.places_cache/`. On API errors places are kept unverified; a daily-quota 429 pauses lookups for 15 min. Skips if `GOOGLE_PLACES_API_KEY` is unset. The project's Text Search quota is 100 requests/day.

## KPIs (RQ focus)

| KPI | What it measures |
|---|---|
| A1. Keep rate | Right swipes ÷ total swipes, per strategy and novelty level |
| A4. Serendipity rate | Cards rated ≥ 4 on both appeal and surprise ÷ rated cards |
| A5. Strategy comparison | Keep rate, mean surprise, serendipity rate — by algorithm |
| B1. Constraint compliance | 0 failed hard-constraint checks. Enforced by `pool_filter` and the Google check; not computed or logged per card, so the admin panel doesn't show it |
| B2. Novelty check | Spearman correlation: logged `novelty_score` vs user surprise rating |

## Development Phases

- [x] Phase 1 — Frontend + backend + API integration (Groq stubs, mock pool)
- [x] Phase 2 — OSM data integration (Nominatim, disk cache, relevance ranking)
- [x] Phase 2b — Google Places verifier
- [x] Frontend — Landing page, swipe animations, page transitions, bouncing orb background
- [x] Phase 3 — Novelty algorithm (verbalised + repeated sampling), eval suite, provider switch
  - [ ] Run the eval on the study model; review the draft labels in `eval/interpreter_cases.json`
- [x] **Phase 4 — Study instrumentation**
  - [x] Balanced system-assigned deck, novelty hidden in the UI
  - [x] Rating step (appeal, surprise, already knew)
  - [x] `embedding_distance` as a live strategy (Gemini or OpenAI-compatible embedding model)
  - [x] A5 by-strategy breakdown and runtime algorithm switch in admin panel
  - [x] End-of-session survey (overall serendipity, overall novelty)
  - [x] Pilot: 5 testers, all 4 rounds (see `PILOT.md`, `pilot-data/README.md`)
- [ ] **Phase 5 — Analysis and report** ← next (deadline 23 Dec 2026)
  - [ ] Per-algorithm KPIs from `pilot-data/` (A1, A4, A5, B2, survey)
  - [ ] README: milestones and task allocation (required by the brief)

Not planned: Pareto frontier, adaptive bandit. The constraint-ladder simulation is archived (`archive/`).

## Running Locally

```bash
# Backend (venv in backend/.venv; Windows: .venv\Scripts\activate)
cd backend
source .venv/bin/activate
uvicorn app.main:app --reload
pytest                              # offline tests
python -m eval.run_eval --fake      # eval script, offline
# API → http://localhost:8000  |  Docs → http://localhost:8000/docs

# Frontend
cd frontend
npm run dev
# UI → http://localhost:5173
```

## Environment Variables

| Variable | Purpose | Required |
|---|---|---|
| `LLM_PROVIDER` | `groq`, `ollama` or `opencode-go` | No (default: `groq`) |
| `GROQ_API_KEY` / `OPENCODE_API_KEY` | Key for the chosen provider (none for Ollama) | Yes, unless Ollama |
| `GOOGLE_PLACES_API_KEY` | Places verifier (needs billing enabled) | No |
| `DATA_SOURCE` | `overpass`, `osm` or `mock` | No (default: `mock`) |
| `NOVELTY_STRATEGY` | `llm`, `verbalised_sampling`, `repeated_sampling`, `embedding_distance` | No (default: `llm`) |
| `LLM_MODEL` | Override the provider's default model | No |
| `EMBEDDING_PROVIDER` | `gemini` or `openai` (OpenAI-compatible) | No (default: `gemini`) |
| `EMBEDDING_API_KEY` | Google AI Studio key (gemini provider) | Yes, for `embedding_distance` |
| `GEMINI_EMBEDDING_MODEL` | Override Gemini embedding model | No (default: `gemini-embedding-001`) |
| `EMBEDDING_MODEL`, `EMBEDDING_BASE_URL` | For OpenAI-compatible provider (e.g. Ollama) | No |

## Design

**Fonts:** Plus Jakarta Sans (UI) · Fraunces (display headings)

**Palette:**
| Role | Hex |
|---|---|
| Background | `#FFEED6` |
| Sage (interactive) | `#A5AF79` |
| Terracotta (CTA) | `#E8A07C` |
| Navbar | `#C2A68C` |
| Navy (text) | `#0f1b2d` |

**Background orbs:** `#00E0BA` · `#91008D` · `#FF3483` · `#FFCF00` — bouncing with elastic collision physics and a glow pulse on impact
