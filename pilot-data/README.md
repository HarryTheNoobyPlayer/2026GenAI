# Supervised pilot data

File exports directly under the collection run code, such as `A02/`. Each collection run has a `raw/` folder for original app exports and a `sessions.csv` round log that maps participant record numbers to the app’s session IDs. See [PILOT.md](../PILOT.md) for the fixed prompt, four-round protocol and round log format.

Keep setup checks and dry runs under `initial-testing/`.

## Status: data collection complete

All five testers completed all four rounds: 20 sessions, 180 rated cards, and every session marked `complete`.

| Collection run | Participant | Order | Notes |
| --- | --- | --- | --- |
| [A01](A01/README.md) | A01-P001 | 1 | Tester 1. Ran on 5 Dec, before the 7 Dec change that verifies places before dealing, so the pool held 40 places instead of 32 |
| A02 | A02-P001 | 2 | |
| B01 | B01-P001 | 3 | Looked up every place. Saved activity was "museums" in round 2 and "small museums" in the other rounds, and the extra-wishes wording varied |
| C01 | C01-P001 | 4 | |
| C01 | C01-P002 | 1 | Tester 5. Repeats order 1, so order 1 is used twice |

Every session's export matches its round log: the strategy logged in the app is the algorithm in the round log. All 20 sessions used `qwen/qwen3.8-27b` on Groq, the Overpass data source and rank banding, with Amsterdam and 7 constraints. Each tester saw only 24 or 25 distinct places across their 36 cards, because all four decks are dealt from the same pool.

Give each fresh export a distinct filename and preserve its original contents. An app export can contain sessions from several collection runs. Filter to the session IDs in the corresponding round log and use each session ID once when joining exports.
