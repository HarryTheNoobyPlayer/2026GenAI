# Swipe to Discover

AI-powered travel discovery app focused on helping users find hidden gems and off-the-beaten-path places. Users enter a travel request; a pipeline interprets it, fetches real places from OpenStreetMap, and curates recommendations at varying novelty levels. Every swipe is logged as research data.

## Research Focus

**RQ (primary):** Which novelty algorithm produces the highest user-perceived novelty and serendipity in AI-curated travel recommendations?

Algorithms compared: `llm` (control), `verbalised_sampling`, `repeated_sampling`, `embedding_distance`.

**Study design:** Between-subjects. 20 testers, 5 per algorithm. Before each group of 5 the admin picks the algorithm in the admin panel (Overview → "Algorithm for new decks"). That switch is in memory: a backend restart goes back to `NOVELTY_STRATEGY` in `.env`, so check the panel after any restart. Testers see identical UI — the algorithm is never revealed. The Overview tab's by-algorithm table shows the sessions run per algorithm.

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
      pool_filter.py     Delegates to services/data/
      curator.py         Delegates to services/novelty/
      itinerary.py       LLM: kept places → timed itinerary
      places_verifier.py Google Places rating + budget check
      data/
        __init__.py      Router — DATA_SOURCE env var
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
```

### Pipeline

| Step | Who | What |
|---|---|---|
| 1. Interpret | LLM | Free text → TripProfile (user confirms) |
| 2. Filter | Code | Hard constraints prune OSM pool; relevance-ranked trim to 40 |
| 3. Curate | LLM | Scores the pool for novelty; deals a balanced low/medium/high deck |
| 4. Verify | Code | Google Places checks rating + budget |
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

**Relevance-ranked trim:** OSM returns ~200 places per city. Before sending to the LLM curator, places are scored against the profile (activity type, companion type, time of day, travel style) and trimmed to the top 40 with a category diversity cap (max 40% per category). Fits within Groq's 8k token/min rate limit.

**OSM disk cache:** Nominatim is rate-limited to 1 req/s; a full city fetch takes ~20s. Results are cached to `backend/.osm_cache/` and reused across server restarts.

**Google Places verifier:** checks rating (default ≥ 3.5) and price level against budget. Skips gracefully if `GOOGLE_PLACES_API_KEY` is unset or billing not enabled.

## KPIs (RQ focus)

| KPI | What it measures |
|---|---|
| A1. Keep rate | Right swipes ÷ total swipes, per strategy and novelty level |
| A4. Serendipity rate | Cards rated ≥ 4 on both appeal and surprise ÷ rated cards |
| A5. Strategy comparison | Keep rate, mean surprise, serendipity rate — by algorithm |
| B1. Constraint compliance | 0 failed hard-constraint checks |
| B2. Novelty check | Spearman correlation: logged `novelty_score` vs user surprise rating |

## Development Phases

- [x] Phase 1 — Frontend + backend + API integration (Groq stubs, mock pool)
- [x] Phase 2 — OSM data integration (Nominatim, disk cache, relevance ranking)
- [x] Phase 2b — Google Places verifier
- [x] Frontend — Landing page, swipe animations, page transitions, bouncing orb background
- [x] Phase 3 — Novelty algorithm (verbalised + repeated sampling), eval suite, provider switch
  - [ ] Run the eval on the study model; review the draft labels in `eval/interpreter_cases.json`
- [ ] **Phase 4 — Study instrumentation** ← next
  - [x] Balanced system-assigned deck, novelty hidden in the UI
  - [x] Rating step (appeal, surprise, already knew)
  - [x] `embedding_distance` as a live strategy (Gemini or OpenAI-compatible embedding model)
  - [x] A5 by-strategy breakdown and runtime algorithm switch in admin panel
  - [x] End-of-session survey (overall serendipity, overall novelty)
  - [ ] Pilot

Not planned: Pareto frontier.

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
