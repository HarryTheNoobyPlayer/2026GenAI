# Swipe to Discover: Comparing Novelty Algorithms for AI-Curated Travel Recommendations

*Iwan · Owen · Steven — 4036GENAIY 2026–27 S1 — Research Project Report*
*Repository: [2026GenAI](https://github.com/HarryTheNoobyPlayer/2026GenAI)*

## Abstract

Travel recommenders tend to suggest places a visitor already knows. *Swipe to Discover* is a swipe-based tool that mixes familiar and unusual places, all verified against real data. In a pilot, five participants rated Amsterdam museum decks from four novelty algorithms. Verbalised sampling produced the highest perceived novelty and best matched participants' surprise, while direct LLM selection was rated slightly more serendipitous because its picks were more appealing.

---

## 1. Project Aims (a)

A traveller who asks for Amsterdam museums may already know the Anne Frank House, and asking for “hidden gems” still leaves a recommender or large language model (LLM) to guess what will feel new to them. Travel recommenders favour popular attractions over lesser-known ones (Rahmani et al., 2022), so even excellent suggestions can offer few new ideas.

*Swipe to Discover* supports travellers between choosing a destination and settling on an itinerary, particularly repeat visitors who have seen the major sights and want to find a new theme for their trip. Its creative task is ideation and exploration: a suggestion such as the Houseboat Museum can prompt a question the traveller had never thought to search for. The tool turns a short description into a profile the traveller can correct, filters places against their requirements and presents nine suggestions one at a time, three at each predicted novelty level (low, medium and high). Familiar places give a point of comparison, while unexpected ones can change what the traveller wants to explore. They keep or skip each with a swipe, then build an itinerary from their choices. In the terms of the project brief, this is exploration support: the tool suggests possibilities the traveller has not considered and leaves the creative decisions to them. Because skipping a card costs nothing, they can consider an unfamiliar place without committing to it. The places they keep become the material for a trip they shape themselves.

We compare four ways of selecting that mix, distinguishing how new suggestions feel from how often a surprise is also appealing. Our research question is:

**Which novelty algorithm produces the highest user-perceived novelty and serendipity in AI-curated travel recommendations?**

---

## 2. Background Research (b)

### 2.1 Similar existing systems (b.i)

Existing AI trip planning falls into three approaches (Table 1), none of which offers novelty as an explicit setting.

**Table 1.** Existing approaches to AI-assisted trip discovery.

| Approach | Examples | Activity supported and technique | Intended users | Limitation relative to this project |
|---|---|---|---|---|
| General-purpose LLM chatbots | ChatGPT, Gemini, Claude | Free-text itinerary generation from training data, sometimes with web search | General public | Places are not verified against current data and may be closed or fabricated; constraints are often violated; suggestions converge on well-known sights |
| Planners embedded in booking platforms | Trip.com TripGenie, Booking.com AI Trip Planner, Expedia Romie | LLM assistant that suggests destinations and itineraries within the platform | The platform's customers | Recommendations are drawn from bookable inventory and favour popular listings; no control over novelty |
| Dedicated AI trip planners | Mindtrip, Layla | LLM chat over a points-of-interest database, with maps and booking links | Leisure travellers planning a complete trip | Optimised for a complete and correct plan rather than for discovery |

Chatbots are the most common and most flexible approach, but their output is unverified: on the TravelPlanner benchmark, GPT-4 met all constraints in only 0.6% of plans (Xie et al., 2024). Booking platforms draw on their own listings, which biases them towards popular places, and dedicated planners such as Mindtrip aim at a complete plan rather than at discovery.

Our system adds three things these approaches lack: LLM curation of real places verified against OpenStreetMap and Google Places, hard constraints enforced in code, and a deliberate mix of familiar and unfamiliar places whose perceived novelty is measured. The chatbot approach is also our baseline: the `llm` control asks the model for low-, medium- and high-novelty places, as a traveller might ask ChatGPT, but chooses from the same verified pool as the other algorithms and sees only names and categories.

### 2.2 Useful resources and licensing (b.ii)

No models were trained for this project; all resources used are pre-trained or publicly available (Table 2).

**Table 2.** Resources and their licences.

| Resource | Purpose | Licence / terms |
|---|---|---|
| OpenStreetMap via Overpass API, Photon, Nominatim | Place data and geocoding | ODbL 1.0 (attribution, share-alike); public-instance usage policies |
| Wikidata (identifiers in OSM tags) | Marking places that have a Wikipedia or Wikidata link, used to mix well-known and obscure places in the candidate pool | CC0 |
| Google Places API (Text Search) | Verifying that a place exists, is open, is well rated and fits the budget | Google Maps Platform Terms |
| Qwen (`qwen/qwen3.8-27b`) via Groq | Interpreter, curators, itinerary | Apache 2.0; Groq API terms |
| Gemini `gemini-embedding-001` | Embedding distance | Gemini API terms |
| FastAPI, Uvicorn, Pydantic, NumPy, SciPy, httpx, OpenAI SDK, React, Vite | Backend and frontend | MIT / BSD / Apache 2.0 |

OpenStreetMap data is used under ODbL 1.0 and credited in the application. Google Places is used under the Google Maps Platform Terms (Google, 2026).

### 2.3 Research literature (b.iii)

#### 2.3.1 Creativity and the Wundt curve

The Wundt curve describes an inverted-U relationship between how novel or intense a stimulus is and how pleasant it feels (Berlyne, 1971). Applied to travel, a familiar suggestion attracts little attention and a very unfamiliar one is hard to connect to the trip; in between, the traveller may recognise enough to become curious.

Saunders and Gero (2001) model curiosity in a design agent that evaluates novelty against its own previous experience. Likewise, a museum that a model rarely selects may be familiar to a local: the algorithm estimates novelty, but the traveller judges it.

#### 2.3.2 Novelty, serendipity and LLM bias

Kaminskas and Bridge (2017) review how recommenders measure novelty, for example by whether the user already knows an item. Kotkov et al. (2016) find novelty, unexpectedness and relevance recurring across definitions of serendipity. We use serendipity to mean finding something unexpected that the traveller would like to explore.

A local history museum may be new to a traveller yet still an obvious suggestion; the Houseboat Museum may surprise them yet be skipped. Only a surprise that makes them want to visit counts as serendipitous.

LLMs add their own biases. As rankers, their choices are swayed by item popularity and position in the prompt (Hou et al., 2024), and a preference for familiar responses in training feedback makes their outputs less varied (Zhang et al., 2025). Obvious museums reveal little about what a particular traveller would find surprising.

We therefore asked separately whether participants already knew each place, how surprising it was and how appealing, and counted an appealing surprise when both ratings were at least 4 out of 5.

### 2.4 Design choices

*Swipe interface.* Larger sets of good recommendations do not necessarily increase satisfaction, because they are harder to choose from (Bollen et al., 2010). A swipe deck shows one place at a time and asks for one keep-or-skip decision. Sequential presentation leads people to evaluate each option as a whole (Basu & Savani, 2019), which suits a study that needs an independent judgement of each place, and the gesture is familiar from dating and travel-inspiration apps. It lowers commitment to the chosen option (Mogilner et al., 2013), so we rate every card rather than one final choice. Binary feedback takes less effort than finer scales (Sparling & Sen, 2011) but carries less information (Kluver et al., 2012), which the 1–5 ratings after the swipe recover.

*Novelty in itinerary planning.* Novelty is a central travel motive that partly explains why tourism is enjoyable (Mitas & Bastiaansen, 2018), and it can drive satisfaction, loyalty and perceived value (Blomstervik & Olsen, 2022). Recommenders work against this by over-exposing popular venues (Rahmani et al., 2022). Following the inverted U (Section 2.3.1), each deck therefore mixes low, medium and high novelty rather than maximising it. These findings are destination-level; we found no study that tests novelty in itinerary planning directly.

---

## 3. Implementation (c)

### 3.1 Project type and resources used (c.i–ii)

The project is a proof-of-concept that doubles as a research instrument: a working application in which the novelty algorithm can be swapped without participants knowing. No model was trained or fine-tuned; the contribution is combining pre-trained models with public data. We wrote the prompts for the interpreter, curators and itinerary generator; every reply is parsed as JSON and validated, with one retry on failure. Card descriptions are built in code from OpenStreetMap tags (type, artist, street, year, inscription, opening hours), so the LLM cannot fabricate details, and the Google Places check is designed to ensure every card is a real, open place that meets the trip's constraints.

Free-tier limits shaped the design: Groq's 8,000 tokens per minute set the pool at 40 places, and the Places quota of 100 requests a day required a disk cache. Everything ran on our laptops, and the LLM provider (Groq, a local Ollama instance or OpenCode Go) is a single setting.

### 3.2 System implementation (c.iii)

A FastAPI backend and a React frontend share a SQLite database that logs every session, card, swipe and rating. Each request passes through seven stages.

*Interpretation.* The LLM turns the free-text request into a trip profile of hard constraints (destination, dates, budget, distance, activity type, indoor/outdoor) and soft preferences, which the user checks and corrects (Figure 1).

*Data retrieval.* One cached Overpass query returns every named place of the supported OpenStreetMap types within 6 km of the centre (about 4,500 in Amsterdam). Each type is capped at 30 places, mixed from well-known, Wikipedia-linked and unlinked places, so the pool spans famous to obscure before any novelty algorithm runs.

*Constraint filtering.* Hard constraints are enforced in code. A single cached LLM call maps the activity to fitting place types, so every algorithm receives the same pool, and the 80 most relevant places are kept.

*Verification.* Google Places removes places that have no matching listing, are closed, are rated below 3.5 (with at least 10 reviews) or are over budget. The rest are trimmed to at most 40, with no type above 40%; the museum request matched museums and galleries, so the pilot pool held 32 places, 16 of each.

*Curation.* The active algorithm deals nine cards, three per novelty level, in random order (Section 3.3).

*Interaction and itinerary.* Participants swipe to keep or skip each card (Figure 2), then rate every card (Figure 3); neither the level nor the algorithm is shown. The LLM arranges the kept places into a timed schedule and rejects any reply that adds a place the user did not keep (Figure 4). An admin panel switches the algorithm between rounds and exports the data.

![Profile confirmation screen for the study prompt.](figures/fig1_profile-confirm.png)

**Figure 1.** Profile confirmation for the study prompt. The participant can correct any field before the deck is dealt.

![A swipe card.](figures/fig2_swipe-card.png)

**Figure 2.** A swipe card. The description is built from OpenStreetMap tags, and the link opens the place in Google Maps.

![The rating screen.](figures/fig3_rating-screen.png)

**Figure 3.** The rating screen, shown for every card after the deck has been swiped.

![A generated itinerary.](figures/fig4_itinerary.png)

**Figure 4.** The first day of an itinerary generated from the kept places.

### 3.3 Novelty algorithms (c.iii)

All four methods curate the same filtered pool of up to 40 places. The control only selects (`curate()`); the others first score the whole pool (`novelty_scores()`). Before every LLM call the candidates are shuffled and given short identifiers, which are validated and mapped back to the original places.

#### 3.3.1 LLM control (`llm`)

The control tests direct prompting: one call per band asks for popular picks, pleasant surprises or unusual places, given the trip profile and each candidate's name and category. Earlier picks are removed before the next call, so every card is unique. Its logged scores (0.2, 0.5 and 0.8) only encode the band.

#### 3.3.2 Verbalised sampling

Following verbalised sampling (Zhang et al., 2025), the model states in one call, for each candidate, the probability that it would appear in a typical top-ten list for this traveller, given names, categories, short descriptions and tags. Each answer must give a known identifier and a value from 0 to 1, and novelty is one minus that value. The estimates are independent per place, not shares of a total.

#### 3.3.3 Repeated sampling

Repeated sampling estimates typicality from the model's actual choices: ten runs of a prompt asking for suitable places, each with a fresh shuffle and each selecting up to ten places (at most a third of the pool, rounded down). Novelty is one minus the share of successful runs that picked the place, so places never picked all score 1.0 and ties are common. Runs were sequential because early pilot attempts hit provider rate limits.

#### 3.3.4 Embedding distance

Embedding distance is the only algorithm without an LLM call. Gemini `gemini-embedding-001` embeds each place (name, category, description and tags) and the traveller's activity, travel style and extra wishes; a place's novelty is its cosine distance from the traveller vector, a distance-based notion of novelty (Kaminskas & Bridge, 2017), or from the pool centroid if the profile states no interests. Scores are banded in thirds, like the other score-based methods.

The method is cheap and deterministic, but a pre-filtered pool compresses its scores: with only museums and galleries, its 45 pilot cards scored between 0.357 and 0.419, so differences of about 0.03 decided the band. Semantic distance is also not surprise: Oude Kerk, which one participant already knew, landed in the high band.

#### 3.3.5 Banding and the mixed deck

Each score-based method sorts the pool by novelty score, splits it into thirds (low, medium and high), draws three places at random from each, and shuffles the nine cards.

---

## 4. Study Method

Five participants, recruited from the team's friends and family, each tried all four algorithms in a supervised within-subjects pilot. A four-order Williams design set the order, so each method took each position once and followed every other method once. In every round they role-played the traveller behind this request:

> I’m spending three days in Amsterdam and getting around by bike. I’m interested in small museums, especially places that tell stories about everyday life in the city. I’d like to stay within about 4 km of the city centre and spend up to €100 a day on food and activities.

They judged suggestions as that traveller, within the budget and radius, but answered the familiarity question from their own knowledge. The confirmed profile set museums as the activity, with cycling as context and small museums as an extra wish. All sessions used Overpass data and Qwen (`qwen/qwen3.8-27b` via Groq). Tester 1 ran before a code change that verified places before the final trim, so their decks came from a 40-place pool; the other four testers' pool held 32.

Participants could look up any card in Google Maps, then swiped it and rated its appeal and surprise (1–5) and whether they knew it; each deck then received overall novelty and serendipity ratings (1–5). Matched to the round logs by session ID, the 20 decks gave 180 card judgements. We compare methods descriptively by keep rate (A1, the share of right swipes), mean surprise and serendipity rate (A4, the share of cards rated at least 4 on both appeal and surprise), and use Spearman's ρ (B2) for agreement between novelty scores and surprise, excluding the control's fixed band values.

We hypothesised that all three novelty algorithms are more surprising than the LLM control, because LLM recommenders favour popular items (Hou et al., 2024), and that embedding distance is the least surprising of the three, because distance in meaning from a traveller's wishes is not the same as feeling surprised. Three secondary analyses asked whether serendipity follows novelty, whether verbalised and repeated sampling rank places alike (one call against ten), and whether appeal peaks at medium novelty (Section 2.3.1).

---

## 5. Ethics

Participants agreed verbally after hearing that taking part was voluntary and that their swipes and ratings would be stored. They knew the method changed between rounds but not which one was running, so expectations about an algorithm were less likely to shape their ratings.

The fictional request kept their own travel plans and finances private. No names, ages, genders, contact details or other personal details were recorded, and record numbers linked each participant's four rounds without any list connecting them to identities.

Data was saved in a local SQLite database on the facilitator's laptop. The exports used for analysis are kept in the project's private repository, contain only record numbers and session IDs, and will be deleted once the course has been graded.

Recommenders favour popular places (Rahmani et al., 2022), and LLMs favour candidates by their position in a list (Hou et al., 2024). The pool therefore mixes well-known, linked and unlinked places before any algorithm sees it, candidates are shuffled under neutral codes, and constraints and verification run in code so the model cannot add places that do not exist. The data sources carry their own bias: OpenStreetMap covers what contributors have mapped and the Google check drops places without a listing, so small or newly opened venues are less likely to appear. Without demographic data, we cannot tell whether the algorithms work differently for different groups.

---

## 6. Example Outputs and Results (d)

### 6.1 Example outputs

Table 3 shows the decks one participant (C01-P002) received from each algorithm, all dealt from the same 32-place pool.

**Table 3.** Low- and high-band cards per algorithm, participant C01-P002.

| Algorithm | Low band | High band |
|---|---|---|
| `llm` | Rembrandthuis, Anne Frank Huis, Houseboat Museum | Museum Suriname, Het Muizenhuis, Micropia |
| `verbalised_sampling` | Oude Kerk, Nieuwe Kerk, Anne Frank Huis | Ilove Illustration Gallery, Marjolein Poels, Off the Wall |
| `repeated_sampling` | Museum Suriname, Houseboat Museum, Rembrandthuis | W139, Elliott, Rijksakademie |
| `embedding_distance` | MenM, Het Muizenhuis, Arttra | Hooffzaak, Oude Kerk, Museum Van Loon |

The three LLM-based algorithms agree on the familiar end, placing well-known landmarks in the low band, but disagree on the unfamiliar end: Museum Suriname is high novelty for `llm` but low for `repeated_sampling`, and embedding distance puts a church the participant already knew in its high band. Only 43 distinct places appeared across all 180 pilot cards, which suggests that the pool size, more than the algorithm, limits how novel a deck can be.

Figure 5 scores the same pool with verbalised sampling and embedding distance: Anne Frank Huis is the least novel place for the first but falls in the medium band for the second.

![Novelty preview of the pilot pool scored by verbalised sampling.](figures/fig5a_preview-verbalised.png)

![Novelty preview of the same pool scored by embedding distance.](figures/fig5b_preview-embedding.png)

**Figure 5.** The administration panel's novelty preview for the study request, scored by (a) verbalised sampling and (b) embedding distance. Both list the 32-place pool from least to most novel with each place's band; the first rows are shown.

### 6.2 User study results

Each method received five deck ratings and 45 card ratings. All results are descriptive.

**Table 4.** Card and deck outcomes by algorithm. Card rates use 45 cards per method. All mean ratings use a 1–5 scale.

| Method | Kept (A1) | Appeal | Surprise | Appeal and surprise ≥4 (A4) | Already knew | Deck novelty | Deck serendipity |
|---|---:|---:|---:|---:|---:|---:|---:|
| Direct LLM | 60.0% | 3.69 | 2.96 | 28.9% (13) | 17.8% | 2.6 | 3.6 |
| Verbalised sampling | 60.0% | 3.09 | 3.31 | 26.7% (12) | 20.0% | 3.8 | 3.4 |
| Repeated sampling | 55.6% | 3.04 | 3.22 | 17.8% (8) | 20.0% | 3.4 | 3.2 |
| Embedding distance | 44.4% | 2.87 | 3.13 | 15.6% (7) | 13.3% | 3.2 | 2.8 |

Verbalised sampling had the highest deck novelty and card surprise; the direct LLM had the highest deck serendipity and the most appealing surprises (13 of 45, against 12).

![Individual and mean deck ratings for perceived novelty and serendipity, by recommendation method.](figures/fig6_pilot-deck-ratings.png)

**Figure 6.** Each circle shows one participant's response. Diamonds mark the mean. Equal ratings are stacked vertically.

**Table 5.** Right swipes by novelty band (15 cards per band per method) and pooled Spearman correlation between score and surprise (B2).

| Method | Low | Medium | High | Spearman ρ |
|---|---:|---:|---:|---:|
| Direct LLM | 9/15 | 11/15 | 7/15 | — |
| Verbalised sampling | 10/15 | 12/15 | 5/15 | 0.54 |
| Repeated sampling | 9/15 | 8/15 | 8/15 | 0.44 |
| Embedding distance | 8/15 | 5/15 | 7/15 | −0.12 |

The direct LLM scores encode band membership, so they were excluded from the score–surprise correlation (B2).

### 6.3 Discussion

**Hypothesis: partly supported.** All three algorithms beat the control on mean card surprise (3.31, 3.22 and 3.13 against 2.96) and deck novelty (3.8, 3.4 and 3.2 against 2.6), but only verbalised sampling did so consistently: on deck novelty for all five participants and on surprise for four, against three for repeated sampling and two for embedding distance. Embedding distance was the least surprising of the three, as predicted, but by small margins and for only two of five participants. Its scores did not track surprise (ρ = −0.12), and its high band was less surprising than its low band (3.00 against 3.33), which supports the reasoning more clearly than the means do. Participants were not more familiar with the control's picks (17.8% already known, against 20.0% for both sampling methods), so its lower surprise does not simply reflect popular places.

**Secondary analyses**

**Serendipity.** The novelty algorithms did not raise serendipity over the control. The control had the highest deck serendipity (3.6) and the most cards rated at least 4 on both appeal and surprise (13 of 45, against 12, 8 and 7). Its lead comes from appeal, not surprise: it had the highest appeal (3.69) and the lowest surprise.

**Sampling methods.** Across the 25 places both methods dealt, their mean novelty scores correlated at ρ = 0.63. They agreed at the extremes (famous museums such as the Rembrandthuis and Anne Frank Huis typical, small galleries novel) but not on places that fit the request well: repeated sampling picked the Houseboat, Cheese and Tulip museums and Museum De Dageraad in every run (novelty 0.00), while verbalised sampling rated them unlikely guidebook picks (0.55–0.96). Repeated sampling thus measures fit to the request as well as fame. Verbalised sampling tracked surprise more closely (ρ = 0.54 against 0.44) with a tenth of the calls, but varied between runs: the Van Gogh Museum scored 0.02 in a pilot deck and 0.95 in Figure 5.

**Appeal by novelty band.** Appeal did not peak at medium novelty. Pooled over methods, appeal fell from the low to the medium and high bands (3.45, 3.17 and 2.90) while surprise rose (2.52, 3.42 and 3.53); only the control's appeal peaked in the middle (3.93). Keep rates came closer to an inverted U, with the medium band kept most for the control (11 of 15) and verbalised sampling (12 of 15), and verbalised sampling's high band least (5 of 15). Bands are ranks within each algorithm's scores, so "medium" differs across methods, and 15 cards per band cannot establish the curve.

**Answer to the research question.** Verbalised sampling produced the highest perceived novelty and the closest match between its scores and participants' surprise; no algorithm beat the control on serendipity, which led narrowly only because its picks were more appealing. Verbalised sampling is therefore the strongest novelty algorithm in this pilot, although five participants and one scenario cannot establish a general winner.

---

## 7. Reflection and Future Work (e)

### 7.1 Reflection (e.i)

The prototype works end to end: it turns a free-text request into a deck of real, verified places, carries the chosen ones into an itinerary, and lets the novelty algorithm be swapped without participants knowing. The pilot showed that the curator changed what participants found novel and appealing, but it measured novelty and serendipity rather than ideation itself, so whether the tool helps travellers find a new theme for their trip remains untested. Its scope was narrow: five participants, one museum scenario, and only 24 or 25 distinct places across each participant's 36 cards, so earlier rounds could have affected later surprise. Two participants reported fatigue, one order was used twice, and one participant's profile wording varied between rounds. A repeat study should lock the confirmed profile across rounds and record repeat exposures and lookups consistently.

Participants also rated each deck before seeing the itinerary. Discussing the pilot with our professor showed that rating it after the itinerary would let them judge how well their choices worked together as a plan.

### 7.2 Future work (e.ii)

A larger study could balance the four orders, let participants choose their own city and give them an open-ended task based on their own interests, to test whether suggestions fit those interests and lead to discoveries worth exploring. A larger pool would allow comparing novelty-only curation with a method that also predicts appeal, and asking participants to draft an itinerary first would show which stops the tool makes them revise. The unfinished constraint-ladder simulation, built for an earlier evaluation design, is archived in `archive/simulation/` for future work.

### 7.3 Use of generative AI in development (e.iii)

**Owen:** Claude Code made it easy to build the application to my specifications, especially the frontend: I knew how the pages should look and flow, and it turned that into a working UI. It struggled with tasks that needed web searches, so I verified that information myself. It raised my productivity considerably, and taught me to check every change it made to the codebase.

**Steven:** We used Claude Code to generate the admin panel. During testing, the panel let us switch between sampling methods and check which method had produced each deck. We also used Claude to help debug the app and write code comments.

**Iwan:** I used Codex throughout development and the pilot: to diagnose why repeated sampling stalled under Groq's rate limits, to turn the survey methodology into a runbook with a shared trip prompt and rotated algorithm orders, to link each participant's four rounds by session ID, and to calculate rating summaries, draft parts of the report and compare saved profiles with the protocol.

---

## 8. Conclusion

Verbalised sampling was the strongest novelty algorithm in our Amsterdam pilot. It produced the highest perceived novelty and card surprise, and its scores matched participants' surprise most closely (ρ = 0.54). All three novelty algorithms beat the direct LLM control on surprise on average, but none beat it on serendipity: the control led narrowly (3.6 against 3.4 for whole decks, and 13 against 12 appealing surprises out of 45) because its picks were more appealing. With five participants, one scenario and a shared pool that repeated places across rounds, these results are indicative rather than general. Travel discovery tools should therefore evaluate perceived novelty and appealing surprise separately. For *Swipe to Discover* as a creative support tool, this suggests using verbalised sampling to introduce places the traveller would not expect, combined with a measure of appeal so that those places are also ones they want to explore. Whether this helps travellers develop new ideas for a trip remains to be tested.

---

## References

- Basu, S., & Savani, K. (2019). Choosing among options presented sequentially or simultaneously. *Current Directions in Psychological Science*, 28(1), 97–101. https://doi.org/10.1177/0963721418806646
- Berlyne, D. E. (1971). *Aesthetics and psychobiology*. Appleton-Century-Crofts.
- Blomstervik, I. H., & Olsen, S. O. (2022). Progress on novelty in tourism: An integration of personality, attitudinal and emotional theoretical foundations. *Tourism Management*, 93, 104574. https://doi.org/10.1016/j.tourman.2022.104574
- Bollen, D., Knijnenburg, B. P., Willemsen, M. C., & Graus, M. (2010). Understanding choice overload in recommender systems. *Proceedings of the 4th ACM Conference on Recommender Systems (RecSys '10)*, 63–70. https://doi.org/10.1145/1864708.1864724
- Google. (2026). *Places API policies and attributions*. https://developers.google.com/maps/documentation/places/web-service/policies (accessed 19 Dec 2026)
- Hou, Y., Zhang, J., Lin, Z., Lu, H., Xie, R., McAuley, J., & Zhao, W. X. (2024). Large language models are zero-shot rankers for recommender systems. *Advances in Information Retrieval (ECIR 2024)*, 364–381. Springer. https://doi.org/10.1007/978-3-031-56060-6_24
- Kaminskas, M., & Bridge, D. (2017). Diversity, serendipity, novelty, and coverage: A survey and empirical analysis of beyond-accuracy objectives in recommender systems. *ACM Transactions on Interactive Intelligent Systems*, 7(1), Article 2. https://doi.org/10.1145/2926720
- Kluver, D., Nguyen, T. T., Ekstrand, M., Sen, S., & Riedl, J. (2012). How many bits per rating? *Proceedings of the 6th ACM Conference on Recommender Systems (RecSys '12)*, 99–106. https://doi.org/10.1145/2365952.2365974
- Kotkov, D., Wang, S., & Veijalainen, J. (2016). A survey of serendipity in recommender systems. *Knowledge-Based Systems*, 111, 180–192. https://doi.org/10.1016/j.knosys.2016.08.014
- Mitas, O., & Bastiaansen, M. (2018). Novelty: A mechanism of tourists' enjoyment. *Annals of Tourism Research*, 72, 98–108. https://doi.org/10.1016/j.annals.2018.07.002
- Mogilner, C., Shiv, B., & Iyengar, S. S. (2013). Eternal quest for the best: Sequential (vs. simultaneous) option presentation undermines choice commitment. *Journal of Consumer Research*, 39(6), 1300–1312. https://doi.org/10.1086/668534
- OpenStreetMap contributors. (n.d.). *Copyright and licence* (ODbL 1.0). https://www.openstreetmap.org/copyright
- Rahmani, H. A., Deldjoo, Y., Tourani, A., & Naghiaei, M. (2022). The unfairness of active users and popularity bias in point-of-interest recommendation. In *Advances in Bias and Fairness in Information Retrieval (BIAS 2022)*, Communications in Computer and Information Science, Springer, 56–68. https://doi.org/10.1007/978-3-031-09316-6_6
- Saunders, R., & Gero, J. S. (2001). Designing for interest and novelty: Motivating design agents. In *Computer Aided Architectural Design Futures 2001* (pp. 725–738). Springer. https://doi.org/10.1007/978-94-010-0868-6_54
- Sparling, E. I., & Sen, S. (2011). Rating: How difficult is it? *Proceedings of the 5th ACM Conference on Recommender Systems (RecSys '11)*, 149–156. https://doi.org/10.1145/2043932.2043961
- Xie, J., Zhang, K., Chen, J., Zhu, T., Lou, R., Tian, Y., Xiao, Y., & Su, Y. (2024). TravelPlanner: A benchmark for real-world planning with language agents. *Proceedings of the 41st International Conference on Machine Learning (ICML)*. https://arxiv.org/abs/2402.01622
- Zhang, J., Yu, S., Chong, D., Sicilia, A., Tomz, M. R., Manning, C. D., & Shi, W. (2025). Verbalized sampling: How to mitigate mode collapse and unlock LLM diversity. *arXiv preprint* arXiv:2510.01171. https://arxiv.org/abs/2510.01171

---

## Appendix A — Generative AI declaration

Owen used Claude Code to write parts of the frontend and backend, the README and the technical documentation, and to draft his report sections and check them against the code and pilot data. He also used it to check the references, to iteratively validate the report and identify gaps and weaknesses, and to convert the report from Markdown to PDF. He reviewed and edited every draft before committing it.

Steven used Claude Code to generate the admin panel and used Claude to help debug the app and write code comments. The team used the panel to switch between and test the recommendation methods.

Iwan used OpenAI Codex to draft sections 1, 2.3.1, 4 and 5, the abstract and conclusion, and to assist with literature searches and descriptive analysis. Codex matched session IDs against the round logs, counted each card position once per session and compared the metric definitions with the backend implementation.
