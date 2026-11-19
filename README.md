# Swipe to Discover

AI-powered travel discovery app that helps users find hidden gems and off-the-beaten-path places. Users enter a travel request; a pipeline interprets it, fetches real places from OpenStreetMap, and curates recommendations at varying novelty levels. Every swipe is logged as data for the research study.

## Research Focus

**RQ2 (primary):** How does the number of user constraints affect the novelty and serendipity that generative AI can deliver?

Constraint conditions:
- **Low** — destination + dates only
- **Medium** — core + 2 extra constraints
- **High** — core + 4 extra constraints

**RQ1 (secondary):** How does the novelty level of AI recommendations affect perceived appeal and serendipity? (Hypothesis: inverted-U / Wundt curve — moderate novelty peaks appeal.)

## Architecture

```
frontend/          React + Vite
  src/
    App.jsx                     State machine (landing → input → confirm → swipe → itinerary)
    components/
      Landing.jsx               Hero page with animated swipe demo
      Navbar.jsx + StepDots     Navigation bar + bottom step indicator
      TripInput.jsx             Free-text trip request form
      ProfileConfirm.jsx        Editable profile + constraint pickers
      SwipeDeck.jsx             Swipe cards with drag + button interaction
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
        __init__.py             Router — set NOVELTY_STRATEGY in .env
        llm_curator.py          LLM placeholder (Phase 3 target)
```

### Pipeline (5 steps)

| Step | Who | What |
|---|---|---|
| 1. Interpret | LLM | Text request → trip profile (user confirms) |
| 2. Filter | Code | Hard constraints prune OSM pool; relevance-ranked trim to 40 |
| 3. Curate | LLM | Picks places at target novelty band (low / medium / high) |
| 4. Verify | Code | Google Places checks rating + budget (requires billing) |
| 5. Swipe | User | Right = keep, left = skip; every swipe logged |

## Tech Stack

| Layer | Technology |
|---|---|
| LLM | Groq API — `qwen/qwen3.8-27b` (placeholder for Ollama + Qwen 3-4B) |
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

**Novelty levels:** low / medium / high — set by the system, not the user. This is the experimental variable for RQ1.

**Modular data + novelty layers:** swap the data source or novelty strategy via `.env` without touching routes or schemas:
- `DATA_SOURCE=mock` — Amsterdam hardcoded places (no API needed)
- `DATA_SOURCE=osm` — Live Nominatim fetch, disk-cached per city
- `NOVELTY_STRATEGY=llm` — Groq LLM placeholder (default)

**Relevance-ranked trim:** before sending to the curator, the full OSM pool (~200 places) is scored against the profile (activity type, companion type, time of day, travel style) and trimmed to the top 40 with a category diversity cap. Fits within Groq's 8k token/min rate limit.

**OSM disk cache:** first fetch for a city takes ~20s (Nominatim rate limit). Results are cached to `backend/.osm_cache/` and reused across server restarts.

## KPIs (RQ2 focus)

| KPI | What it measures |
|---|---|
| A1. Keep rate | Right swipes ÷ total swipes, per novelty level and constraint condition |
| A4. Serendipity rate | Cards rated ≥ 4 on both appeal and surprise ÷ rated cards |
| A6. Constraint effect | Pool size, fill rate, keep rate, serendipity rate — by constraint condition |
| B1. Constraint compliance | 0 failed hard-constraint checks |
| B2. Novelty check | Spearman correlation between system novelty level and user surprise rating |

## Development Phases

- [x] Phase 1 — Frontend + backend + API integration
- [x] Phase 2 — OSM data integration (Nominatim, disk cache, relevance ranking)
- [x] Phase 2b — Google Places verifier (skips gracefully until billing enabled)
- [ ] **Phase 3 — Novelty algorithm + local Ollama/Qwen model** ← next
  - Verbalised sampling strategy in `services/novelty/verbalised_sampling.py`
  - Set `NOVELTY_STRATEGY=verbalised_sampling` and `LLM_MODEL=` Ollama endpoint
- [ ] Phase 4 — Study instrumentation (appeal/surprise ratings, constraint conditions)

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
GROQ_API_KEY=...           # Required — Groq API key
GOOGLE_PLACES_API_KEY=...  # Optional — enables Places verifier (needs billing)
DATA_SOURCE=osm            # osm | mock
NOVELTY_STRATEGY=llm       # llm (more strategies in Phase 3)
LLM_MODEL=qwen/qwen3.8-27b # override model
```

## Design

- **Fonts:** Plus Jakarta Sans (UI) + Fraunces (display/serif)
- **Palette:** `#FFEED6` bg · `#A5AF79` sage · `#E8A07C` terracotta · `#C2A68C` navbar · `#0f1b2d` navy
- **Background:** Four colour orbs (`#00E0BA` · `#91008D` · `#FF3483` · `#FFCF00`) bouncing with physics + collision glow
