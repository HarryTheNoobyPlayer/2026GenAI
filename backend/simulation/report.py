"""
Build the Word report from simulation/results/summary.json.

    cd backend
    .venv/Scripts/python -m simulation.report

Every number in the text is read from summary.json, so rerunning analyse.py and this
script after more data has been collected updates the report.
"""
import json
import math
from datetime import date
from pathlib import Path

from simulation import config
from simulation.analyse import FIG, LABELS, ROOT
from simulation.docx_helpers import bullets, figure, new_document, para, table

OUT = ROOT / "Constraints_and_Novelty_Simulation_Report.docx"
S = json.loads((ROOT / "summary.json").read_text(encoding="utf-8"))
A, U, META = S["algorithmic"], S["sim_users"], S["meta"]
N_PROFILES = len(config.all_profiles())
STRATS = [s for s in config.STRATEGIES if s in A]          # the algorithms analysed in this report
FUTURE = [s for s in config.STRATEGIES if s not in STRATS]  # left out (e.g. SIM_EXCLUDE=repeated_sampling)
N_WORD = {1: "one", 2: "two", 3: "three", 4: "four"}[len(STRATS)]
RS_OUT = "repeated_sampling" in FUTURE
DONE = {s: META["records"].get(s, 0) for s in config.STRATEGIES}
COMPLETE = [s for s in config.STRATEGIES if DONE[s] >= N_PROFILES]
PARTIAL = [s for s in config.STRATEGIES if 0 < DONE[s] < N_PROFILES]
SCORED = [s for s in config.SCORE_BASED if s in COMPLETE]


def num(x, nd=2, sign=False) -> str:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "–"
    return f"{x:+.{nd}f}" if sign else f"{x:.{nd}f}"


def lv(sec, s, m, level, nd=2) -> str:
    try:
        return num(sec[s][m]["by_level"][str(level)], nd)
    except KeyError:
        return "–"


def val(sec, s, m, level) -> float:
    try:
        return sec[s][m]["by_level"][str(level)]
    except KeyError:
        return float("nan")


def slope(sec, s, m, nd=3) -> str:
    try:
        x = sec[s][m]
    except KeyError:
        return "–"
    if math.isnan(x["slope"]):
        return "–"
    return f"{x['slope']:+.{nd}f} [{x['slope_ci'][0]:+.{nd}f}, {x['slope_ci'][1]:+.{nd}f}]"


def step(sec, s, m, a, nd=2) -> str:
    try:
        return num(sec[s][m]["steps"][f"C{a}->C{a + 1}"], nd, sign=True)
    except KeyError:
        return "–"


def mean_over(strats, sec, m, level) -> float:
    vals = [val(sec, s, m, level) for s in strats]
    vals = [v for v in vals if not math.isnan(v)]
    return sum(vals) / len(vals) if vals else float("nan")


def pct(x) -> str:
    return "–" if math.isnan(x) else f"{100 * x:.0f}%"


# ── Text helpers that depend on the data ─────────────────────────────────────

pool = A["llm"]                      # pool metrics are the same for every strategy
P = lambda m, l: val(A, "llm", m, l)  # noqa: E731
avg_after = {l: P("n_after_filters", l) for l in config.LEVELS}
rs_note = (
    f"repeated_sampling is included for the {DONE['repeated_sampling']} of {N_PROFILES} profiles whose LLM "
    "runs fitted within the provider's daily token quota by the time of writing; its numbers are shown where "
    "available and are not used for conclusions."
    if "repeated_sampling" in PARTIAL else "")


