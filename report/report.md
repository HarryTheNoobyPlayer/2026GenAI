# Swipe to Discover: Comparing Novelty Algorithms for AI-Curated Travel Recommendations

*Iwan · Owen · Steven — 4036GENAIY 2026–27 S1 — Research Project Report*
*Repository: [2026GenAI](https://github.com/HarryTheNoobyPlayer/2026GenAI)*

<!--
HOW TO USE THIS SKELETON
- Sections follow the brief's required structure (a–e). Each section lists owner, word budget and what to cover.
- Write in your own section only; replace the guidance block with your text.
- Target ~3,500 words excluding tables, figure captions and references.
- Figures: put image files in report/figures/, name them figN_short-name.png, reference as ![caption](figures/...).
- Tables: number them in order of appearance (Table 1, 2, …). Owen's draft uses Tables 1–3; Steven's results continue from Table 4.
- Citations: author-year in text, e.g. (Zhang et al., 2025). Add every source to References at the end.
- Order of writing: everyone writes their sections → Iwan writes abstract + conclusion and merges e.iii → proofreading rotation.
- Proofreading: Owen checks Steven · Steven checks Iwan · Iwan checks Owen.
- Data sources: pilot-data/ (20 sessions, 180 cards), PILOT.md (protocol), NOVELTY_ALGORITHMS.md (algorithms), admin panel CSV export.
- Mark anything unverified with [CHECK] and anything missing with [TODO]; clear all before submitting.
-->

## Abstract

Travel recommendations can repeat places a visitor already knows. *Swipe to Discover* mixes familiar and unusual suggestions in a swipeable deck. Five participants each reviewed nine Amsterdam museum recommendations from four methods, yielding 180 card judgements. Verbalised sampling received the highest mean deck novelty rating (3.8/5), followed by repeated sampling (3.4), embedding distance (3.2) and direct LLM selection (2.6). Direct LLM selection received the highest mean serendipity rating (3.6/5). It produced 13 cards rated highly for both appeal and surprise, just one more than verbalised sampling. In this pilot, the preferred method depended on the outcome.

---

## 1. Project Aims (a)

A traveller who asks for Amsterdam museums may already know the Anne Frank House. Asking for “hidden gems” still leaves a travel recommender or a large language model (LLM) to guess what will feel new to that person. Popular places are often prominent in recommendation data (Rahmani et al., 2022). Even a list of excellent suggestions can therefore leave a traveller with few new ideas.

We designed *Swipe to Discover* for the stage between choosing a destination and settling on an itinerary. Consider Noor, a fictional repeat visitor to Amsterdam. She has three days, a bicycle and €100 a day for food and activities. She wants to stay within 4 km of the centre. On her last visit she saw the major sights. This time she wants to understand how residents lived, but she knows few museum names and has no particular collection in mind.

Noor's creative task is to find a theme for her trip and refine it as she discovers places. A suggestion such as the Houseboat Museum could prompt a question she had never thought to search for. How does living on water change the routines of a household? She might then look for other homes to compare or decide that this one visit is enough. An unfamiliar gallery might surprise her just as much while giving her little reason to visit.

The tool supports this process by turning a short description into a profile that Noor can correct. It filters candidate places against her requirements and presents nine suggestions one at a time. Each deck includes three places at each predicted novelty level (low, medium and high). A familiar place gives her a point of comparison, while an unexpected one can change what she wants to explore. She can keep or skip each idea with a swipe before building an itinerary from her choices.

We compare four ways of selecting that mix. We distinguish how new the suggestions feel from how often a surprise is also appealing. Our research question is:

**Which novelty algorithm produces the highest user-perceived novelty and serendipity in AI-curated travel recommendations?**

---

## 2. Background Research (b)

### 2.1 Similar existing systems (b.i)
<!-- Owen -->

Existing AI support for trip planning falls into four broad approaches, summarised in Table 1. None of them treats novelty as a parameter that can be controlled.

**Table 1.** Existing approaches to AI-assisted trip discovery.

| Approach | Examples | Activity supported and technique | Intended users | Limitation relative to this project |
|---|---|---|---|---|
| General-purpose LLM chatbots | ChatGPT, Gemini, Claude | Free-text itinerary generation from training data, sometimes with web search | General public | Places are not verified against current data and may be closed or fabricated; constraints are often violated; suggestions converge on well-known sights |
| Planners embedded in booking platforms | Trip.com TripGenie, Booking.com AI Trip Planner, Expedia Romie | LLM assistant that suggests destinations and itineraries within the platform | The platform's customers | Recommendations are drawn from bookable inventory and favour popular listings; no control over novelty |
| Dedicated AI trip planners | Mindtrip, Layla | LLM chat over a points-of-interest database, with maps and booking links | Leisure travellers planning a complete trip | Optimised for a complete and correct plan rather than for discovery |
| Swipe-based discovery | Tripnary | Swiping on attractions to build a bucket list | Travellers collecting ideas | Swipes record preferences only; no constraint handling or generative curation |

Querying a general-purpose chatbot is the most common approach. It is flexible, but its output is unverified: on the TravelPlanner benchmark, GPT-4 achieved a success rate of only 0.6%, with agents failing to keep track of multiple constraints (Xie et al., 2024). Planners embedded in booking platforms address the data problem by drawing on the platform's own listings, but this dependence on bookable inventory biases them towards popular places. Dedicated planners such as Mindtrip likewise aim at a complete plan rather than at discovery. Tripnary demonstrates that swiping is an established, low-effort way to browse travel ideas, but it neither curates nor adapts its recommendations.

The present system combines three elements that these approaches lack: an LLM that curates real places verified against OpenStreetMap and Google Places; hard constraints enforced in code rather than by the model; and a deliberate mix of familiar and unfamiliar places, with swipes and ratings that measure perceived novelty. The chatbot approach also serves as the study's baseline: the `llm` control condition asks the model directly for low-, medium- and high-novelty places, as a traveller would with ChatGPT. [CHECK: product names and features.]

### 2.2 Useful resources and licensing (b.ii)
<!-- Owen -->

No models were trained for this project; all resources used are pre-trained or publicly available (Table 2).

**Table 2.** Resources and their licences.

| Resource | Purpose | Licence / terms |
|---|---|---|
| OpenStreetMap via Overpass API, Photon, Nominatim | Place data and geocoding | ODbL 1.0 (attribution, share-alike); public-instance usage policies |
| Wikidata | Estimating how well known a place is (site-link count) | CC0 |
| Google Places API (Text Search) | Verifying that a place exists, is open, is well rated and fits the budget | Google Maps Platform Terms |
| Qwen (`qwen/qwen3.8-27b`) via Groq | Interpreter, curators, itinerary | Apache 2.0 [CHECK model card]; Groq API terms |
| Gemini `gemini-embedding-001` | Embedding distance | Gemini API terms |
| FastAPI, Uvicorn, Pydantic, NumPy, SciPy, httpx, OpenAI SDK, React, Vite | Backend and frontend | MIT / BSD / Apache 2.0 |

OpenStreetMap data is used under ODbL 1.0 and credited in the application. Google Places is used under the Google Maps Platform Terms (Google, 2026).

### 2.3 Research literature (b.iii)

#### 2.3.1 Creativity, the Wundt curve and constraints

Why might a traveller prefer a moderately unfamiliar suggestion? The Wundt curve, associated with Berlyne’s work on aesthetics, describes an inverted-U relationship between stimulus intensity and pleasure (American Psychological Association, 2018). Applied to travel, a familiar suggestion may attract little attention, while a very unfamiliar one can be difficult to connect to the trip. Somewhere between the two, the traveller may recognise enough to become curious.

Saunders and Gero (2001) model curiosity in a computational design agent that evaluates novelty against previous experience. This distinction matters for our system. A museum that a model rarely selects may be familiar to a local visitor. The algorithm estimates novelty, while the traveller judges the experience.

Constraints also shape which ideas people explore. Their effects on creativity depend on the kind of restriction and how people respond to it (Acar et al., 2019). For Noor, limiting the search to nearby museums leaves room to explore different interpretations of everyday life. It also excludes ideas just beyond the radius. Mixing novelty levels within this smaller set lets us ask whether surprising suggestions retain their appeal. The inverted U is a design hypothesis here. A comparison of four mixed decks alone cannot establish the shape of the curve.

#### 2.3.2 Novelty, serendipity and LLM bias
<!-- Steven · ~250 words
Serendipity in recommenders (Kotkov et al., 2016; "What Is Serendipity?" 2025),
LLM popularity/position bias (Hou et al., 2023; Tool4POI 2025), mode collapse and verbalised sampling
(Zhang et al., 2025), homogenisation (Doshi & Hauser, 2024), LLM-judge vs human ratings
(Tokutake & Okamoto, 2024; Kang et al., 2025). -->

[TODO]

### 2.4 Design choices
<!-- Owen -->

*Swipe interface.* Larger sets of good recommendations do not necessarily increase satisfaction, because they are also harder to choose from (Bollen et al., 2010), although such choice overload does not occur reliably in every setting (Scheibehenne et al., 2010). A swipe deck takes this principle to its limit: one place is shown at a time and requires a single keep-or-skip decision. Sequential presentation also leads people to evaluate each option as a whole rather than compare attributes across options (Basu & Savani, 2019). This suits the study, which requires an independent judgement of appeal and surprise for each place, unaffected by neighbouring items on screen. The gesture is familiar from dating and travel-inspiration apps and needs no instruction. A known drawback of sequential presentation is lower satisfaction with, and commitment to, the chosen option (Mogilner et al., 2013); the study therefore rates every card rather than a single final choice. Binary feedback also generally requires less effort than finer rating scales (Sparling & Sen, 2011) but carries less information per rating (Kluver et al., 2012). The 1–5 appeal and surprise ratings that follow the swipe recover this information.

*Novelty in itinerary planning.* Novelty is a central motive for travel and partly explains why tourism experiences are enjoyable (Mitas & Bastiaansen, 2018). A review of the tourism literature concludes that novelty can drive tourist satisfaction, loyalty and perceived value (Blomstervik & Olsen, 2022). Recommenders tend to work against this: most well-performing point-of-interest recommenders over-expose popular venues at the expense of long-tail ones (Rahmani et al., 2022). In simulations based on data from three tourist cities, a recommender that also promoted less popular sites increased tourists' utility while reducing visitor numbers at popular sites; both under- and over-promotion of unpopular sites, however, reduced these benefits (Merinov & Ricci, 2024). For this reason, each deck mixes low, medium and high novelty rather than maximising it. These findings derive from destination-level research; we found no study that tests novelty in itinerary planning directly.

---

## 3. Implementation (c)

### 3.1 Project type and resources used (c.i–ii)
<!-- Owen -->

The project is a proof-of-concept that also serves as a research instrument: a working application, used by real participants, in which the novelty algorithm can be exchanged without the participant's knowledge. No model was trained or fine-tuned. The contribution lies in combining pre-trained models with public data. Specifically, we wrote and validated the prompts for the interpreter, the curators and the itinerary generator: each reply is parsed as JSON and checked, and the model receives one retry if the check fails. Card descriptions are generated in code from OpenStreetMap tags (type, artist, street, year, inscription, opening hours) rather than by the LLM, so the model cannot introduce fabricated details. OpenStreetMap and Google Places are combined so that every card shows a real, open place that satisfies the trip's constraints.

Free-tier limits shaped the design. Groq's limit of 8,000 tokens per minute set the pool size at 40 places, and the Places quota of 100 requests per day made a disk cache necessary. All components ran on the team's laptops, and the LLM provider (Groq, a local Ollama instance or OpenCode Go) is selected with a single setting.

### 3.2 System implementation (c.iii)
<!-- Owen -->

The system consists of a FastAPI backend in Python and a React frontend built with Vite. A local SQLite database stores every session, card, swipe and rating; a cloud-hosted database could replace it in future versions. Each trip request passes through seven stages.

*Interpretation.* The user describes the trip in free text, for example "three days in Amsterdam by bike, small museums about everyday life, within 4 km, €100 a day". The LLM converts this into a trip profile with hard constraints (destination, dates, budget, distance, activity type, indoor/outdoor) and soft preferences (companions, time of day, travel style, additional wishes). The user reviews and corrects the profile before the pipeline continues (Figure 1).

*Data retrieval.* A single Overpass query per city returns all named places of approximately 21 OpenStreetMap types within 6 km of the centre, about 4,500 for central Amsterdam. The result is cached on disk. To prevent one type from dominating (Amsterdam contains about 1,900 restaurants), at most 30 places are kept per type, drawn in turn from three tiers: well-known places, places with a Wikipedia or Wikidata link, and places with neither. The candidate pool therefore spans famous to obscure places before any novelty algorithm is applied.

*Constraint filtering.* Hard constraints are enforced in code, not by the LLM. Rather than relying on synonym lists, the LLM is asked once, at temperature 0, which OpenStreetMap types match the stated activity (e.g. "hiking, animals" maps to park, zoo and nature reserve). The answer is cached so that every algorithm receives the same pool. Places are then ranked by relevance to the profile, and the top 80 are retained.

*Verification.* Each candidate is looked up with Google Places Text Search. A place is removed if no listing within 250 m shares a word of its name, if it is closed, if it is rated below 3.5 with at least 10 reviews, or if its price level exceeds the budget. Because verification precedes the final trim, removed places are replaced. The pool is then trimmed to 40 places, with no type exceeding 40% of the pool; in the pilot study, 32 museums remained.

*Curation.* The active novelty algorithm scores the pool and deals nine cards, three each of low, medium and high novelty, in random order (Section 3.3).

*Interaction.* Participants swipe right to keep a card or left to skip it; each card links to Google Maps (Figure 2). Every card is then rated for appeal and surprise on a 1–5 scale and marked if the participant already knew the place (Figure 3). Neither the novelty level nor the algorithm is shown. A separate administration panel switches the algorithm between rounds and exports the data.

*Itinerary.* The LLM arranges the kept places into a timed, day-by-day schedule; a response that includes a place the user did not keep is rejected and regenerated (Figure 4).

### 3.3 Novelty algorithms (c.iii)
<!-- Steven · ~350 words (+ Owen ~100 for 3.3.4)
Shared interface (curate / novelty_scores), same pool for all, shuffled + coded candidates. -->

#### 3.3.1 LLM control (`llm`)
<!-- Steven: picks per level, nominal scores 0.2 / 0.5 / 0.8 -->

[TODO]

#### 3.3.2 Verbalised sampling
<!-- Steven: typicality per place, novelty = 1 − typicality -->

[TODO]

#### 3.3.3 Repeated sampling
<!-- Steven: N = 10 runs in the study, novelty = 1 − pick frequency -->

[TODO]

#### 3.3.4 Embedding distance
<!-- Owen -->

Embedding distance is the only algorithm that does not call an LLM. Each place is embedded from its name, category, description and tags using Gemini `gemini-embedding-001`, and the traveller's activity, travel style and additional wishes are embedded as a single reference vector. A place's novelty score is its cosine distance from this reference, so places semantically distant from the request are scored as more novel. If the profile states no interests, the centroid of the pool is used as the reference. Scores are then divided into thirds, as for the other score-based algorithms.

The method is inexpensive and deterministic, but a pre-filtered pool compresses its scores. In the pilot study all places were museums, and the 45 cards dealt by this algorithm scored between 0.357 and 0.419, so differences of about 0.03 determined the band. Semantic distance is also not equivalent to surprise: Oude Kerk, which one participant already knew, was placed in the high band.

#### 3.3.5 Banding and the mixed deck
<!-- Steven: rank banding into thirds, 3 low + 3 medium + 3 high, shuffled, level hidden -->

[TODO]

---

## 4. Study Method

Five participants each tried all four algorithms in a supervised within-subjects pilot. We rotated direct LLM selection, verbalised sampling, repeated sampling and embedding distance using a four-order Williams design. Across the four orders, each method occupied each position once and followed every other method once.

Each round began with the same fictional request:

> I’m spending three days in Amsterdam and getting around by bike. I’m interested in small museums, especially places that tell stories about everyday life in the city. I’d like to stay within about 4 km of the city centre and spend up to €100 a day on food and activities.

The protocol specified museums as the activity, cycling as context and the preference for small museums as an extra wish. All sessions used Overpass, Qwen (`qwen/qwen3.8-27b` via Groq). The three score-based methods ranked candidate places by predicted novelty and split them into thirds. The direct LLM baseline selected places for each novelty level by prompt.

Each nine-card deck contained three low-novelty, three medium-novelty and three high-novelty cards. The app shuffled the cards and hid both the novelty labels and the method name. In every round, participants could use the “View on Google Maps” link on each card to explore unfamiliar places before rating them. For example, they could browse photos and reviews to get a sense of what a visit would be like. They swiped to keep or skip each card, rated appeal and surprise separately from 1 to 5 and indicated whether they knew the place before the pilot. They then rated overall novelty and serendipity from 1 to 5.

We matched exports to the round logs by session ID, yielding 20 decks and 180 card judgements. We compared methods (A5) descriptively using the proportion of right swipes (A1), mean surprise and the proportion scoring at least 4 on both appeal and surprise (A4). Spearman’s rank correlation (B2) measures agreement between novelty scores and reported surprise. The direct LLM baseline assigns fixed band values, so its scores indicate band membership only.

---

## 5. Ethics

The pilot protocol called for verbal agreement before participation. We explained that taking part was voluntary and that the app would store swipes and ratings. Participants knew that the recommendation method changed between rounds. Keeping method names hidden reduced the chance that expectations about a particular algorithm would influence ratings.

The study used role-play. Participants imagined spending three days cycling around Amsterdam and visiting small museums about everyday life in the city. They judged suggestions from that traveller’s perspective, taking the stated budget and travel radius into account. This let them keep their own plans and finances private. For the familiarity question, they drew on their own experience and indicated whether they knew each place before the pilot.

To protect participants’ privacy, the protocol required facilitators to keep names, ages, genders, contact details and other personal details out of the survey. Record numbers linked each participant’s four rounds without a list connecting those numbers to identities.

---

## 6. Example Outputs and Results (d)

### 6.1 Example outputs
<!-- Owen -->

Table 3 shows the decks that one participant (C01-P002) received from each algorithm for the same request, all dealt from the same 32-place pool.

**Table 3.** Low- and high-band cards per algorithm, participant C01-P002.

| Algorithm | Low band | High band |
|---|---|---|
| `llm` | Rembrandthuis, Anne Frank Huis, Houseboat Museum | Museum Suriname, Het Muizenhuis, Micropia |
| `verbalised_sampling` | Oude Kerk, Nieuwe Kerk, Anne Frank Huis | Ilove Illustration Gallery, Marjolein Poels, Off the Wall |
| `repeated_sampling` | Museum Suriname, Houseboat Museum, Rembrandthuis | W139, Elliott, Rijksakademie |
| `embedding_distance` | MenM, Het Muizenhuis, Arttra | Hooffzaak, Oude Kerk, Museum Van Loon |

The three LLM-based algorithms agree on the familiar end of the scale, placing well-known landmarks in the low band, but disagree on the unfamiliar end. Museum Suriname, for example, is high novelty for `llm` but low for `repeated_sampling`, and embedding distance places a church the participant already knew in its high band. Only 43 distinct places appeared across all 180 cards in the pilot study, which suggests that the size of the pool, more than the choice of algorithm, limits how novel a deck can be.

[FIG 1] Profile confirmation for the study prompt · [FIG 2] Swipe card · [FIG 3] Rating screen · [FIG 4] Generated itinerary · [FIG 5] Administration panel: novelty preview of one pool under two algorithms

### 6.2 User study results
<!-- Steven · ~300 words · tables and figures
Per-algorithm: keep rate (A1), mean appeal, mean surprise, serendipity rate (A4), "already knew" rate,
survey means, Spearman novelty_score vs surprise (B2), keep rate by band.
n = 5 testers: report descriptively; state that differences are not significance-tested / underpowered.
Use the dataviz skill or matplotlib for figures; save to report/figures/. -->

[TODO]

---

## 7. Reflection and Future Work (e)

### 7.1 Reflection (e.i)
<!-- Steven · part of ~200 words
What worked, what didn't, against the aims; achievements; limitations (small n, one city, one activity,
shared pool → 24–25 distinct places per tester); what we'd do differently. -->

