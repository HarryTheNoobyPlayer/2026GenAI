# Model evaluation (`eval/`)

Checks the LLM pipeline against the system and validity KPI targets in the planning document
(`Planning Documents/GenAI.pdf`, section 5: C1 ≥ 95%, C2 p95 ≤ 10 s, B3 ≥ 85%),
and compares models (Groq cloud vs local Ollama Qwen 1.7B / 4B).

## Commands

Run from `backend/`. The script loads the repo-root `.env` (`LLM_PROVIDER`, `LLM_MODEL`, `GROQ_API_KEY`, ...)
before importing the app, so switch models there or inline:

```bash
.venv/bin/python -m eval.run_eval --fake                       # offline: fake LLM + mock pool, all suites
.venv/bin/python -m eval.run_eval                              # all suites on the .env model
.venv/bin/python -m eval.run_eval --suite interpreter          # B3 only (16 calls)
LLM_PROVIDER=ollama LLM_MODEL=qwen3:1.7b .venv/bin/python -m eval.run_eval --suite interpreter
.venv/bin/python -m eval.run_eval --suite curation --strategies llm,verbalised_sampling,repeated_sampling
.venv/bin/python -m eval.run_eval --suite calibration --vs-repeats 5 --rs-runs 30
.venv/bin/python -m eval.run_eval --suite calibration --embedding  # also compare with embedding-distance novelty
.venv/bin/python -m eval.run_eval --pool osm --destination Lisbon   # real OSM pool (network unless cached)
```

| Option | Default | Meaning |
|---|---|---|
| `--suite` | `all` | one or more of `interpreter curation calibration` |
| `--strategies` | `llm,verbalised_sampling` | curation strategies; `repeated_sampling` is opt-in (REPEATED_SAMPLING_RUNS calls, default 20, per curate) |
| `--levels` | `low,medium,high` | novelty levels for curation |
| `--runs` / `--count` | 20 / 5 | curate() calls per strategy and level / places requested per call |
| `--vs-repeats` / `--rs-runs` | 3 / 20 | calibration: score_typicality repeats / pick_frequencies runs |
| `--embedding`, `--embedding-reference` | off, `auto` | calibration: add the embedding-distance signal; reference `preferences`, `centroid` or `auto` |
| `--pool`, `--destination` | `mock`, Amsterdam | candidate pool (mock is Amsterdam only) |
| `--seed` | 0 | seeds the fake LLM, calibration shuffles and the baseline curator's shuffle |
| `--out` | `eval/results/` | one JSON per run: `eval_<timestamp>_<provider>_<model>.json` |
| `--fake`, `--fake-invalid-rate` | off, 0.08 | offline fake client (`fake_llm.py`); share of deliberately invalid replies |

Rough call budget for a full default run: 16 (interpreter) + 2 strategies x 3 levels x 20 = 120 (curation)
+ 3 + 20 (calibration). Adding `repeated_sampling` to curation adds 3 x 20 x 20 = 1200 calls.

Fake mode only checks that the pipeline and the script work. Its numbers (latencies are about 0 s)
say nothing about a model.

## What the numbers mean

**Every suite: LLM calls by tag** (from `llm_client.CALL_LOG`, reset per suite; tags: `interpreter`,
`curator` = llm baseline, `verbalised_sampling`, `repeated_sampling`)

| Number | Definition | Target |
|---|---|---|
| C1 first-try valid rate | calls valid on the first attempt / calls where the model replied (an API error on the first attempt is counted in `api_errors` instead, since it says nothing about output validity) | >= 0.95 per tag |
| eventual success rate | calls with valid output after chat_json's retry / all calls | |
| mean attempts | 1.0 = never needed the retry | |
| C2 latency p50 / p95 | seconds per call, all attempts, failed calls included (`numpy.percentile`) | p95 <= 10 s |

**Interpreter (B3)**: `interpreter_cases.json` holds 16 labelled requests (DRAFT labels, please review).
- B3 field accuracy = correct fields / total fields (10 fields per request, `constraint_count` excluded).
  A failed call counts all 10 fields as wrong; `successful calls only` leaves failed calls out.
  Target >= 0.85 (planning document: below about 85%, use a bigger model or Groq).
- Per-field accuracy shows where a model struggles.
- Matching: destination and dates must contain every word of the label; activity_type, travel_style
  and extra_wishes match if either side's words contain the other's; numbers within 10% (min 0.5);
  lists as sets; companion_type exact. All case-insensitive and accent-free, with crude plural handling.
  Labels can be `{"any_of": [...]}` (null allowed) or `{"unstated": true}` (blank or "not specified").
  The rules are in `metrics.py`.

**Curation**: the same request (Amsterdam or `--destination`, 3 days, couple) and pool, `--runs` times
per strategy and level.
- C3 variety = unique places / total places delivered. Low means the same cards keep coming back.
  With the 15-place mock pool and rank banding each band has only 5 places, so VS/RS variety is capped.
- Fill rate = places delivered / places requested (failed runs deliver 0).
- e2e p50/p95 = wall time of a whole curate() call (for repeated_sampling that is 20 LLM calls).
  Flagged against the 10 s C2 target, since this is what the user waits for after interpreting.
- novelty_score mean (sd) [min, max] per level, and whether the mean rises low < medium < high.
  The llm baseline's scores are nominal constants (0.2 / 0.5 / 0.8), not measurements.

**Calibration** (is verbalised-sampling typicality meaningful?)
- Spearman(mean VS typicality, repeated-sampling pick frequency) over the pool. Positive = what the
  model says is typical matches what it actually picks (calibrated). Flagged pass if rho > 0; look at
  p too, since n is only the pool size (15 for mock).
- VS test-retest Spearman between repeats (each repeat sees a new candidate order): the noise level.
  Calibration rho can't be expected to beat this.
- Typicality distribution: sd, distinct values, share of the most common value, 5-bin histogram.
  `CLUSTERED` is printed when the per-repeat sd < 0.10 or distinct/n < 0.4, the known small-model risk
  (rank banding still fills bands, but the bands then mean little).

- `--embedding`: Spearman between embedding-distance novelty (`services/novelty/embedding_distance.py`)
  and VS novelty (1 - typicality) and RS novelty (1 - pick frequency). Informational, no target: it is
  a different construct (semantic distance, not typicality), so a low rho is a finding, not a failure.
  The eval profile states no interests, so the reference is the pool centroid. Needs an embedding
  model (`ollama pull nomic-embed-text`, or set `EMBEDDING_BASE_URL` / `EMBEDDING_MODEL`).

The summary ends with every pass/fail check; the JSON has all of the above plus per-case interpreter
output, pick counts per place and per-place typicality/frequency for further analysis.

## Files

- `run_eval.py`: CLI and the three suites
- `compare_algos.py`: runs all four strategies on one request and prints the places each picks with their scores, side by side (`python -m eval.compare_algos --help`)
- `metrics.py`: field matching, statistics, CALL_LOG aggregation (no app imports)
- `fake_llm.py`: offline client for `--fake`
- `interpreter_cases.json`: labelled requests (draft)
- `results/`: output (git-ignored)
- Test: `tests/test_eval_smoke.py`
