# Novelty algorithms: technical implementation

Swipe to Discover compares four novelty algorithms: an LLM control and three algorithms that measure a novelty score for every place. All four run at the same step of the pipeline (step 4, Curate), receive the same pool of up to 40 verified places, and deal the same deck: 9 cards, 3 low, 3 medium and 3 high novelty, shuffled. Only the way novelty is judged differs.

| Algorithm | Module | How novelty is judged | Measured score |
| --- | --- | --- | --- |
| `llm` (control) | `llm_curator.py` | The LLM picks places for a level described in words | No: nominal 0.2 / 0.5 / 0.8 per band |
| `verbalised_sampling` | `verbalised_sampling.py` | The LLM states how typical each place is; novelty = 1 − typicality | Yes |
| `repeated_sampling` | `repeated_sampling.py` | A plain LLM picker runs N times; novelty = 1 − pick frequency | Yes |
| `embedding_distance` | `embedding_distance.py` | Cosine distance between a place and the traveller's stated interests | Yes |

All modules live in `backend/app/services/novelty/`. The study protocol is in [PILOT.md](PILOT.md).

## Contents

1. [Strategy interface and switching](#1-strategy-interface-and-switching)
2. [Shared machinery](#2-shared-machinery)
3. [Control: `llm`](#3-control-llm)
4. [Verbalised sampling](#4-verbalised-sampling)
5. [Repeated sampling](#5-repeated-sampling)
6. [Embedding distance](#6-embedding-distance)
7. [Side-by-side comparison](#7-side-by-side-comparison)
8. [Known limitations and evidence](#8-known-limitations-and-evidence)

## 1. Strategy interface and switching

Every strategy is a Python module that exposes:

- `curate(profile, pool, novelty_level, count) -> list[Place]`: required. Returns up to `count` places for one level.
- `novelty_scores(profile, pool) -> dict[place_id, float]`: optional. A score from 0 (typical) to 1 (novel) for every place in the pool. Having this function is what makes a strategy score-based.
- `SUMMARY`: optional one-line description shown in the admin panel's strategy picker.

The router in `services/novelty/__init__.py` maps names to modules in `_MODULES` and exposes `curate()`, `curate_mixed()` and `score_pool()`. Each accepts `strategy=<name>` to run one strategy for a single call; otherwise the active strategy is used.

The server starts with `NOVELTY_STRATEGY` from `.env` (default `llm`). The admin panel switches it at runtime (Overview → "Algorithm for new decks", `PUT /admin/strategy`, `set_active()`). The switch is held in memory, so a backend restart goes back to `.env`. Every session row logs the strategy that dealt it, with pool size, requested count, banding mode, LLM provider, model and data source.

To add a strategy: create the module, register it in `_MODULES`, then pick it in the admin panel or `.env`.

## 2. Shared machinery

The three score-based algorithms share one path from scores to a deck. The control takes its own path. `curate_mixed()` chooses the path by checking whether the module has `novelty_scores()`.

```mermaid
flowchart TD
    A["POST /cards<br/>novelty_level = mixed, count = 9"] --> B["pool_filter: hard constraints,<br/>relevance rank, Google check, trim to 40"]
    B --> C{"strategy has<br/>novelty_scores()?"}
    C -- "yes: verbalised, repeated, embedding" --> D["novelty_scores(): one score per place"]
    D --> E["banding.select_mixed(): rank into thirds,<br/>take 3 per band"]
    E --> F["banding.to_places(): card keeps<br/>its band and raw score"]
    C -- "no: llm control" --> G["curate() once per level<br/>on places not yet picked"]
    G --> H["card gets nominal score<br/>0.2 / 0.5 / 0.8"]
    F --> I["shuffle deck, log session and cards"]
    H --> I
```

### Input: the pool

Every algorithm receives the same pool. `pool_filter.py` applies the hard constraints (destination, distance, activity type, indoor/outdoor, budget), ranks candidates by relevance to the profile, keeps the top 80, drops places that fail the Google Places check and trims to 40. No place type may exceed 40% of the pool. Each pool entry carries `id`, `name`, `category`, `description`, `address`, `tags`, `lat` and `lon`.

### Dealing a deck: `curate_mixed()`

`POST /cards` defaults to `novelty_level: "mixed"`, and the frontend sends `count = 9`.

- **Score-based strategies** call `novelty_scores()` once for the whole pool, band the scores with `banding.select_mixed()` and build cards with `banding.to_places()`. One scoring pass serves all three levels.
- **The control** calls `curate()` once per level, on the places not yet picked, so no place appears twice in a deck.
- **Both:** `split_count()` divides `count` evenly over low, medium and high; a remainder goes to randomly chosen levels. The deck is shuffled before it is returned, so card position does not reveal the level.

`curate()` with a single level is still available for one-level requests and the eval script, but the study only uses `curate_mixed()`.

### Banding (`banding.py`)

`NOVELTY_BANDING` selects how scores become levels:

| Mode | Rule | Effect |
| --- | --- | --- |
| `rank` (default, used in the study) | Sort places by score and split them into thirds; low = least novel third. Ties are broken randomly. | Every band holds about a third of the pool (about 13 of 40), even when a model clusters its scores. |
| `fixed` | low < 0.4 ≤ medium < 0.7 ≤ high | A band can be empty, so a deck can come out short. |

A band is never padded from another band. A short band gives a short deck, which shows up as a lower fill rate.

### Logged score

Each card stores its band as `novelty_level` and its raw score as `novelty_score`, clipped to 0–1 and rounded to 3 decimals. The score is the input to the B2 check: the Spearman correlation between `novelty_score` and the user's surprise rating.

### LLM calls: `chat_json()`

All LLM-based strategies call `llm_client.chat_json()`. It sends a system prompt and a user prompt, strips `<think>` blocks and markdown fences, parses the JSON and runs a strategy-specific validator. If the output is invalid, the model is shown its reply and the error and asked again, once by default. API errors (rate limits, 5xx) are left to the SDK's own retries. Qwen 3's thinking mode is switched off. Every call is logged with first-try success, attempts and latency for the eval suite.

### Prompt hygiene shared by the LLM strategies

- **Shuffled candidates.** The pool arrives sorted by relevance, and LLM rankers favour items by position (Hou et al. 2023). Every prompt shuffles the candidates first.
- **Short keys.** Place ids are replaced by `c1`, `c2`, … and mapped back afterwards. This saves tokens and makes invented ids easy to reject.

## 3. Control: `llm`

**Idea.** The baseline any LLM travel app would use: tell the model which kind of place is wanted ("popular", "pleasant surprises", "unusual/niche") and let it pick. Novelty is not measured.

**What the model sees.** One JSON message per level:

- `trip_profile`: destination, dates, activity type, travel style, companion type, indoor/outdoor, time of day, extra wishes.
- `novelty_level`: `low` (popular picks), `medium` (pleasant surprises) or `high` (unusual/niche).
- `count`: how many places to pick.
- `candidates`: `{id, name, category}` per place. **No description or tags are sent.** The model judges each place from its name and category alone.

**What it returns.** A bare JSON array of candidate keys, for example `["c4", "c1"]`.

**Validation.** The reply must be a list of exactly `min(count, pool size)` keys, all known and all different. Anything else triggers the one retry; a second failure raises an error and the deck is not dealt.

**Calls and settings.** 3 calls per deck (one per level), run one after another. Temperature 0.7, `max_tokens` 200, no JSON mode (the reply is an array, not an object).

**Score.** Every card gets the nominal score of its band, from `NOMINAL_NOVELTY_SCORE`:

| Band | `novelty_score` |
| --- | --- |
| low | 0.2 |
| medium | 0.5 |
| high | 0.8 |

These are constants, not measurements. They cannot be used as evidence for B2.

**Failure modes.** An invalid reply after the retry, or an API error, fails the whole deck (HTTP 502).

## 4. Verbalised sampling

**Idea.** Ask the model to state, for every place, how likely a standard recommender would be to list it. That is verbalised sampling (Zhang et al. 2025): the model states a probability for each option instead of picking one. A high probability means a typical recommendation; a low one means an unusual place.

```
typicality = P(a standard travel recommender or guidebook includes this place
               in a top-10 list for this traveller and destination)
novelty    = 1 − typicality
```

The typicality definition is the same quantity repeated sampling estimates by counting picks. The two strategies can therefore be compared for calibration; change both together if the definition changes.

**What the model sees.** One JSON message for the whole pool:

- `trip_profile`: destination, dates, activity type, travel style, companion type, indoor/outdoor, time of day, budget per day, extra wishes. Empty fields are left out.
- `candidates`: `{key, name, category, description, tags}` per place, with the description cut to about 100 characters at a word boundary.

The system prompt anchors the scale (1.0 = virtually every guide lists it, 0.5 = a coin flip, 0.0 = virtually no guide lists it). It says the probabilities are independent and need not sum to 1, asks for two decimals and distinct values, and says the candidate order is random. **The prompt never mentions the requested novelty level**, so the measurement does not depend on the experimental condition.

**What it returns.** A JSON object `{"scores": {"c1": 0.83, "c2": 0.07, …}}`.

**Validation.**

- Every value must be a finite number from 0.0 to 1.0; any invalid value rejects the reply.
- Unknown keys are ignored with a warning.
- At least 90% of the candidates must be scored (`MIN_COVERAGE = 0.9`). Places left unscored in an otherwise valid reply are dropped from the deal.

**Calls and settings.** 1 call per deck. Temperature 0.2, JSON mode on, `max_tokens` = max(200, 40 + 14 × candidates), which is 600 for a 40-place pool.

**Logging.** Each call logs the distribution of typicality values (min, quartiles, max, mean, SD, number of distinct values, a 5-bin histogram), because small models are often poorly calibrated and tend to cluster their scores.

**Failure modes.** An invalid reply after the retry, or an API error, fails the deck.

## 5. Repeated sampling

**Idea.** Measure what the model actually does instead of what it says. A plain picker prompt ("pick the k places you would most recommend", with no mention of novelty) runs N times at a high temperature. Places the model picks often are its habitual, typical recommendations; places it rarely or never picks are novel.

```
pick_frequency = runs in which the place was picked / successful runs
novelty        = 1 − pick_frequency
```

**What the model sees in each run.**

- `trip_profile`: the same fields as verbalised sampling, empty ones left out.
- `k`: how many places to pick.
- `candidates`: `{key, name, category, description}` per place, the description cut to about 100 characters. No tags.

**The candidate order is shuffled independently for every run**, so position bias averages out instead of looking like typicality. All N orders are drawn before any call is sent, so a seeded random generator gives reproducible runs regardless of thread timing.

**What it returns.** A JSON object `{"picks": ["c3", "c7", …]}` with exactly k distinct, known keys.

**Settings (env).**

| Variable | Default | Study value | Meaning |
| --- | --- | --- | --- |
| `REPEATED_SAMPLING_RUNS` | 20 | 10 | Runs (LLM calls) per deck |
| `REPEATED_SAMPLING_K` | 10 | 10 | Places per run; effective k = min(K, max(1, pool size ÷ 3)) |
| `REPEATED_SAMPLING_CONCURRENCY` | 4 | 1 | Parallel LLM calls |

Temperature is fixed at 0.9, JSON mode is on and `max_tokens` is 200 per run. For a 40-place pool the effective k is min(10, 13) = 10, so 10 runs make 100 picks spread over 40 places.

**Partial failures.** A run whose reply is still invalid after its retry is skipped, and the frequencies are computed over the successful runs. If fewer than half the runs succeed, the deck fails. An API error cancels the queued runs and fails the deck.

**Score granularity.** With 10 successful runs the score moves in steps of 0.1, so many places share a score. Every place that is never picked scores exactly 1.0. Rank banding breaks ties randomly, so if more than a third of the pool is never picked, the high band is a random draw from those never-picked places.

**Cost.** About 23,000 tokens per deck with 10 runs, against a Groq free-tier limit of 200,000 tokens a day: fewer than ten decks a day. On the per-minute limit, runs wait for rate-limit back-off; that is why the study uses concurrency 1 and why the frontend waits up to 5 minutes for a deck.

## 6. Embedding distance

**Idea.** No LLM in the loop. Each place and the traveller's stated interests are turned into embedding vectors, and a place's novelty is how far its meaning is from what the traveller asked for.

```
novelty = clip(1 − cos(place vector, reference vector), 0, 1)
```

**Texts embedded.**

- Place: `name. category. description. tags`, joined with `. `, empty parts left out. The description is not truncated.
- Preferences: `activity_type. travel_style. extra_wishes`. For the study scenario this is the activity (museums) plus the extra wishes about small museums on everyday life.

**Reference vector.**

| `reference` | Vector | Meaning of novelty |
| --- | --- | --- |
| `auto` (default) | Preferences if the profile states any interest, else the centroid | As below |
| `preferences` | The embedded preference text | Far from what the traveller asked for |
| `centroid` | The mean of all place vectors | Unlike the rest of the pool |

All vectors are normalised to unit length before the dot product, and an all-zero vector raises an error.

**Embedding providers.**

| `EMBEDDING_PROVIDER` | Endpoint | Model | Key |
| --- | --- | --- | --- |
| `gemini` (default, used in the study) | Google AI Studio `batchEmbedContents`, 60 s timeout | `GEMINI_EMBEDDING_MODEL`, default `gemini-embedding-001` | `EMBEDDING_API_KEY` |
| `openai` | Any OpenAI-compatible endpoint, e.g. Ollama | `EMBEDDING_MODEL`, default `nomic-embed-text` | `EMBEDDING_API_KEY` (any value for Ollama) |

**Calls.** 0 LLM calls and 1 embedding request per deck, with 41 texts for a 40-place pool (40 places + 1 preference text). The live app does not cache embeddings; only the archived simulation did. Gemini's free tier allows 1,000 embedded texts a day, which is about 24 decks.

**Failure modes.** `curate()` falls back to the centroid reference if scoring fails, but **`curate_mixed()`, which deals every study deck, calls `novelty_scores()` directly and has no fallback.** A Gemini error therefore fails the deck. A wrong number of returned vectors also raises an error.

## 7. Side-by-side comparison

| | `llm` (control) | `verbalised_sampling` | `repeated_sampling` | `embedding_distance` |
| --- | --- | --- | --- | --- |
| LLM calls per deck | 3 | 1 | N (10 in the study) | 0 |
| Embedding requests per deck | 0 | 0 | 0 | 1 (41 texts) |
| Temperature | 0.7 | 0.2 | 0.9 | n/a |
| Place fields shown | name, category | name, category, description (≈100 chars), tags | name, category, description (≈100 chars) | name, category, description, tags |
| Told the target level | Yes | No | No | No |
| Measured per-place score | No | Yes, continuous | Yes, steps of 1/N | Yes, continuous |
| Valid for B2 | No | Yes | Yes | Yes |
| Seconds per deck (archived simulation, Groq free tier, incl. waits) | 64 | 28 | not measured | 1 |
| Tokens per deck (archived simulation README) | ≈5,500 | ≈3,000 | ≈23,000 | embedding quota only |
| Main risk | Popularity bias | Poor calibration | Slow, costly, many ties | Measures relevance, not obscurity |

## 8. Known limitations and evidence

The evidence below comes from the constraint simulation, now archived in `archive/simulation/` (report dated 4 Dec 2026). It is incomplete and is not used in the report (see [archive/README.md](archive/README.md)), so treat these figures as background. It ran the control, verbalised sampling and embedding distance on 45 real pools with the study model, and measured each place's objective novelty from OSM data (Wikipedia link and number of translated names). Repeated sampling was not simulated because of the token quota.

**Control.**

- It favours well-known places even when asked for unusual ones. Its decks were less novel than the pool they came from at every constraint level (deck minus pool: −0.15 at 2 constraints, −0.12 at 6).
- It sees only names and categories, so its picks for "unusual" rest on the model's prior knowledge of a name.
- Its nominal scores carry no per-place information and must be left out of B2.

**Verbalised sampling.**

- It tracked obscurity at every constraint level. Its high band was 0.27–0.32 more novel than its low band, and its score correlated with objective novelty at ρ = 0.36–0.40.
- Calibration still depends on the model. The per-call score distribution in the backend log is the first place to check for clustering.

**Repeated sampling.**

- It has no simulation evidence, so whether verbalised and repeated sampling rank places alike is untested. `eval/run_eval.py --suite calibration` compares the two scores directly.
- With 10 runs, ties among never-picked places make the high band partly random (see section 5).

**Embedding distance.**

- It measures distance from the stated interests, not how well known a place is. In the simulation its high band was *less* novel than its low band (separation −0.08 to −0.17), and its score correlated negatively with objective novelty (ρ = −0.22 once an activity was stated).
- Once interests are stated, its scores lie close together (SD 0.02, against 0.22 for verbalised sampling), so its bands rest on very small differences.
- Its reference changes with the profile: the pool centroid when no interest is stated, the preference text otherwise. All study decks use the preference text because the fixed scenario states an activity.

**All score-based strategies.**

- Rank banding always fills three equal bands, even when the pool has little spread in novelty. "High" means "most novel third of this pool", not novel in absolute terms. With a 40-place pool of museums matching the request, the high band may never reach places that feel strange, which limits how surprising high-band cards can be.
- Every deck draws from the same pool, so a tester's four decks can repeat places. Each of the five pilot testers saw only 24 or 25 distinct places across their 36 cards.

## References

- Hou, Y. et al. (2023). *Large Language Models are Zero-Shot Rankers for Recommender Systems*. Position bias in LLM rankers; cited in the control and repeated-sampling modules.
- Zhang, J. et al. (2025). *Verbalized Sampling*. The model states a probability per option; cited in `verbalised_sampling.py`.

Source files: `backend/app/services/novelty/` (`__init__.py`, `banding.py`, `llm_curator.py`, `verbalised_sampling.py`, `repeated_sampling.py`, `embedding_distance.py`), `backend/app/services/llm_client.py`, `archive/simulation/results/Constraints_and_Novelty_Simulation_Report.pdf` (archived).
