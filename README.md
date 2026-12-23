# Swipe to Discover

A travel app for finding hidden gems. You describe a trip in plain language, swipe through real places from OpenStreetMap, rate them, and get a day-by-day itinerary from the places you kept.

It is also a research tool. It compares four algorithms that decide how *novel* (well-known vs. off the beaten path) each place is, and logs every swipe and rating so the algorithms can be compared.

**Research question:** which novelty algorithm produces the highest user-perceived novelty and serendipity in AI-curated travel recommendations?

## How it works

| Step | Who | What happens |
|---|---|---|
| 1. Describe | User | Types a trip request, e.g. *"Relaxed weekend in Amsterdam, we like art and food"* |
| 2. Interpret | AI | Turns the text into a trip profile: destination, dates, budget, activity, companions, indoor/outdoor, time of day |
| 3. Confirm | User | Checks the profile and fixes anything wrong |
| 4. Find places | Code | Fetches every named place in the city from OpenStreetMap (cached per city) |
| 5. Filter | Code + AI | Removes places that break the trip's rules (too far, wrong activity, indoor vs. outdoor). The AI picks which kinds of places fit the activity, e.g. *"hiking, animals"* → parks, zoos, nature reserves. Keeps the 80 best matches |
| 6. Verify | Code | Checks each place on Google Places. Drops places that don't exist, are closed, are rated below 3.5 or are over budget |
| 7. Trim | Code | Keeps the 40 most relevant places, with no single kind of place (zoos, restaurants…) over 40% |
| 8. Score novelty | Algorithm | The active algorithm gives each place a novelty score from 0 (very typical) to 1 (very novel) |
| 9. Deal the deck | Code | Splits the places into low / medium / high novelty and deals an equal number of each, shuffled. The user never sees the levels |
| 10. Swipe | User | Right = keep, left = skip. Each card has a Google Maps link |
| 11. Rate | User | Rates every card for appeal and surprise (1–5), and ticks "I already knew this place" |
| 12. Survey | User | Two questions on the experience as a whole: overall serendipity and overall novelty |
| 13. Itinerary | AI | Turns the kept places into a timed day-by-day plan |

## The novelty algorithms

Every algorithm sees the same 40 places and answers one question: *how novel is each place for this traveller?* Only the way they measure it differs.

| Algorithm | How it decides novelty | Cost |
|---|---|---|
| `llm` (control) | The AI is simply asked to pick "low", "medium" and "high" novelty places. It doesn't score places, so this is the baseline to beat. | 1 AI call per level |
| `verbalised_sampling` | The AI is asked, for every place: *how likely is a typical guidebook to recommend this?* Novelty = 1 − that likelihood. | 1 AI call per deck |
| `repeated_sampling` | The AI is asked to pick its favourite places for the traveller N times (`REPEATED_SAMPLING_RUNS`: 20 by default, 10 in the study). Places it picks often are typical; places it rarely picks are novel. Novelty = 1 − how often it was picked. | N AI calls per deck (slow) |
| `embedding_distance` | No AI chat. Each place and the traveller's interests are turned into vectors (embeddings) that capture meaning. Places far from the stated interests are more novel. | Embedding requests only, no AI chat call |

Places are shown in a shuffled order and under short codes, so the AI can't favour places just because they come first or have a known ID.

The algorithm is never shown to testers. It is set with `NOVELTY_STRATEGY` in `.env`, or switched in the admin panel (Overview → "Algorithm for new decks"). The admin switch lasts until the backend restarts. Every session records which algorithm dealt it.

## What is measured

| Measure | Meaning |
|---|---|
| Keep rate | Right swipes ÷ all swipes, per algorithm and novelty level |
| Serendipity rate | Share of cards rated 4+ on both appeal and surprise |
| Algorithm comparison | Keep rate, mean surprise, serendipity rate and the survey answers, side by side per algorithm |
| Constraint compliance | No card breaks the trip's hard rules. Enforced by the filter and the Google check; not computed as a separate number |
| Novelty check | Spearman correlation between an algorithm's novelty score and how surprised users actually were |

## Admin panel

Open `http://localhost:5173/#admin` (not linked from the app).

- **Overview:** current setup, the algorithm switch, and the measures above
- **Sessions:** every session with its cards, swipes and ratings; test sessions can be deleted
- **Novelty preview:** scores a request with any algorithm without logging anything
- **CSV export:** one row per card shown

Set `ADMIN_TOKEN` in `.env` if other people can reach the app; without it the panel is open.

## Project structure