[TODO]

### 7.2 Future work (e.ii)
<!-- Steven · part of ~200 words
More testers/cities, adaptive bandit, Pareto frontier, larger/unfiltered pools for embeddings.
Include ONE sentence: the constraint-ladder simulation (archive/simulation/) is unfinished and left for future work.
NB: it is in archive/simulation/, not backend/simulation/.

Idea from Iwan for Steven: the itinerary generated after swiping was a secondary feature outside the pilot evaluation.
Future work could ask travellers to draft their own itinerary first, then study whether the tool helps them discover alternatives and revise their plans. -->

[TODO]

### 7.3 Use of generative AI in development (e.iii)
<!-- Each member ~50 words; Iwan merges into one section (~50 words of linking).
Steven: [TODO] -->

**Owen** [DRAFT — replace with your own experience]: An AI coding assistant was used to scaffold the React screens and swipe animations and to explain the external APIs. It was most effective for routine code and least reliable where real data was involved: it suggested OpenStreetMap tags and API fields that did not exist, so every integration had to be checked against actual responses. Small, reviewed changes proved more reliable than large generated ones.

**Steven:** [TODO]

**Iwan:** I used Codex throughout development and the pilot. At the start, it helped me clarify what the project required and trace how the React frontend, Python backend and external APIs fit together. I used it to get the app running locally and diagnose why repeated sampling stalled when Groq rate-limited the requests. Codex helped configure the app to send one request at a time and extend the browser timeout so a deck could finish loading.