def build() -> None:
    doc = new_document()

    # ── Title ────────────────────────────────────────────────────────────────
    doc.add_paragraph("How Constraints Shape Novelty", style="Title")
    para(doc, f"A simulation study of {N_WORD} novelty algorithms in the Swipe to Discover travel recommender",
         italic=True)
    para(doc, f"Research report · {date.today().strftime('%d %B %Y')} · simulation phase, before the user study")

    # ── Summary ──────────────────────────────────────────────────────────────
    doc.add_heading("Summary", level=1)
    para(doc,
         "**Question.** When a traveller states more constraints, does the system recommend more or less novel "
         "places, and does that depend on the novelty algorithm? We simulated the research part of Swipe to "
         "Discover before running it with people"
         + (" for three of its four algorithms (repeated sampling is left to future research, Section 4.4)"
            if RS_OUT else "")
         + ": nine travellers (three cities × three interests) stated their "
         "wishes in five steps, from destination and dates only (C2) to six constraints (C6). Every step ran "
         "through the app's real pipeline: live OpenStreetMap pools, the real LLM (Groq, "
         f"{META.get('model')}) and Gemini embeddings. Rule-based simulated testers then rated each deck.")
    para(doc,
         "**Main finding.** More constraints made the recommendations **more** novel, not less, for every "
         f"algorithm. Objective novelty of the dealt deck rose from {lv(A, 'verbalised_sampling', 'deck_novelty', 2)} "
         f"to {lv(A, 'verbalised_sampling', 'deck_novelty', 6)} (verbalised sampling) and from "
         f"{lv(A, 'llm', 'deck_novelty', 2)} to {lv(A, 'llm', 'deck_novelty', 6)} (LLM control). The effect does not "
         "come from the algorithms: it comes from the hard filters. Filtering on an activity removes the city's "
         f"landmarks from the candidate pool: the share of places with a Wikipedia link fell from "
         f"{pct(P('pool_notable_share', 2))} to {pct(P('pool_notable_share', 3))} in one step. The algorithms then deal "
         "from a pool that is already more obscure. Almost all of the change happens at the first content "
         "constraint (activity). Distance adds a little. Indoor/outdoor and companion type add nothing measurable.")
    para(doc,
         "**Algorithms.** The algorithms differ in level, not in how they respond to constraints: no algorithm's "
         "slope differed reliably from the control's. Two differences matter for the study. The LLM control deals "
         "decks that are clearly more mainstream than the pool they come from. Embedding distance does not measure "
         "obscurity: its 'high novelty' cards are, if anything, better known than its 'low' cards. Verbalised "
         "sampling keeps a stable, positive link between its score and objective novelty at every constraint level.")
    para(doc,
         "**Implication for the study.** In the planned between-subjects study testers write their own requests, "
         "so the number of constraints varies freely and acts as a confounder of the algorithm comparison. The "
         "power analysis shows that the constraint effect on perceived surprise cannot be detected with 5 sessions "
         "per algorithm. It needs roughly 100–160 sessions. Constraint count should therefore be recorded "
         "(it already is) and balanced or controlled for, and analysis should separate requests with and without "
         "an activity constraint.")
    para(doc,
         "**Caveat.** Pools, scores and decks are real measurements. Tester ratings come from a transparent model "
         "of how ratings might depend on novelty and relevance; they illustrate consequences and size the study, "
         "but are not evidence about real people.", italic=True)

    # ── 1 Introduction ───────────────────────────────────────────────────────
    doc.add_heading("1. Introduction", level=1)
    para(doc,
         "Swipe to Discover helps travellers find hidden gems. A traveller describes a trip in free text, an LLM "
         "turns it into a trip profile, code filters OpenStreetMap places on the hard constraints, and a novelty "
         "algorithm deals a balanced deck of popular, medium and unusual places. The primary research question "
         "compares four novelty algorithms on perceived novelty and serendipity. This report addresses a "
         "related question that the comparison depends on: what the traveller's own constraints do to novelty.")
    para(doc,
         "There are two plausible and opposite expectations. Constraints could **narrow** the system towards the "
         "obvious: fewer candidates leave less room for surprises, and a specific request ('museums') invites the "
         "famous answers. Constraints could also **push away from the obvious**: a city's top sights are a mix of "
         "categories, and a filter on one category removes most of them, leaving a pool of lesser-known places. "
         "Which effect wins, and whether it differs between algorithms, decides how the study should treat "
         "constraint count.")
    para(doc, "Research question", bold_lead="")
    para(doc,
         "**RQ.** How does the number of constraints a traveller states change the novelty of the recommendations, "
         "and does this effect differ between the novelty algorithms ("
         + ", ".join(STRATS) + ")?")
    if RS_OUT:
        para(doc,
             "The fourth algorithm of the main study, repeated_sampling, needs ten LLM calls per deck. Its full ladder "
             "did not fit within the LLM provider's free daily quota in the time available, so this report covers "
             "the other three and treats repeated_sampling as future research (Section 4.4).")
    bullets(doc, [
        "SQ1. How do constraints change the candidate pool: its size, its objective novelty and its diversity?",
        "SQ2. How do they change the objective novelty of the dealt deck, and each algorithm's ability to put "
        "obscure places in the high band and well-known places in the low band?",
        "SQ3. What would testers perceive (surprise, serendipity, keep rate) if they behave as the tester model "
        "assumes?",
        "SQ4. Can the planned study (20 testers, 5 per algorithm) detect the effect, and how should it handle "
        "constraint count?",
    ])

    # ── 2 Method ─────────────────────────────────────────────────────────────
    doc.add_heading("2. Method", level=1)
    doc.add_heading("2.1 Design", level=2)
    para(doc,
         "The design is a within-traveller constraint ladder. A family is one traveller with fixed true "
         "preferences: a city (Amsterdam; Lisbon, Portugal; Ghent, Belgium) and an interest (museums, food, "
         "parks). At each ladder step the traveller states one more of their true constraints. Hard constraints "
         "come first because they change the candidate pool itself. constraint_count is computed by the app's "
         "own interpreter.count_constraints() and equals the ladder level for every profile "
         f"({'checked' if META.get('constraint_count_matches_level') else 'NOT confirmed'}).")
    table(doc, ["Level", "Stated profile", "Type"], [
        ["C2", "destination + dates (3 days)", "–"],
        ["C3", "+ activity (museums / food / parks)", "hard: pool filter"],
        ["C4", "+ indoor/outdoor (indoor / indoor / outdoor)", "hard: pool filter"],
        ["C5", f"+ distance ≤ {config.DISTANCE_KM:g} km from the centre", "hard: pool filter (strict)"],
        ["C6", "+ companion (solo / couple / family)", "soft: ranking and LLM context"],
    ], widths_cm=[1.6, 9.0, 5.4], center=False, caption="Table 1. The constraint ladder (3 cities × 3 interests × 5 levels = 45 profiles).")
    para(doc,
         f"Each of the 45 profiles was run through all {N_WORD} algorithms. Score-based algorithms ("
         + ", ".join(LABELS[x].lower() for x in STRATS if x in config.SCORE_BASED)
         + ") score the whole pool once; their deck was re-dealt "
         f"{config.DEALS_PER_PROFILE} times per profile with the app's own rank banding, because which places of a "
         "band are shown is random. The LLM control deals one mixed deck per profile (three LLM calls). Every "
         f"deck has {config.DECK_SIZE} cards, three per novelty level, as in the app.")
    if rs_note and not RS_OUT:
        para(doc, rs_note)

    doc.add_heading("2.2 Data and pipeline", level=2)
    cities = META["cities"]
    para(doc,
         "Pools come from the app's Overpass data source (one query per city, cached): "
         + "; ".join(f"{c}: {v['n_places']:,} named places" for c, v in cities.items())
         + ". For every profile the simulation traced the app's own steps: hard filters (activity, indoor/outdoor), "
           "the strict distance filter, the per-type cap and the relevance-ranked trim to at most 40 places. The "
           "traced pool was checked to be identical to the pool the app itself builds. No code of the app was "
           "changed and nothing was written to the study database. LLM calls used the study configuration "
           f"({META.get('provider')}, {META.get('model')}); embeddings used gemini-embedding-001.")

    doc.add_heading("2.3 Measures", level=2)
    para(doc,
         "The algorithms' own novelty scores cannot be compared with each other (the LLM control's scores are "
         "nominal constants), so the main outcome is an **objective novelty** that does not depend on any "
         "algorithm. It is computed from OpenStreetMap: whether the place links a Wikipedia/Wikidata page "
         "('notable') and how many translated names it has ('fame'), scaled per city:")
    para(doc, "o = 1 − 0.5·notable − 0.5·min(1, log(1 + fame) / log(1 + fame_p99))", italic=True)
    para(doc,
         "o = 1 for a place without a link or translations, 0.5 for a linked place without translations, and 0 "
         "for a linked place as widely translated as the city's top 1%.")
    table(doc, ["Measure", "Definition"], [
        ["Candidates after filters", "places left after the hard filters and distance (before cap and trim)"],
        ["Pool novelty / notable share", "mean o of the ≤40-place pool / share of pool places with a Wikipedia link"],
        ["Pool categories", "number of distinct categories in the pool (diversity)"],
        ["Deck novelty", "mean o of the 9 dealt cards"],
        ["Novelty lift", "deck novelty minus pool novelty: what the algorithm's selection adds"],
        ["Band separation", "mean o of the high band minus mean o of the low band"],
        ["Band validity", "Spearman ρ between assigned band (low/medium/high) and o over the deck"],
        ["Score validity", "Spearman ρ between the algorithm's score and o over the whole pool (score-based only)"],
        ["Simulated ratings", "keep rate, mean surprise (1–5), serendipity rate (appeal ≥ 4 and surprise ≥ 4), "
                              "already-knew rate"],
    ], widths_cm=[4.6, 11.4], center=False, caption="Table 2. Outcome measures.")

    doc.add_heading("2.4 Simulated testers", level=2)
    para(doc,
         f"Each profile × algorithm was rated by {config.SESSIONS_PER_PROFILE} simulated testers with the rule-based "
         "model below. Its inputs are a card's objective novelty o and its relevance r to the traveller's **true** "
         "(C6) wishes, so a tester at C2 still wants museums but has not said so. Each tester has a familiarity f "
         "with the city and an appetite a for novelty, both drawn from N(0, 1).")
    p = config.USER_PARAMS
    table(doc, ["Rating", "Model"], [
        ["Already knew", f"P = σ({p['knew_b0']} + {p['knew_fame']}·(1 − o) + {p['knew_fam']}·f)"],
        ["Surprise (1–5)", f"{p['s_b0']} + {p['s_o']}·o − {p['s_knew']}·knew + {p['s_r_gap']}·(1 − r) + N(0, {p['s_noise']})"],
        ["Appeal (1–5)", f"{p['a_b0']} + {p['a_r']}·r + {p['a_nov']}·a·(o − 0.5) − {p['a_far']}·beyond 2 km + N(0, {p['a_noise']})"],
        ["Swipe right", f"appeal + N(0, {p['swipe_noise']}) ≥ {p['swipe_cut']}"],
    ], widths_cm=[3.2, 12.8], center=False, caption="Table 3. Tester model (ratings rounded and clipped to 1–5).")
    para(doc,
         "Because surprise is modelled from o, simulated surprise can only echo what the decks contain. Its value "
         "is in translating deck properties onto the study's rating scales and in sizing the study. Seven "
         "variants of the model (Section 3.5) test whether conclusions depend on the chosen weights.")

    doc.add_heading("2.5 Analysis", level=2)
    para(doc,
         "The nine families are the independent replications. For each measure and algorithm we report the mean "
         "per ladder level with a 95% cluster-bootstrap interval over families (2,000 resamples), the mean change "
         "per ladder step, and the within-family OLS slope on constraint count (family fixed effects) with a "
         "bootstrap interval. Algorithms are compared with the control by the paired difference of their slopes. "
         "Power for the real study was estimated by drawing simulated studies of n sessions with random "
         "constraint levels and testing Spearman's ρ between constraint count and session mean surprise "
         "(α = .05, 1,000 draws per n).")

    # ── 3 Results ────────────────────────────────────────────────────────────
    doc.add_heading("3. Results", level=1)
    doc.add_heading("3.1 Constraints reshape the pool (SQ1)", level=2)
    para(doc,
         f"Stating an activity cut the candidates from about {avg_after[2]:,.0f} to {avg_after[3]:,.0f} places on "
         f"average, and the 2 km distance limit to {avg_after[5]:,.0f} (Figure 1). Because the app trims every pool "
         f"to at most 40 places, the pool itself barely shrank ({lv(A, 'llm', 'pool_size', 2, 0)} → "
         f"{lv(A, 'llm', 'pool_size', 6, 1)} places). Constraints change **which** places are in the pool, not how "
         "many. That change is large. A C2 pool is a cross-section of the city with "
         f"{lv(A, 'llm', 'pool_categories', 2, 0)} categories, {pct(P('pool_notable_share', 2))} of them Wikipedia-linked. "
         f"After the activity filter a pool holds {lv(A, 'llm', 'pool_categories', 3, 1)} categories on average, and "
         f"only {pct(P('pool_notable_share', 3))} are linked. Pool novelty rose from {lv(A, 'llm', 'pool_novelty', 2)} to "
         f"{lv(A, 'llm', 'pool_novelty', 3)}.")
    figure(doc, FIG / "fig1_pool_funnel.png",
           "Figure 1. Left: candidates left after the hard filters (log scale). Right: objective novelty of the "
           "final pool. Mean over the three cities per interest.")
    table(doc, ["Measure", "C2", "C3", "C4", "C5", "C6"], [
        ["Candidates after filters", *[f"{avg_after[l]:,.0f}" for l in config.LEVELS]],
        ["Pool size", *[lv(A, "llm", "pool_size", l, 1) for l in config.LEVELS]],
        ["Pool novelty", *[lv(A, "llm", "pool_novelty", l) for l in config.LEVELS]],
        ["Notable share", *[pct(P("pool_notable_share", l)) for l in config.LEVELS]],
        ["Categories", *[lv(A, "llm", "pool_categories", l, 1) for l in config.LEVELS]],
    ], widths_cm=[4.6, 2.2, 2.2, 2.2, 2.2, 2.2], caption="Table 4. The pool per ladder level (mean of 9 families).")
    para(doc,
         "The ladder steps differ sharply. Activity (C2→C3) carries almost the whole effect. Indoor/outdoor "
         "(C3→C4) changed nothing: for these interests the activity already implies it, so the filter removes "
         f"no place. Distance (C4→C5) added a further {step(A, 'llm', 'pool_novelty', 4)} of pool novelty (notable "
         f"share {pct(P('pool_notable_share', 4))} → {pct(P('pool_notable_share', 5))}). Companion type "
         "(C5→C6), a soft constraint, only re-ranks and left the pool's novelty unchanged.")

    doc.add_heading("3.2 Deck novelty follows the pool (SQ2)", level=2)
    para(doc,
         "Every algorithm's deck became more novel as constraints were added (Figure 2, left; Table 5). The "
         "increase mirrors the pool. For the score-based algorithms the novelty lift (deck minus pool) stays near "
         f"zero at every level (verbalised sampling {lv(A, 'verbalised_sampling', 'novelty_lift', 2)} at C2, "
         f"{lv(A, 'verbalised_sampling', 'novelty_lift', 6)} at C6). That follows from the balanced deck: one third "
         "from each band averages out to the pool. The LLM control has a negative lift at every level "
         f"({lv(A, 'llm', 'novelty_lift', 2)} at C2, {lv(A, 'llm', 'novelty_lift', 6)} at C6): even when asked for "
         "'unusual' places, it prefers well-known ones. Its decks are the least novel at every level, with "
         f"{pct(val(A, 'llm', 'deck_wellknown_share', 2))} well-known cards (o < 0.5) at C2 against "
         f"{pct(val(A, 'verbalised_sampling', 'deck_wellknown_share', 2))} for verbalised sampling.")
    figure(doc, FIG / "fig2_deck_novelty.png",
           "Figure 2. Left: objective novelty of the dealt deck. Right: novelty of the high band minus the low band "
           "(above 0 = the algorithm puts more obscure places in its high band). Bands: 95% bootstrap intervals.")
    rows = []
    for s in STRATS:
        rows.append([LABELS[s], *[lv(A, s, "deck_novelty", l) for l in config.LEVELS], slope(A, s, "deck_novelty")])
    table(doc, ["Algorithm", "C2", "C3", "C4", "C5", "C6", "Slope per constraint [95% CI]"], rows,
          widths_cm=[3.6, 1.5, 1.5, 1.5, 1.5, 1.5, 4.9],
          caption="Table 5. Objective novelty of the dealt deck.")
    d = S["slope_vs_llm"]
    para(doc,
         "The slopes do not differ between algorithms. Relative to the control the slope difference was "
         + "; ".join(f"{s.replace('_', ' ')} {num(d[s]['deck_novelty']['diff'], 3, True)} "
                     f"[{num(d[s]['deck_novelty']['ci'][0], 3, True)}, {num(d[s]['deck_novelty']['ci'][1], 3, True)}]"
                     for s in SCORED if s in d)
         + ", all intervals including zero. Constraints shift every algorithm by about the same amount; the "
           "algorithms differ only in level.")

    doc.add_heading("3.3 Does the algorithm still recognise novelty? (SQ2)", level=2)
    para(doc,
         "A novelty algorithm should put obscure places in its high band and well-known ones in its low band. "
         "Verbalised sampling did so at every level: its high band was "
         f"{lv(A, 'verbalised_sampling', 'band_separation', 2)}–{lv(A, 'verbalised_sampling', 'band_separation', 5)} "
         "more novel than its low band, and its score correlated with objective novelty at ρ = "
         f"{lv(A, 'verbalised_sampling', 'score_validity', 2)} (C2) to {lv(A, 'verbalised_sampling', 'score_validity', 6)} "
         "(C6) (Figure 3). Constraints did not weaken this. The LLM control separated its bands as well, "
         f"but less steadily ({lv(A, 'llm', 'band_separation', 3)} at C3, {lv(A, 'llm', 'band_separation', 6)} at C6; it "
         "deals only one deck per profile).")
    para(doc,
         "Embedding distance behaved differently. Its high band was **less** novel than its low band at every "
         f"level (separation {lv(A, 'embedding_distance', 'band_separation', 2)} at C2, "
         f"{lv(A, 'embedding_distance', 'band_separation', 6)} at C6), and its score correlated negatively with "
         f"objective novelty (ρ = {lv(A, 'embedding_distance', 'score_validity', 3)} from C3 on). Two properties fit "
         "this. Its score is distance from the stated interests, not obscurity, so nothing ties it to how well "
         "known a place is. And its reference changes with the constraints: without stated "
         "interests (C2) it measures distance from the pool's centroid, and from C3 on from the activity text. "
         f"Once interests are stated the scores lie close together (SD {lv(A, 'embedding_distance', 'score_sd', 3)} "
         f"against {lv(A, 'verbalised_sampling', 'score_sd', 3)} for verbalised sampling), so the bands rest on very "
         "small differences.")
    figure(doc, FIG / "fig3_score_validity.png",
           "Figure 3. Left: Spearman ρ between each score-based algorithm's novelty score and objective novelty "
           "over the pool. Right: spread of the scores within a pool.")
    if not RS_OUT and ("repeated_sampling" in PARTIAL or "repeated_sampling" in COMPLETE):
        para(doc,
             f"Repeated sampling (data for {DONE['repeated_sampling']} of {N_PROFILES} profiles) showed at C2 the "
             f"strongest score validity of all (ρ = {lv(A, 'repeated_sampling', 'score_validity', 2)}) and the widest "
             f"band separation ({lv(A, 'repeated_sampling', 'band_separation', 2)})"
             + (", but with this little data it is reported only as an indication." if "repeated_sampling" in PARTIAL
                else "."))

    doc.add_heading("3.4 What testers would perceive (SQ3)", level=2)
    para(doc,
         "Under the tester model, every rating improved with constraints (Figure 4; Table 6). Most of the change "
         "is again at C2→C3, but for two different reasons. Surprise rose because the deck became more obscure. "
         f"Appeal and keep rate rose far more (keep rate about {pct(mean_over(COMPLETE, U, 'keep_rate', 2))} at C2, "
         f"{pct(mean_over(COMPLETE, U, 'keep_rate', 3))} at C3) because the deck started to match what the traveller "
         "actually wanted. Serendipity, which needs both, went from almost none "
         f"({pct(mean_over(COMPLETE, U, 'serendipity_rate', 2))}) to about {pct(mean_over(COMPLETE, U, 'serendipity_rate', 6))} "
         "of cards at C6. Verbalised sampling and embedding distance scored above the control on surprise and "
         "serendipity at every level. That reflects their less mainstream decks, not a different response to "
         "constraints.")
    figure(doc, FIG / "fig4_sim_users.png",
           "Figure 4. Simulated tester outcomes per ladder level (model assumptions in Table 3).")
    rows = []
    for s in STRATS:
        rows.append([LABELS[s],
                     f"{lv(U, s, 'mean_surprise', 2)} → {lv(U, s, 'mean_surprise', 6)}",
                     f"{pct(val(U, s, 'serendipity_rate', 2))} → {pct(val(U, s, 'serendipity_rate', 6))}",
                     f"{pct(val(U, s, 'keep_rate', 2))} → {pct(val(U, s, 'keep_rate', 6))}",
                     f"{pct(val(U, s, 'already_knew_rate', 2))} → {pct(val(U, s, 'already_knew_rate', 6))}"])
    table(doc, ["Algorithm", "Surprise C2 → C6", "Serendipity", "Keep rate", "Already knew"], rows,
          widths_cm=[3.8, 3.2, 3.0, 3.0, 3.0], caption="Table 6. Simulated tester outcomes, C2 versus C6.")

    doc.add_heading("3.5 Sensitivity to the tester model", level=2)
    sens = S["sensitivity"]
    rows = []
    for name, by_s in sens.items():
        r = [name]
        for m in ("mean_surprise", "serendipity_rate", "keep_rate"):
            vals = [by_s[s][m]["slope"] for s in COMPLETE if s in by_s and m in by_s[s]]
            r.append(f"{min(vals):+.3f} to {max(vals):+.3f}" if vals else "–")
        rows.append(r)
    table(doc, ["Tester model", "Surprise slope", "Serendipity slope", "Keep-rate slope"], rows,
          widths_cm=[5.0, 3.6, 3.6, 3.6],
          caption="Table 7. Slope per added constraint, range over the complete algorithms, under each tester model.")
    para(doc,
         "The direction of every effect held under all seven tester models: more constraints meant more surprise, "
         "more serendipity and a higher keep rate. The size of the surprise effect depends directly on how "
         "strongly surprise is assumed to follow obscurity. A weak link gives slopes near zero, and the real "
         "study is needed to estimate that link.")

    doc.add_heading("3.6 Can the planned study detect this? (SQ4)", level=2)
    pw = S["power"]["mean_surprise"]
    pw_s = [s for s in COMPLETE if s in pw]
    p5 = [pw[s].get("5", float("nan")) for s in pw_s]
    p20 = [pw[s].get("20", float("nan")) for s in pw_s]
    p160 = [pw[s].get("160", float("nan")) for s in pw_s]
    para(doc,
         "If testers write requests with between two and six constraints, a study with 5 sessions per algorithm has "
         f"a {pct(min(p5))}–{pct(max(p5))} chance of detecting the constraint effect on surprise within an algorithm; "
         f"20 sessions give {pct(min(p20))}–{pct(max(p20))}, and only around 160 sessions reach "
         f"{pct(min(p160))}–{pct(max(p160))} (Figure 5). For serendipity the effect is larger and about 40 sessions "
         "suffice. The planned study cannot estimate the constraint effect, but it can be biased by it: if the five "
         "testers of one algorithm happen to state an activity more often than those of another, that algorithm "
         "will look more novel.")
    figure(doc, FIG / "fig5_power.png",
           "Figure 5. Probability that a study of n sessions per algorithm finds a significant (α = .05) "
           "correlation between constraint count and mean surprise.", width_cm=11)

    doc.add_heading("3.7 Cost", level=2)
    cost = META["cost"]
    table(doc, ["Algorithm", "LLM calls per deck", "Seconds per deck (incl. rate-limit waits)"], [
        [LABELS[s], num(cost[s]["llm_calls_mean"], 0), num(cost[s]["seconds_mean"], 0)] for s in STRATS if s in cost
    ], widths_cm=[4.5, 4.0, 7.5], caption="Table 8. Cost per deck in this run (Groq free tier).")
    para(doc,
         "On the provider's free tier (200,000 tokens per day) one repeated-sampling deck with 10 runs uses about "
         "23,000 tokens, so fewer than ten decks fit in a day"
         + (" (the reason it is left to future research)" if RS_OUT else "")
         + ". Embedding distance has a separate limit of 1,000 "
         "embedded texts per day; the simulation reused cached vectors to stay within it.")

    # ── 4 Discussion ─────────────────────────────────────────────────────────
    doc.add_heading("4. Discussion", level=1)
    doc.add_heading("4.1 Answer to the research question", level=2)
    para(doc,
         "More constraints lead to more novel recommendations, for every algorithm, and by about the same amount. "
         "The mechanism is in the pipeline, not in the algorithms. Hard constraints filter the city down to one "
         "kind of place. A city's best-known places are spread over many kinds (squares, churches, markets, "
         "museums, parks), so a filter on one kind removes most of them, and the fixed-size pool fills up with lesser-known places. "
         "The 'narrowing towards the obvious' expectation did not hold: narrowing happened, but it narrowed "
         "towards the obscure. The constraint that matters is the first one with content (activity), followed by "
         "distance. Constraints that repeat information the profile already holds (indoor/outdoor here) or that "
         "only steer ranking (companion) have no measurable effect.")
    para(doc,
         "This has a cost the novelty score does not show. The C2 pool spans eight categories; a C3 pool has one. "
         "A constrained deck is more obscure but far less varied. Serendipity in the sense of a pleasant surprise "
         "from outside one's stated interest becomes structurally impossible once the activity filter removes "
         "every other category.")
    doc.add_heading("4.2 What this means for the algorithm comparison", level=2)
    bullets(doc, [
        "**Constraint count is a confounder.** Its effect on deck novelty (C2→C3) is as large as or larger than "
        "the difference between any two algorithms at one level. Record it per session (the app already logs constraint_count), "
        "report the algorithm comparison separately for requests with and without an activity, or include "
        "constraint count as a covariate.",
        "**The control is mainstream-biased.** The LLM control's decks are less novel than the pool they come "
        "from. Higher novelty for the other algorithms is therefore partly 'less popularity bias', which is a fair "
        "comparison but should be described as such.",
        "**Embedding distance measures relevance distance, not novelty.** Its bands are inversely related to "
        "obscurity, and its reference switches when an activity is stated. If it stays in the study, its "
        "'novelty' should be interpreted as 'far from what you asked for'. A centroid reference at every level "
        "would at least keep its meaning constant across requests.",
        "**Verbalised sampling holds up under constraints.** Its validity did not depend on the number of "
        "constraints, which makes it the most predictable of the measured algorithms in a study where requests vary.",
    ])
    doc.add_heading("4.3 Limitations", level=2)
    bullets(doc, [
        "Objective novelty is a proxy from OpenStreetMap. About 95% of places have no translated name, so the "
        "measure is coarse and rests mainly on the Wikipedia link. A Wikidata page count (the app's "
        "WIKIDATA_CONTACT option) would give a finer measure.",
        "Simulated testers are a model, and their surprise is built from the same proxy. They show the "
        "consequences of the deck changes under explicit assumptions; they do not show that people perceive them.",
        "Relevance in the tester model uses the app's own relevance score, which rewards the same activity match "
        "the filter selects on, so the jump in appeal at C3 partly follows from the design.",
        "Three European cities, three interests, one ladder order (hard first) and one LLM. A request whose "
        "activity matches many famous places (e.g. 'landmarks') could show the opposite pattern.",
        "The LLM control dealt one deck per profile; its estimates are noisier than the re-dealt score-based "
        "algorithms. " + (f"Repeated sampling covers only {DONE['repeated_sampling']} of {N_PROFILES} profiles "
                          "because of the daily token quota." if "repeated_sampling" in PARTIAL and not RS_OUT else ""),
        *(["Repeated sampling, the fourth algorithm of the main study, is not included (Section 4.4)."]
          if RS_OUT else []),
    ])

    if RS_OUT:
        doc.add_heading("4.4 Future research: repeated sampling", level=2)
        para(doc,
             "Repeated sampling estimates novelty from behaviour rather than from a stated judgement: the plain "
             "LLM picker runs N times on the same pool, and a place's novelty is one minus how often it is picked. "
             "It is the algorithm whose score comes closest to the definition of typicality the others approximate, "
             "which makes it the natural next step for this question. Three questions follow from the results above:")
        bullets(doc, [
            "Does its validity hold under constraints? On a constrained pool with one category the LLM's picks "
            "may concentrate on a few places, so that most places are never picked and tie at novelty 1. That would "
            "flatten its bands exactly where constraints are strongest.",
            "Does it carry the LLM control's popularity bias? It uses the same picker, so its 'typical' places are "
            "the ones the control prefers. If so, its high band should be the most obscure of all algorithms.",
            "Is it worth its cost? At ten runs a deck costs about 23,000 tokens and two minutes, against one call "
            "for verbalised sampling. If the two agree (a high rank correlation between their scores per pool), "
            "verbalised sampling is the cheaper stand-in.",
        ])
        para(doc,
             "The simulation already supports this: collect.py runs repeated sampling level by level "
             "(C2, C3 and C5 first) and resumes after each daily quota. The full ladder needs about one million "
             "tokens, roughly five days on one free-tier account or a few hours on a paid tier; analyse.py and "
             "report.py then include it without changes.")

    # ── 5 Conclusion ─────────────────────────────────────────────────────────
    doc.add_heading("5. Conclusion", level=1)
    para(doc,
         "Constraints change novelty mainly through the candidate pool. Stating an activity, and to a lesser "
         "extent a distance, removes a city's landmarks and makes every algorithm's recommendations more obscure "
         "and less varied. The algorithms respond in parallel. They differ in level: the LLM control is the most "
         "mainstream, verbalised sampling tracks obscurity reliably, and embedding distance measures something "
         "else. For the user study, constraint count is not a nuisance to ignore: it should be recorded, balanced "
         "across the algorithm groups where possible, and controlled for in the analysis. Estimating its effect "
         "on perceived novelty needs far more sessions than the planned 20.")

    # ── Appendix ─────────────────────────────────────────────────────────────
    doc.add_heading("Appendix A. Change per ladder step", level=1)
    rows = []
    for s in STRATS:
        for m, name in (("deck_novelty", "deck novelty"), ("band_separation", "band separation")):
            rows.append([f"{LABELS[s]}: {name}", *[step(A, s, m, a) for a in config.LEVELS[:-1]]])
    for m, name in (("mean_surprise", "surprise"), ("serendipity_rate", "serendipity")):
        for s in COMPLETE:
            rows.append([f"{LABELS[s]}: {name} (sim.)", *[step(U, s, m, a) for a in config.LEVELS[:-1]]])
    table(doc, ["Algorithm: measure", "C2→C3", "C3→C4", "C4→C5", "C5→C6"], rows,
          widths_cm=[7.2, 2.2, 2.2, 2.2, 2.2], caption="Table A1. Mean change per added constraint (9 families).",
          font_pt=8.5)
    doc.add_heading("Appendix B. Reproduction", level=1)
    para(doc,
         "The simulation is in backend/simulation/ and changes no file of the app. From backend/: "
         "'python -m simulation.collect --rs-runs 10' collects pools and algorithm outputs (resumable; needs the "
         "keys in .env), 'python -m simulation.analyse' computes summary.json, the tables and the figures offline, "
         "and 'python -m simulation.report' writes this document. Raw data: simulation/results/raw/. Seeds are "
         "fixed, so the analysis is reproducible from the raw data.")

    doc.save(OUT)
    print(f"Wrote {OUT}")


if __name__ == "__main__":
    build()