```
frontend/                       React + Vite
  src/components/               One component per screen (Landing, TripInput, ProfileConfirm,
                                SwipeDeck, RateCards, SessionSurvey, Itinerary, Admin)
backend/                        FastAPI + Uvicorn, Python 3.14
  app/
    routes/                     API endpoints: interpret, cards, swipe, itinerary, admin
    db/                         SQLite (backend/swipe.db)
    services/
      interpreter.py            AI: text → trip profile
      pool_filter.py            Candidates → Google check → trim to 40
      places_verifier.py        Google Places check (cached 30 days)
      itinerary.py              AI: kept places → itinerary
      llm_client.py             Shared AI client (Groq, Ollama or OpenCode Go)
      data/                     Place sources: overpass (recommended), osm, mock;
                                activity_types.py maps activities to kinds of places
      novelty/                  The four algorithms + banding.py (scores → low/medium/high)
  eval/                         Model evaluation script (see eval/README.md)
  tests/                        Offline tests (no network or API keys)
pilot-data/                     User-study exports and round logs (see pilot-data/README.md)
archive/                        Archived work not used in the report (see archive/README.md)
PILOT.md                        User-study protocol
NOVELTY_ALGORITHMS.md           How the four novelty algorithms are implemented
```

## Installation

Requirements: Python 3.14, Node.js and npm, and a Groq API key (free tier). A Google AI Studio key is needed for `embedding_distance`; a Google Places key is optional.

```bash
# From the project root
cp .env.example .env             # then add your keys (see Configuration below)

# Backend
cd backend
python3.14 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt   # Windows: .venv\Scripts\python

# Frontend
cd ../frontend
npm ci
```

## Running locally

Start the backend and frontend in two terminals, then open http://localhost:5173.

```bash
# Backend
cd backend
source .venv/bin/activate        # Windows: .venv\Scripts\activate
uvicorn app.main:app --reload    # → http://localhost:8000 (API docs at /docs)
pytest                           # offline tests

# Frontend
cd frontend
npm run dev                      # → http://localhost:5173
```

## Configuration (`.env`)

```env
LLM_PROVIDER=groq                     # groq | ollama | opencode-go
GROQ_API_KEY=...                      # or OPENCODE_API_KEY; none for Ollama
LLM_MODEL=qwen/qwen3.8-27b            # optional: override the provider's default model
DATA_SOURCE=overpass                  # overpass | osm | mock
NOVELTY_STRATEGY=verbalised_sampling  # llm | verbalised_sampling | repeated_sampling | embedding_distance
GOOGLE_PLACES_API_KEY=...             # optional: enables the Google check (needs billing)
EMBEDDING_API_KEY=...                 # needed for embedding_distance (Google AI Studio key)
ADMIN_TOKEN=...                       # optional: protects the admin panel
```

Notes:
- The Google check is skipped if no key is set. If Google's daily request limit is reached, places are let through unchecked for 15 minutes, and results already cached are still used.
- Place data and Google results are cached in `backend/.osm_cache/` and `backend/.places_cache/`, so repeat requests are fast and free.

## Design

- **Fonts:** Plus Jakarta Sans (UI), Fraunces (headings)
- **Colours:** `#FFEED6` background · `#A5AF79` sage · `#E8A07C` terracotta · `#C2A68C` navbar · `#0f1b2d` navy
- **Background:** four bouncing colour orbs (`#00E0BA` · `#91008D` · `#FF3483` · `#FFCF00`) that glow when they collide

## Milestones

| Date (2026) | Milestone |
|---|---|
| 19 Nov | First working app: React frontend, FastAPI backend, swipe deck, mock Amsterdam pool |
| 26 Nov | LLM provider switch, verbalised and repeated sampling, evaluation suite, Overpass data source |
| 27 Nov | Study instrumentation: rating step, admin panel, KPIs and CSV export |
| 1 Dec | Research question refocused on comparing algorithms; embedding distance, end-of-session survey and runtime algorithm switch added |
| 5 Dec | Pilot protocol written; tester 1 completes all four rounds |
| 7 Dec | Google Places check moved before dealing, LLM activity matching, Google Maps links on cards |
| 9 Dec | Final study design (5 testers × 4 rounds, balanced Latin square); technical write-up of the algorithms |
| 14–15 Dec | Testers 2–5 complete all four rounds; data collection finished |
| 19–23 Dec | Analysis and report |

## Task allocation

| Member | Implementation and study | Report |
|---|---|---|
| Owen | Initial app (frontend, backend, swipe deck); embedding distance and end-of-session survey; Google check before dealing, LLM activity matching, Maps links; OSM attribution; ran pilot site B | Background (existing systems, resources, design choices), implementation, embedding distance, example outputs |
| Steven | LLM provider switch; verbalised and repeated sampling; evaluation suite; Overpass data source; study instrumentation and admin panel; runtime algorithm switch; ran pilot site C | Literature on novelty and serendipity, the other three algorithms and banding, user study results, reflection and future work |
| Iwan | Pilot protocol (`PILOT.md`) and Latin-square design; deck-loading timeout; ran pilot site A; matched exports to round logs | Abstract, aims, literature on creativity, study method, ethics, conclusion, AI declaration |