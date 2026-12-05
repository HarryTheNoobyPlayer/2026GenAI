# Swipe to Discover supervised pilot

Any project member can run this supervised pilot on their own computer with as many participants as they can recruit. The team can repeat it across different days and locations. Each person tries all four algorithms and rates each deck. The research question is which algorithm produces the highest perceived novelty and serendipity. Use the same code revision, settings and fictional trip scenario across runs.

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

We rotate the algorithms because round position can affect ratings. Participants may still be learning how to use the app in the first round, feel tired by the last round, or find a place less surprising after seeing it in an earlier deck. Across a full block of four participants, each algorithm appears once in each position and immediately follows each other algorithm once. This helps spread practice, fatigue, and carryover effects across the methods.

The project member running the pilot assigns record numbers manually in the round log. The app generates a separate session ID for each deck. For example, `A01-P001` means:

- `A` is the project member's assigned letter. Agree on unique letters with the team before collecting data.
- `01` is that member's first data collection run. Their next run uses `A02`. Enter the combined code, such as `A01`, in the CSV's `site` column.
- `P001` means participant 001 in that run. Use `P002` for the next person. Enter the full code, such as `A01-P001`, in the `participant_code` column for all four rounds, alongside each round's app-generated `session_id`.

Collect no names, ages, genders, contact details or other personal details, and keep no list linking record numbers to identities. Use a shared allocation sheet to give successive participants orders 1, 2, 3 and 4, then repeat. Continue where the team left off when someone starts another run. A partial block is fine. Report how many people completed each order.

| Order | Round 1 | Round 2 | Round 3 | Round 4 |
| --- | --- | --- | --- | --- |
| 1 | LLM | Verbalised | Embedding | Repeated |
| 2 | Verbalised | Repeated | LLM | Embedding |
| 3 | Repeated | Embedding | Verbalised | LLM |
| 4 | Embedding | LLM | Repeated | Verbalised |

Use the same prompt for every participant in this pilot batch:

> I’m spending three days in Amsterdam and getting around by bike. I’m interested in small museums, especially places that tell stories about everyday life in the city. I’d like to stay within about 4 km of the city centre and spend up to €100 a day on food and activities.

On the confirmation screen, check for Amsterdam, three days, an activity of **museums**, a **4 km** limit and a **€100 daily budget**. Keep the interest in small museums about everyday life in the extra wishes field. Cycling is context for how the participant gets around. Keep it out of the activity filter, since the app searches for museum recommendations and has no bike routing. Use the same confirmed values in all four rounds.

Label this batch `museums-4km` in the round log. If scored rounds already used the original prompt (“I’m visiting Amsterdam for three days and want to visit museums”), finish that batch with the original prompt and label it `museums-original`.

### Follow-up batch with broader activities

Finish any in-progress museum-only batch with its assigned prompt. For the follow-up, use the batch label `culture-4km` and this prompt for all four rounds:

> I’m spending three days in Amsterdam and getting around by bike. I’m interested in small museums, galleries, and arts centres, especially places that tell stories about everyday life in the city. I’d like to stay within about 4 km of the city centre and spend up to €100 a day on food and activities.

On the confirmation screen, set the activity to **museums, galleries, arts centres** and use **small museums, galleries, and arts centres about everyday life** for extra wishes. Keep the same destination, duration, distance and budget as the museum-only batch. Use the same confirmed values across all four algorithms for each participant.

The local pool check at 4 km returned 40 museum-category candidates for the museum-only activity. The broader activity returned 16 museum, 12 cultural, and 12 street-art candidates after trimming. Widening the museum-only radius to 6 km still returned 40 candidates in the museum category. The follow-up tests a more varied set of recommendations while holding the distance limit fixed.

## Run each session

1. Explain that participation is voluntary and that swipes and ratings will be stored under a record number. Ask the person to agree to take part, then explain that each round uses a different recommendation method. Keep the method names hidden during testing. Use the fictional trip prompt and leave personal details out of the app, round log and shared exports.
2. Before each deck, set **Algorithm for new decks** in the admin tab. After any server restart, check the selected algorithm again.
3. In the participant tab, start a new round with the study prompt and confirm the profile. Ask the participant to swipe on every card, then rate each card's appeal and surprise and mark whether they knew the place. Have them submit both overall 1–5 ratings for this round. If they reach the itinerary, the survey has already been saved. Reload the participant tab to start the next round.
4. Tell every participant they may look up a place before rating it in any round. A brief lookup can help them understand what it is and how unusual it seems. Ask them to answer “already knew” based on whether they knew the place before the pilot, even if they learned about it during a lookup or saw it in an earlier round. In the round log, note which places they looked up when you know.
5. Verify the session in admin and record the saved session ID for that round. If someone stops early or a request fails, record the partial or failed round as such. Keep the participant code for any retry and identify which attempt to include.

## Export and combine

Use the [pilot data folder](pilot-data/README.md) to file exports by prompt batch and collection run. Keep setup and dry-run exports under `initial-testing/` and use the round log to identify scored sessions in each batch.

For each run, download **Overview → Download all cards as CSV** and save it with the site code, for example `pilot-A01-cards.csv`. Keep a companion file such as `pilot-A01-sessions.csv`, with one row per round and this header:

```csv
site,participant_code,prompt_batch,order,round,algorithm,session_id,status,notes
```

Use the stored strategy names `llm`, `verbalised_sampling`, `repeated_sampling`, and `embedding_distance`. Use `complete`, `partial`, or `failed` for status. Keep notes free of identifying details. Share the two CSVs with the project team through your agreed project storage. The exported app data includes all sessions, so filter the cards CSV to the mapped pilot session IDs before sharing or pooling it.

Join card rows to the round log on `session_id` and check for mismatched strategies or duplicate accepted sessions. Use one row per participant and algorithm for overall survey comparisons because the export repeats answers on each card. Compute per-deck mean surprise, keep rate (A1), and the share of rated cards with both surprise and appeal at least 4 (A4). Compare these and the two overall survey ratings within participants (A5) for each prompt batch. Report how many people completed each method and all four. B2 measures the association between each method's novelty scores and human surprise. Treat B2 as exploratory in this small pilot, with cards grouped within participants.
