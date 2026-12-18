# Constraint-ladder simulation (`simulation/`)

> **Archived (Dec 2026).** This simulation is incomplete: repeated sampling was never fully
> run, and the design predates the final within-subjects study. Niek, who was in charge of it,
> has left the team. It is not used in the report. See [../README.md](../README.md). The
> commands below assume the folder is at `backend/simulation/`; move it back there to run them.

**Question:** how does the number of constraints a traveller states change the novelty
of the deck each of the four novelty algorithms deals?

Self-contained: it imports the app's pipeline (`overpass_pool`, `osm_pool`, `novelty`,
`interpreter.count_constraints`) and changes none of its files. Nothing goes into the app's
SQLite database.

## Design

| | |
|---|---|
| Families | 3 cities (Amsterdam; Lisbon, Portugal; Ghent, Belgium) x 3 themes (museums, food, parks) = 9 travellers with fixed true preferences |
| Ladder | C2 destination + dates, C3 + activity, C4 + indoor/outdoor, C5 + distance 2 km, C6 + companion (hard constraints first) |
| Strategies | `llm` (control), `verbalised_sampling`, `repeated_sampling` (10 runs), `embedding_distance` |
| Data | live Overpass pools (cached in `backend/.osm_cache/`), real LLM (`.env`: Groq) and Gemini embeddings |
| Objective novelty | from OSM, strategy-independent: `o = 1 - 0.5*notable - 0.5*min(1, log(1+fame)/log(1+p99))` |
| Simulated testers | rule-based model in `users.py`, parameters in `config.USER_PARAMS`, varied in `config.SENSITIVITY` |

## Run

Commands are for macOS/Linux; on Windows use `.venv\Scripts\python`.

```bash
cd backend
.venv/bin/python -m simulation.collect --pools-only          # pools only, no keys
.venv/bin/python -m simulation.collect --rs-runs 10          # all strategies; stops a strategy at a daily quota
.venv/bin/python -m simulation.collect --strategies repeated_sampling --rs-runs 10 --wait-on-quota
                                                                 # waits for Groq's rolling 24 h token window instead
.venv/bin/python -m simulation.analyse                       # offline: summary.json, tables, figures
SIM_EXCLUDE=repeated_sampling .venv/bin/python -m simulation.analyse   # leave an algorithm out (report: future research)
.venv/bin/python -m simulation.report                        # Word report from summary.json
```

`collect` is resumable: finished (profile, strategy) entries are skipped, failed ones are retried
on the next run. Levels run in the order C2, C3, C5, C4, C6 (`--level-order`), most informative first.
`throttle.py` waits out per-minute 429s and detects daily quotas; `embed_cache.py` embeds each text
once (Gemini's free tier allows 1,000 texts a day).

Free-tier budget: Groq allows 200,000 tokens a day per account (llm ~5.5k tokens per deck,
verbalised_sampling ~3k, repeated_sampling ~23k with 10 runs).

## Output (`simulation/results/`)

- `raw/pools.json` - every profile's pool funnel and its 40 places with objective novelty and relevance
- `raw/strategy_<name>.jsonl` - per profile: the strategy's pool scores (or the llm deck), time, LLM calls
- `summary.json` - by-level means with family-bootstrap CIs, within-family slopes, slope differences
  vs the llm control, sensitivity analysis, power analysis
- `tables/*.csv`, `figures/*.png`
- `Constraints_and_Novelty_Simulation_Report.docx` - the research report (`simulation.report`)

## Caveats

**Note (9 Dec 2026).** The report (dated 4 Dec) assumes the earlier design: a between-subjects
study with 20 testers, 5 per algorithm, writing their own requests. The final study is within-subjects
(5 testers, all four algorithms each) on one fixed scenario (`PILOT.md`), so the constraint-count
confounder and the power analysis for 5 sessions per algorithm no longer apply to it. The report also
covers three algorithms only; repeated sampling was left to future research.

Simulated testers only translate deck properties into ratings under stated assumptions; they are not
evidence about real people. The algorithmic results (pool funnel, deck novelty, score validity) are
measured on real data with the real model.
