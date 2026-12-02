# Swipe to Discover

AI-powered travel discovery app that helps users find hidden gems and off-the-beaten-path places. Users enter a travel request; a pipeline interprets it, fetches real places from OpenStreetMap, and curates recommendations at varying novelty levels. Every swipe is logged as data for the research study.

## Research Focus

**RQ (primary):** Which novelty algorithm produces the highest user-perceived novelty and serendipity in AI-curated travel recommendations?

Algorithms compared: `llm` (control), `verbalised_sampling`, `repeated_sampling`, `embedding_distance`.

## Architecture

```
frontend/          React + Vite
  src/
    App.jsx                     State machine (landing → input → confirm → swipe → rate → survey → itinerary)
    components/
      Landing.jsx               Hero page with animated swipe demo
      Navbar.jsx + StepDots     Navigation bar + bottom step indicator
      TripInput.jsx             Free-text trip request form
      ProfileConfirm.jsx        Editable profile + constraint pickers
      SwipeDeck.jsx             Swipe cards with drag + button interaction
      RateCards.jsx             Per-card appeal / surprise / already-knew ratings
      SessionSurvey.jsx         End-of-session overall serendipity + novelty questions
      Itinerary.jsx             Day-by-day timed itinerary view
      PageTransition.jsx        Directional fade + slide between screens
      BgCanvas.jsx              Bouncing orbs with collision glow effect
    api/client.js               Typed fetch wrappers for all endpoints

backend/           FastAPI + Uvicorn
  app/
    main.py                     Entry point, mounts routers
    routes/                     HTTP endpoints
    models/schemas.py           Pydantic request/response models
    db/                         SQLite schema and query helpers
    services/
      llm_client.py             Shared Groq client + response cleaning
      interpreter.py            LLM: free text → trip profile
      pool_filter.py            Delegates to active data source
      curator.py                Delegates to active novelty strategy
      itinerary.py              LLM: kept places → day-by-day itinerary
      places_verifier.py        Google Places: rating + budget check
      data/
        __init__.py             Router — set DATA_SOURCE in .env
        mock_pool.py            Hardcoded Amsterdam places (fallback)
        osm_pool.py             Live Nominatim/OSM fetch with disk cache
      novelty/
        __init__.py             Router — NOVELTY_STRATEGY in .env, or switch in the admin panel
        llm_curator.py          Control: LLM picks by description, nominal scores
        verbalised_sampling.py  LLM states typicality; novelty = 1 - typicality
        repeated_sampling.py    Picker run N times; novelty = 1 - pick frequency
        embedding_distance.py   Cosine distance from user preference vector; no LLM call
        banding.py              Scores → low/medium/high bands, balanced mixed deck
  eval/                         Model evaluation script (see eval/README.md)
```

### Pipeline

| Step | Who | What |
|---|---|---|
| 1. Interpret | LLM | Text request → trip profile (user confirms) |
| 2. Filter | Code | Hard constraints prune OSM pool; relevance-ranked trim to 40 |
| 3. Curate | LLM | Scores the pool for novelty, deals a balanced low / medium / high deck |
| 4. Verify | Code | Google Places checks rating + budget (requires billing) |
| 5. Swipe | User | Right = keep, left = skip; every swipe logged |
| 6. Rate | User | Appeal, surprise (1–5) and "already knew" for every card shown |
| 7. Survey | User | Overall serendipity + overall novelty (1–5), once per session |
| 8. Itinerary | LLM | Kept places → day-by-day timed schedule |

## Tech Stack

| Layer | Technology |
|---|---|
| LLM | `LLM_PROVIDER`: Groq, local Ollama (Qwen 3) or OpenCode Go |
| Backend | FastAPI + Uvicorn, Python 3.14 |
| Frontend | React + Vite, Plus Jakarta Sans + Fraunces fonts |
| Storage | SQLite (`backend/swipe.db`) |
| Place data | OpenStreetMap via Nominatim (live, disk-cached per city) |
| Place verification | Google Places API (requires billing enabled) |

## Constraints

Three types collected from the user:

| Constraint | Type | Enforced by |
|---|---|---|
| Destination, dates | Hard | Pool fetch (Nominatim geocode) |
| Budget per day | Hard | Places verifier (price level) |
| Distance from centre | Hard | Pool filter |
| Activity type | Hard | Tag filter on OSM pool |
| Indoor / outdoor | Hard | Category filter on OSM pool |
| Companion type | Soft | LLM curator context |
| Time of day | Soft | LLM curator context |
| Travel style | Soft | LLM curator context |
| Extra wishes | Soft | LLM curator context |
| Novelty level | System | Experimental variable — not user-controlled |

## Key Concepts