Codex also helped me put the survey methodology into practice. We drafted a runbook with a shared trip prompt and rotated the four algorithms to reduce order effects. It helped organise the exported ratings by linking each participant’s four rounds through their session IDs. When analysing the pilot, I used Codex to calculate rating summaries, draft parts of the report and compare the saved trip profiles with the protocol. That comparison showed that one participant’s activity filter varied between rounds even though the protocol specified a common filter.

---

## 8. Conclusion

Verbalised sampling produced the highest perceived novelty in our Amsterdam pilot. Direct LLM selection led on both measures of serendipity, although its advantage over verbalised sampling was small (3.6 versus 3.4 for whole decks and 13 versus 12 qualifying cards out of 45 per method). Each participant saw only 24 or 25 distinct places across 36 cards, so earlier rounds could have affected later surprise ratings. With five participants and one scenario, we cannot establish a general winner. The pilot shows why travel discovery tools should evaluate perceived novelty and appealing surprises separately.

---

## References
<!-- Everyone adds their sources here, alphabetical, author-year. -->

- Acar, O. A., Tarakci, M., & van Knippenberg, D. (2019). Creativity and innovation under constraints: A cross-disciplinary integrative review. *Journal of Management*, 45(1), 96–121. https://doi.org/10.1177/0149206318805832
- American Psychological Association. (2018). Wundt curve. *APA Dictionary of Psychology*. https://dictionary.apa.org/wundt-curve
- Basu, S., & Savani, K. (2019). Choosing among options presented sequentially or simultaneously. *Current Directions in Psychological Science*, 28(1), 97–101. https://doi.org/10.1177/0963721418806646
- Blomstervik, I. H., & Olsen, S. O. (2022). Progress on novelty in tourism: An integration of personality, attitudinal and emotional theoretical foundations. *Tourism Management*, 93, 104574. https://doi.org/10.1016/j.tourman.2022.104574
- Bollen, D., Knijnenburg, B. P., Willemsen, M. C., & Graus, M. (2010). Understanding choice overload in recommender systems. *Proceedings of the 4th ACM Conference on Recommender Systems (RecSys '10)*, 63–70. https://doi.org/10.1145/1864708.1864724
- Google (2026). Places API policies and attributions. https://developers.google.com/maps/documentation/places/web-service/policies (accessed 19 Dec 2026)
- Kluver, D., Nguyen, T. T., Ekstrand, M., Sen, S., & Riedl, J. (2012). How many bits per rating? *Proceedings of the 6th ACM Conference on Recommender Systems (RecSys '12)*, 99–106. https://doi.org/10.1145/2365952.2365974
- Merinov, P., & Ricci, F. (2024). Positive-sum impact of multistakeholder recommender systems for urban tourism promotion and user utility. *Proceedings of the 18th ACM Conference on Recommender Systems (RecSys '24)*, 939–944. https://doi.org/10.1145/3640457.3688173
- Mitas, O., & Bastiaansen, M. (2018). Novelty: A mechanism of tourists' enjoyment. *Annals of Tourism Research*, 72, 98–108. https://doi.org/10.1016/j.annals.2018.07.002
- Mogilner, C., Shiv, B., & Iyengar, S. S. (2013). Eternal quest for the best: Sequential (vs. simultaneous) option presentation undermines choice commitment. *Journal of Consumer Research*, 39(6), 1300–1312. https://doi.org/10.1086/668534
- OpenStreetMap contributors. OpenStreetMap, ODbL 1.0. https://www.openstreetmap.org/copyright
- Rahmani, H. A., Deldjoo, Y., Tourani, A., & Naghiaei, M. (2022). The unfairness of active users and popularity bias in point-of-interest recommendation. In *Advances in Bias and Fairness in Information Retrieval (BIAS 2022)*, Communications in Computer and Information Science, Springer, 56–68. https://doi.org/10.1007/978-3-031-09316-6_6
- Saunders, R., & Gero, J. S. (2001). Designing for interest and novelty: Motivating design agents. https://johngero.com/publications/2001/SaundersGeroCAADF01.pdf
- Scheibehenne, B., Greifeneder, R., & Todd, P. M. (2010). Can there ever be too many options? A meta-analytic review of choice overload. *Journal of Consumer Research*, 37(3), 409–425. https://doi.org/10.1086/651235
- Sparling, E. I., & Sen, S. (2011). Rating: How difficult is it? *Proceedings of the 5th ACM Conference on Recommender Systems (RecSys '11)*, 149–156. https://doi.org/10.1145/2043932.2043961
- Xie, J., Zhang, K., Chen, J., Zhu, T., Lou, R., Tian, Y., Xiao, Y., & Su, Y. (2024). TravelPlanner: A benchmark for real-world planning with language agents. *Proceedings of the 41st International Conference on Machine Learning (ICML)*. https://arxiv.org/abs/2402.01622

[TODO: Steven's references]

---

## Appendix A — Generative AI declaration
<!-- Iwan collects: which tools each member used, for what (code, writing, analysis), and how outputs were checked. -->

Iwan used OpenAI Codex to draft sections 1, 2.3.1, 4 and 5, the abstract and conclusion, and to assist with literature searches and descriptive analysis. Codex matched session IDs against the round logs, counted each card position once per session and compared the metric definitions with the backend implementation.

[TODO: Add each member’s development tools, uses and human verification steps. Confirm the final figures against Section 6.2.]

## Appendix B — Study prompt and protocol
<!-- Optional: fixed prompt from PILOT.md, Latin-square order table. -->

> I'm spending three days in Amsterdam and getting around by bike. I'm interested in small museums, especially places that tell stories about everyday life in the city. I'd like to stay within about 4 km of the city centre and spend up to €100 a day on food and activities.

## Appendix C — Task allocation
<!-- Mirrors the README requirement. -->

| Member | Report sections | Words |
|---|---|---|
| Owen | 2.1, 2.2, 2.4, 3.1, 3.2, 3.3.4, 6.1, e.iii paragraph | ~1,200 |
| Steven | 2.3.2, 3.3.1–3.3.3, 3.3.5, 6.2, 7.1, 7.2, e.iii paragraph | ~1,150 |
| Iwan | Abstract, 1, 2.3.1, 4, 5, 7.3 (merge), 8, Appendix A | ~1,150 |
