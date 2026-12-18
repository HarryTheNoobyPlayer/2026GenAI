# Swipe to Discover supervised pilot

This file is the single source for the user study protocol; other documents link here. The study has 5 testers. Each tester tries all four algorithms, one per round, in a rotated order, and rates every deck: 4 rounds × 9 cards = 36 rated cards per tester. Any project member can run sessions on their own computer. The research question is which algorithm produces the highest perceived novelty and serendipity. Use the same code revision, settings and fictional trip scenario across runs.

**Status (Dec 2026): data collection is complete.** All five testers finished all four rounds, covering orders 1–4 with order 1 used twice. See [pilot-data/README.md](pilot-data/README.md). One deviation from this protocol: tester 1 (`A01`) ran on an earlier code revision with a 40-place pool, while testers 2–5 had 32 places.

## Setup for the project member or their agent

1. Confirm everyone is using the same commit with `git rev-parse --short HEAD`. Copy `.env.example` to the root `.env` if needed. Add your own Groq and Gemini API keys directly to that file and keep it out of Git and chat. Use these settings:

   ```dotenv
   LLM_PROVIDER=groq
   LLM_MODEL=qwen/qwen3.8-27b
   DATA_SOURCE=overpass
   NOVELTY_BANDING=rank
   REPEATED_SAMPLING_RUNS=10
   REPEATED_SAMPLING_CONCURRENCY=1
   EMBEDDING_PROVIDER=gemini
   GEMINI_EMBEDDING_MODEL=gemini-embedding-001
   ```

   The key names are `GROQ_API_KEY` and `EMBEDDING_API_KEY`. We reduced repeated sampling from the app default of 20 runs to 10 before the pilot to match the report's cost estimate. The first pilot attempts used the app default of four parallel calls and hit Groq rate limits without saving a repeated-sampling session. We reduced concurrency from four to one for the retry and kept 10 runs per deck. Use these settings across pilot sites. After editing `.env`, restart the backend and reselect the planned algorithm in Admin.

2. Start the backend and frontend on localhost in separate terminals. On first setup, install Python 3.14 and Node.js, create a backend venv with `python3.14 -m venv .venv` from `backend/`, install requirements with `.venv/bin/python -m pip install -r requirements.txt`, and run `npm ci` from `frontend/`.

   ```bash
   # Terminal 1, from the project root
   cd backend
   .venv/bin/python -m uvicorn app.main:app --reload
   ```

   ```bash
   # Terminal 2, from the project root
   cd frontend
   npm run dev
   ```