**Novelty levels:** low / medium / high — set by the system, not the user. This is one axis of the RQ. The UI never asks for a level and never shows one: every session gets a deck split evenly over the three levels in random order (`POST /cards` defaults to `novelty_level: "mixed"`). The active algorithm is logged per session so results can be compared across strategies.

**Modular data + novelty layers:** swap the data source or novelty strategy via `.env` without touching routes or schemas:
- `DATA_SOURCE=mock` — Amsterdam hardcoded places (no API needed)
- `DATA_SOURCE=osm` — Live Nominatim fetch, disk-cached per city
- `DATA_SOURCE=overpass` — one Overpass query per city (recommended)
- `NOVELTY_STRATEGY=llm` — control, no measured novelty (default)
- `NOVELTY_STRATEGY=verbalised_sampling` — measured novelty, one LLM call per deck (recommended)
- `NOVELTY_STRATEGY=repeated_sampling` — measured novelty, N LLM calls; meant for offline calibration
- `NOVELTY_STRATEGY=embedding_distance` — cosine distance from user preference vector; no LLM call

`NOVELTY_STRATEGY` is the strategy the server starts with. To switch algorithms without a restart, use the admin panel (Overview → "Algorithm for new decks"); the switch lasts until the server restarts and every session logs the strategy that dealt it.

**Relevance-ranked trim:** before sending to the curator, the full OSM pool (~200 places) is scored against the profile (activity type, companion type, time of day, travel style) and trimmed to the top 40 with a category diversity cap. Fits within Groq's 8k token/min rate limit.

**OSM disk cache:** first fetch for a city takes ~20s (Nominatim rate limit). Results are cached to `backend/.osm_cache/` and reused across server restarts.

## Admin panel

Open `http://localhost:5173/#admin` for the research view: running configuration with the algorithm switch, KPIs (A1, A4, A5, B2),
every session with its cards, swipes and ratings, a CSV export, and a novelty preview that scores a whole
candidate pool without logging anything. Set `ADMIN_TOKEN` in `.env` before putting the app anywhere
other people can reach; without it the panel is open.

## KPIs (RQ focus)

| KPI | What it measures |
|---|---|
| A1. Keep rate | Right swipes ÷ total swipes, per strategy and novelty level |
| A4. Serendipity rate | Cards rated ≥ 4 on both appeal and surprise ÷ rated cards |
| A5. Strategy comparison | Keep rate, mean surprise, serendipity rate, session-level novelty + serendipity — by algorithm |
| B1. Constraint compliance | 0 failed hard-constraint checks |
| B2. Novelty check | Spearman correlation between the logged `novelty_score` and user surprise rating |

## Development Phases

- [x] Phase 1 — Frontend + backend + API integration
- [x] Phase 2 — OSM data integration (Nominatim, disk cache, relevance ranking)
- [x] Phase 2b — Google Places verifier (skips gracefully until billing enabled)
- [x] Phase 3 — Novelty algorithm: verbalised sampling, repeated sampling, eval suite, provider switch
  - [ ] Run the eval on the study model (`backend/eval/README.md`) and review the draft interpreter labels
- [x] **Phase 4 — Study instrumentation**
  - [x] System-assigned balanced deck, novelty hidden from the user
  - [x] Per-card appeal / surprise / already-knew rating step
  - [x] End-of-session overall serendipity + novelty survey
  - [x] Admin panel: algorithm selector, by-strategy KPI table, session survey display
  - [x] `embedding_distance` as a live strategy (Gemini embeddings)
  - [ ] Run pilot, check B2 on pilot data

## Running Locally

```bash
# Backend
cd backend
source .venv/bin/activate   # Python 3.14 venv
uvicorn app.main:app --reload
# → http://localhost:8000  (docs at /docs)

# Frontend
cd frontend
npm run dev
# → http://localhost:5173
```

## Environment Variables

```env
LLM_PROVIDER=groq          # groq | ollama | opencode-go
GROQ_API_KEY=...           # for groq (opencode-go: OPENCODE_API_KEY; ollama: none)
GOOGLE_PLACES_API_KEY=...  # Optional — enables Places verifier (needs billing)
DATA_SOURCE=overpass       # overpass | osm | mock
NOVELTY_STRATEGY=verbalised_sampling   # llm | verbalised_sampling | repeated_sampling | embedding_distance
LLM_MODEL=qwen/qwen3.8-27b # override the provider's default model
```

## Design

- **Fonts:** Plus Jakarta Sans (UI) + Fraunces (display/serif)
- **Palette:** `#FFEED6` bg · `#A5AF79` sage · `#E8A07C` terracotta · `#C2A68C` navbar · `#0f1b2d` navy
- **Background:** Four colour orbs (`#00E0BA` · `#91008D` · `#FF3483` · `#FFCF00`) bouncing with physics + collision glow
