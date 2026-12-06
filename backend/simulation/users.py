"""
Simulated testers (rule-based; formulas and parameters in config.USER_PARAMS).

A simulated tester sees a deck, then swipes and rates every card the way the real
rating screen asks: appeal 1-5, surprise 1-5, already knew yes/no. The model is
deliberately simple and transparent so its assumptions can be read off and varied
(config.SENSITIVITY). Its output says what the study WOULD show if real testers
behaved like this; it is not evidence about real people.
"""
import math
import random


def _sigmoid(x: float) -> float:
    return 1.0 / (1.0 + math.exp(-x))


def _likert(x: float) -> int:
    return int(min(5, max(1, round(x))))


def relevance(place: dict, true_distance_km: float) -> tuple[float, bool]:
    """(relevance 0..1 to the traveller's true profile, whether the place is beyond their range)."""
    r = min(1.0, place["rel_true"] / 5.0)          # max _relevance_score here: 4 (activity) + 1 (companion)
    far = place.get("distance_km") is not None and place["distance_km"] > true_distance_km
    return r, far


def simulate_session(cards: list[dict], places: dict[str, dict], true_distance_km: float,
                     params: dict[str, float], rng: random.Random) -> list[dict]:
    """
    cards: [{"id", "level", "score"}] as dealt. places: {id: pool place with "o", "rel_true", ...}.
    Returns one row per card with the simulated swipe and ratings.
    """
    p = params
    familiarity = rng.gauss(0, 1)
    appetite = rng.gauss(0, 1)
    rows = []
    for card in cards:
        place = places[card["id"]]
        o = place["o"]
        r, far = relevance(place, true_distance_km)
        knew = rng.random() < _sigmoid(p["knew_b0"] + p["knew_fame"] * (1 - o) + p["knew_fam"] * familiarity)
        surprise = (p["s_b0"] + p["s_o"] * o - p["s_knew"] * knew + p["s_r_gap"] * (1 - r)
                    + rng.gauss(0, p["s_noise"]))
        appeal = (p["a_b0"] + p["a_r"] * r + p["a_nov"] * appetite * (o - 0.5) - p["a_far"] * far
                  + rng.gauss(0, p["a_noise"]))
        right = appeal + rng.gauss(0, p["swipe_noise"]) >= p["swipe_cut"]
        rows.append({
            "id": card["id"], "level": card["level"], "score": card["score"], "o": o, "relevance": r,
            "already_knew": knew, "surprise": _likert(surprise), "appeal": _likert(appeal), "right": right,
        })
    return rows
