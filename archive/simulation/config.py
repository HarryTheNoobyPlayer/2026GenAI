"""
Design of the constraint-ladder simulation.

Request families: every city x theme pair is one traveller with one fixed set of
true preferences (the full C6 profile). The ladder varies how much of that the
traveller *states*, from destination + dates only (C2) up to six constraints (C6).
Hard constraints come first, because they change the candidate pool itself:

    C2  destination, dates
    C3  + activity_type        (hard: pool filter)
    C4  + indoor_outdoor       (hard: pool filter)
    C5  + distance_km          (hard: pool filter, strict)
    C6  + companion_type       (soft: relevance ranking and LLM context only)

constraint_count is computed with the app's own interpreter.count_constraints().
"""
import math

from app.models.schemas import TripProfile

CITIES = ("Amsterdam", "Lisbon, Portugal", "Ghent, Belgium")
DATES = "3 days"
DISTANCE_KM = 2.0
DECK_SIZE = 9                     # the app's default deck (POST /cards count)

THEMES: dict[str, dict] = {
    "museums": {"activity_type": "museums", "indoor_outdoor": ["indoor"], "companion_type": "solo"},
    "food":    {"activity_type": "food",    "indoor_outdoor": ["indoor"], "companion_type": "couple"},
    "parks":   {"activity_type": "parks",   "indoor_outdoor": ["outdoor"], "companion_type": "family"},
}

# Fields added one per ladder step, in this order (hard constraints first).
LADDER: tuple[str, ...] = ("activity_type", "indoor_outdoor", "distance_km", "companion_type")
LEVELS: tuple[int, ...] = tuple(range(2, 2 + len(LADDER) + 1))   # 2..6

STRATEGIES: tuple[str, ...] = ("llm", "verbalised_sampling", "repeated_sampling", "embedding_distance")
SCORE_BASED: tuple[str, ...] = ("verbalised_sampling", "repeated_sampling", "embedding_distance")

# Analysis: re-deal score-based decks this many times per profile (banding is random within a band).
DEALS_PER_PROFILE = 30
# Simulated testers per (profile, strategy).
SESSIONS_PER_PROFILE = 30


def profile_for(city: str, theme: str, level: int) -> TripProfile:
    """The stated profile of family (city, theme) at ladder level C<level>."""
    fields = {"destination": city, "dates": DATES}
    full = dict(THEMES[theme], distance_km=DISTANCE_KM)
    for field in LADDER[: level - 2]:
        fields[field] = full[field]
    return TripProfile(**fields)


def true_profile(city: str, theme: str) -> TripProfile:
    """What the traveller really wants: the full C6 profile."""
    return profile_for(city, theme, LEVELS[-1])


def profile_id(city: str, theme: str, level: int) -> str:
    return f"{city}|{theme}|C{level}"


def all_profiles() -> list[tuple[str, str, str, int]]:
    """[(profile id, city, theme, level)] for the whole design (3 x 3 x 5 = 45)."""
    return [(profile_id(c, t, lv), c, t, lv) for c in CITIES for t in THEMES for lv in LEVELS]


def objective_novelty(fame: float, notable: bool, fame_p99: float) -> float:
    """
    Strategy-independent novelty of a place, from OSM only (no Wikidata lookup):

        o = 1 - 0.5 * notable - 0.5 * min(1, log(1 + fame) / log(1 + fame_p99))

    notable = the OSM object links a Wikipedia / Wikidata page; fame = its number of
    translated names (overpass_pool's fame without WIKIDATA_CONTACT); fame_p99 = the
    city's 99th percentile of fame. 1 = no link and no translations (obscure),
    0.5 = a link but no translations, 0 = a link and as many translations as the
    city's top 1 % (landmark).
    """
    known = math.log1p(max(0.0, fame)) / math.log1p(fame_p99) if fame_p99 > 0 else 0.0
    return round(1.0 - 0.5 * bool(notable) - 0.5 * min(1.0, known), 4)


# ── Simulated tester model ───────────────────────────────────────────────────
# Rule-based and transparent. o = objective novelty (0..1), r = relevance to the
# traveller's TRUE (C6) profile (0..1), f = tester's familiarity with the city,
# a = tester's appetite for novelty (both ~ N(0, 1) per session).
#
#   P(already knew) = sigmoid(knew_b0 + knew_fame * (1 - o) + knew_fam * f)
#   surprise*       = s_b0 + s_o * o - s_knew * knew + s_r_gap * (1 - r) + N(0, s_noise)
#   appeal*         = a_b0 + a_r * r + a_nov * a * (o - 0.5) - a_far * far + N(0, a_noise)
#   swipe right     = appeal* + N(0, swipe_noise) >= swipe_cut
#
# surprise and appeal are rounded and clipped to 1..5, as on the rating screen.
USER_PARAMS: dict[str, float] = {
    "knew_b0": -2.0, "knew_fame": 3.5, "knew_fam": 0.8,
    "s_b0": 1.4, "s_o": 2.6, "s_knew": 1.0, "s_r_gap": 0.4, "s_noise": 0.7,
    "a_b0": 2.0, "a_r": 2.2, "a_nov": 1.0, "a_far": 0.5, "a_noise": 0.8,
    "swipe_noise": 0.5, "swipe_cut": 3.2,
}

# Sensitivity analysis: which conclusions survive other plausible tester models.
SENSITIVITY: dict[str, dict[str, float]] = {
    "base": {},
    "weak novelty->surprise": {"s_o": 1.3},
    "strong novelty->surprise": {"s_o": 3.9},
    "relevance-driven appeal": {"a_r": 3.3, "a_nov": 0.0},
    "novelty-seeking testers": {"a_nov": 2.5},
    "familiar testers": {"knew_b0": -1.0},
    "double noise": {"s_noise": 1.4, "a_noise": 1.6, "swipe_noise": 1.0},
}
