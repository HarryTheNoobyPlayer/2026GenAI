# Swipe to Discover

AI-powered travel discovery app focused on helping users find hidden gems and off-the-beaten-path places. Users enter a travel request; a pipeline interprets it, fetches real places from OpenStreetMap, and curates recommendations at varying novelty levels. Every swipe is logged as research data.

## Research Focus

**RQ2 (primary):** How does the number of user constraints affect the novelty and serendipity that generative AI can deliver?

**RQ1 (secondary):** How does the novelty level of AI recommendations affect perceived appeal and serendipity? (Hypothesis: inverted-U / Wundt curve.)

## Architecture

```
frontend/          React + Vite
backend/           FastAPI + Uvicorn, Python 3.14
  app/
    main.py
    routes/              interpret, cards, swipe, itinerary
    models/schemas.py
    db/                  SQLite
    services/
      llm_client.py      Shared Groq client (swap for Ollama here)
      interpreter.py     LLM: text → TripProfile
      pool_filter.py     Delegates to services/data/
      curator.py         Delegates to services/novelty/
      itinerary.py       LLM: kept places → timed itinerary
      places_verifier.py Google Places rating + budget check
      data/
        __init__.py      Router — DATA_SOURCE env var
        mock_pool.py     Hardcoded Amsterdam fallback
        osm_pool.py      Live Nominatim fetch, disk-cached
      novelty/
        __init__.py      Router — NOVELTY_STRATEGY env var
        llm_curator.py   Groq LLM placeholder
```

### Pipeline

| Step | Who | What |
|---|---|---|
| 1. Interpret | LLM | Free text → TripProfile (user confirms) |
| 2. Filter | Code | Hard constraints prune OSM pool; relevance-ranked trim to 40 |
| 3. Curate | LLM | Picks places at target novelty band |
| 4. Verify | Code | Google Places checks rating + budget |
| 5. Swipe | User | Right = keep, left = skip; logged to SQLite |
| 6. Itinerary | LLM | Kept places → day-by-day timed schedule |

## Modular Layers

The data source and novelty strategy are swapped via `.env` without touching routes or schemas:

```env
DATA_SOURCE=osm            # osm | mock
NOVELTY_STRATEGY=llm       # llm | (future strategies in Phase 3)
LLM_MODEL=qwen/qwen3.8-27b
```

Adding a new novelty strategy:
1. Create `services/novelty/<name>.py` with `curate(profile, pool, novelty_level, count) -> list[Place]`
2. Register in `services/novelty/__init__.py`
3. Set `NOVELTY_STRATEGY=<name>` in `.env`

## Constraints

Hard (filtered by code): destination, dates, budget, distance, activity type, indoor/outdoor
Soft (LLM context): companion type, time of day, travel style, extra wishes
System (not user-controlled): novelty level — this is the experimental variable

## Key Concepts

**Novelty levels:** low / medium / high — set by the system, not the user.

**Relevance-ranked trim:** OSM returns ~200 places per city. Before sending to the LLM curator, places are scored against the profile (activity type, companion type, time of day, travel style) and trimmed to the top 40 with a category diversity cap (max 40% per category). Fits within Groq's 8k token/min rate limit.

**OSM disk cache:** Nominatim is rate-limited to 1 req/s; a full city fetch takes ~20s. Results are cached to `backend/.osm_cache/` and reused across server restarts.

**Google Places verifier:** checks rating (default ≥ 3.5) and price level against budget. Skips gracefully if `GOOGLE_PLACES_API_KEY` is unset or billing not enabled.

## KPIs (RQ2 focus)

| KPI | What it measures |
|---|---|
| A1. Keep rate | Right swipes ÷ total swipes, per novelty level + constraint condition |
| A4. Serendipity rate | Cards rated ≥ 4 on both appeal and surprise ÷ rated cards |
| A6. Constraint effect | Pool size, fill rate, keep rate, serendipity — by constraint condition |
| B1. Constraint compliance | 0 failed hard-constraint checks |
| B2. Novelty check | Spearman correlation: system novelty level vs user surprise rating |

## Development Phases

- [x] Phase 1 — Frontend + backend + API integration (Groq stubs, mock pool)
- [x] Phase 2 — OSM data integration (Nominatim, disk cache, relevance ranking)
- [x] Phase 2b — Google Places verifier
- [x] Frontend — Landing page, swipe animations, page transitions, bouncing orb background
- [ ] **Phase 3 — Novelty algorithm + local Ollama/Qwen model** ← next
  - Implement `verbalised_sampling.py` in `services/novelty/`
  - Point `LLM_MODEL` at local Ollama endpoint
- [ ] Phase 4 — Study instrumentation (appeal/surprise ratings, constraint conditions)

## Running Locally

```bash
# Backend (Python 3.14, venv in backend/.venv)
cd backend
source .venv/bin/activate
uvicorn app.main:app --reload
# API → http://localhost:8000  |  Docs → http://localhost:8000/docs

# Frontend
cd frontend
npm run dev
# UI → http://localhost:5173
```

## Environment Variables

| Variable | Purpose | Required |
|---|---|---|
| `GROQ_API_KEY` | Groq API key | Yes |
| `GOOGLE_PLACES_API_KEY` | Places verifier (needs billing enabled) | No |
| `DATA_SOURCE` | `osm` or `mock` | No (default: `osm`) |
| `NOVELTY_STRATEGY` | `llm` (more in Phase 3) | No (default: `llm`) |
| `LLM_MODEL` | Override Groq model | No (default: `qwen/qwen3.8-27b`) |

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