3. Open [participant view](http://localhost:5173) and [admin Overview](http://localhost:5173/#admin) in separate tabs. Run the study prompt through all four algorithms before inviting participants to start. Check that the actual strategy, deck size, card ratings and both overall answers appear in **Sessions**. Keep the dry-run IDs out of the analysis. For embedding distance, confirm a successful Gemini response in the backend log. If a method fails, times out or produces a short deck, record what happened and resolve it before counting that run. Repeated sampling is the slowest arm and can hit Groq quotas or the frontend's five-minute card-loading timeout. If a request times out, check the admin and server log before retrying because the backend may still finish it.

## Participant order

Each participant completes four scored rounds, one per algorithm. The order follows a balanced 4×4 Latin square (Williams design) to spread practice, fatigue and carryover effects: across orders 1–4 each algorithm appears once in each round position and directly follows every other algorithm once. Order 1 matches the order the first participant (`A01-P001`) already completed, so that participant counts as tester 1. Testers 2–4 take orders 2–4. Tester 5 repeats order 1, which leaves order 1 used twice; report this imbalance.

A session takes about 30–45 minutes, mostly because repeated sampling can take several minutes to deal a deck. Offer a short break between rounds; the first participant reported fatigue by round 4.

The project member running the pilot assigns record numbers manually in the round log. The app generates a separate session ID for each deck. For example, `A01-P001` means:

- `A` is the project member's assigned letter. Agree on unique letters with the team before collecting data.
- `01` is that member's first data collection run. Their next run uses `A02`. Enter the combined code, such as `A01`, in the CSV's `site` column.
- `P001` means participant 001 in that run. Use `P002` for the next person. Enter the full code, such as `A01-P001`, in the `participant_code` column for all four rounds, alongside each round's app-generated `session_id`.

Collect no names, ages, genders, contact details or other personal details, and keep no list linking record numbers to identities. Use a shared allocation sheet to give successive participants their order as above. Continue where the team left off when someone starts another collection run. Report how many people completed each order.

| Order | Round 1 | Round 2 | Round 3 | Round 4 |
| --- | --- | --- | --- | --- |
| 1 | LLM | Verbalised | Repeated | Embedding |
| 2 | Verbalised | Embedding | LLM | Repeated |
| 3 | Embedding | Repeated | Verbalised | LLM |
| 4 | Repeated | LLM | Embedding | Verbalised |

Use this fixed prompt for all four rounds with every participant:

> I’m spending three days in Amsterdam and getting around by bike. I’m interested in small museums, especially places that tell stories about everyday life in the city. I’d like to stay within about 4 km of the city centre and spend up to €100 a day on food and activities.

On the confirmation screen, check for Amsterdam, three days, an activity of **museums**, a **4 km** limit and a **€100 daily budget**. Keep the interest in small museums about everyday life in the extra wishes field. Cycling is context for how the participant gets around. Keep it out of the activity filter, since the app searches for museum recommendations and has no bike routing. Use the same confirmed values in all four rounds.

## Run each session

1. Explain that participation is voluntary and that swipes and ratings will be stored under a record number. Ask the person to agree to take part, then explain that each round uses a different recommendation method. Keep the method names hidden during testing. Use the fictional trip prompt and leave personal details out of the app, round log and shared exports.
2. Before each deck, set **Algorithm for new decks** in the admin tab. After any server restart, check the selected algorithm again.
3. In the participant tab, start a new round with the study prompt and confirm the profile. Ask the participant to swipe on every card, then rate each card's appeal and surprise and mark whether they knew the place. Have them submit both overall 1–5 ratings for this round. If they reach the itinerary, the survey has already been saved. After each round, reload the participant tab to start the next one.
4. Tell every participant they may look up a place before rating it in any round. A brief lookup can help them understand what it is and how unusual it seems. Ask them to answer “already knew” based on whether they knew the place before the pilot, even if they learned about it during a lookup or saw it in an earlier round. In the round log, note which places they looked up when you know.
5. Verify the session in admin and record the saved session ID for that round. If someone stops early or a request fails, record the partial or failed round as such. Keep the participant code for any retry and identify which attempt to include.

## Export and combine

Use the [pilot data folder](pilot-data/README.md) to file exports by collection run. Keep setup and dry-run exports under `initial-testing/` and use the round log to identify scored sessions.

For each run, download **Overview → Download all cards as CSV** and save it under the collection run’s `raw/` folder, for example `A02/raw/A02-cards.csv`. Keep a companion `sessions.csv` in the collection run’s folder, with one row per round and this header:

```csv
site,participant_code,order,round,algorithm,session_id,status,notes
```

Use the stored strategy names `llm`, `verbalised_sampling`, `repeated_sampling`, and `embedding_distance`. Use `complete`, `partial`, or `failed` for status. Keep notes free of identifying details. Share the two CSVs with the project team through your agreed project storage. The exported app data includes all sessions, so filter the cards CSV to the mapped pilot session IDs before sharing or pooling it.

Join card rows to the round log on `session_id` and check for mismatched strategies or duplicate accepted sessions. Use one row per participant and algorithm for overall survey comparisons because the export repeats answers on each card. Compute per-deck mean surprise, keep rate (A1), and the share of rated cards with both surprise and appeal at least 4 (A4). Compare these and the two overall survey ratings across the four algorithms within participants (A5, repeated measures). Use participants with all four rounds complete for within-participant comparisons. Report how many people completed each method and how many completed all four rounds. Because every tester sees four decks from the same pool, note how often places repeat across a tester's decks. B2 measures the association between each method's novelty scores and human surprise. Treat B2 as exploratory in this small pilot, with cards grouped within participants.
