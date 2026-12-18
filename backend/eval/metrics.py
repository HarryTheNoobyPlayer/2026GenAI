"""
Pure helpers for the eval script: interpreter field matching (B3), descriptive
statistics, CALL_LOG aggregation (C1/C2) and Spearman correlation.

No app imports here, so this module is safe to import anywhere (tests included)
without triggering llm_client's import-time env reading.
"""
import math
import re
import statistics
import unicodedata
import warnings
from collections import Counter, defaultdict
from typing import Any, Iterable

import numpy as np
from scipy import stats as sps

# ── Targets (planning document, section 5 KPIs) ──────────────────────────

C1_TARGET = 0.95       # first-try valid rate, per caller
C2_TARGET_S = 10.0     # p95 latency in seconds
B3_TARGET = 0.85       # interpreter field accuracy (planning document "week 1 test": below ~85% -> bigger model)

# ── B3: interpreter field matching ───────────────────────────────────────────

# TripProfile fields the interpreter extracts (constraint_count is computed in code, not labelled).
FIELDS = (
    "destination", "dates", "budget_per_day", "distance_km", "activity_type",
    "travel_style", "extra_wishes", "companion_type", "indoor_outdoor", "time_of_day",
)

# contains: every content word of the label must appear in the reply (extra detail is fine)
# lenient:  label words within reply words, or reply words within label words
# number:   within NUM_ABS_TOL or NUM_REL_TOL of the label
# exact:    case-insensitive equality (enums)
# set:      same set of values, order and case ignored
FIELD_RULES = {
    "destination": "contains",
    "dates": "contains",
    "budget_per_day": "number",
    "distance_km": "number",
    "activity_type": "lenient",
    "travel_style": "lenient",
    "extra_wishes": "lenient",
    "companion_type": "exact",
    "indoor_outdoor": "set",
    "time_of_day": "set",
}
NUM_ABS_TOL = 0.5
NUM_REL_TOL = 0.10

_STOPWORDS = {
    "a", "an", "the", "and", "or", "of", "in", "on", "for", "to", "with", "at",
    "around", "during", "per", "my", "our", "some", "too", "very", "is", "are",
}
_NUMBER_WORDS = {
    "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6",
    "seven": "7", "eight": "8", "nine": "9", "ten": "10", "eleven": "11", "twelve": "12",
}
# A required field the user never stated (e.g. dates) may come back blank or as a placeholder.
_PLACEHOLDER_TOKENS = {"unspecified", "flexible", "unknown", "any", "anytime", "tbd", "none", "open", "undecided"}
_PLACEHOLDER_PHRASES = ("not specified", "not mentioned", "not provided", "not given", "not stated", "n a")


def is_empty(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    if isinstance(value, (list, tuple, set)):
        return len(value) == 0
    return False


def normalise(text: Any) -> str:
    """Lowercase, strip accents and punctuation, collapse whitespace."""
    text = unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode()
    return " ".join(re.findall(r"[a-z0-9]+", text.lower()))


def _stem(token: str) -> str:
    if token.isdigit():
        return token
    if len(token) > 4 and token.endswith("ies"):
        return token[:-3] + "y"
    if len(token) > 3 and token.endswith("s") and not token.endswith("ss"):
        return token[:-1]
    return token


def content_tokens(text: Any) -> set[str]:
    """Content words of a free-text value: normalised, number words as digits, crude singular."""
    tokens = set()
    for tok in normalise(text).split():
        tok = _NUMBER_WORDS.get(tok, tok)
        if tok in _STOPWORDS or (len(tok) == 1 and not tok.isdigit()):
            continue
        tokens.add(_stem(tok))
    return tokens


def _is_placeholder(value: Any) -> bool:
    if is_empty(value):
        return True
    norm = normalise(value)
    return bool(set(norm.split()) & _PLACEHOLDER_TOKENS) or any(p in norm for p in _PLACEHOLDER_PHRASES)


def _as_list(value: Any) -> list:
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        return list(value)
    return [value]


def _match_one(rule: str, got: Any, expected: Any) -> bool:
    if isinstance(expected, dict) and expected.get("unstated"):
        return _is_placeholder(got)
    if is_empty(expected):
        return is_empty(got)
    if is_empty(got):
        return False

    if rule == "number":
        if isinstance(got, bool):
            return False
        try:
            g, e = float(got), float(expected)
        except (TypeError, ValueError):
            return False
        return abs(g - e) <= max(NUM_ABS_TOL, NUM_REL_TOL * abs(e))
    if rule == "exact":
        return normalise(got) == normalise(expected)
    if rule == "set":
        return {normalise(v) for v in _as_list(got)} == {normalise(v) for v in _as_list(expected)}

    g, e = content_tokens(got), content_tokens(expected)
    if not e or not g:
        return normalise(got) == normalise(expected)
    if rule == "contains":
        return e <= g
    if rule == "lenient":
        return e <= g or g <= e
    raise ValueError(f"unknown match rule {rule!r}")


def field_match(field: str, got: Any, expected: Any) -> bool:
    """
    Does the interpreter's value for `field` match the label?

    `expected` is a plain value, {"any_of": [v1, v2, ...]} (any alternative may
    match, null included), or {"unstated": true} for a required field the user
    never mentioned (blank or a placeholder such as "not specified" counts).
    """
    rule = FIELD_RULES[field]
    if isinstance(expected, dict) and "any_of" in expected:
        return any(_match_one(rule, got, alt) for alt in expected["any_of"])
    return _match_one(rule, got, expected)


# ── Descriptive statistics ───────────────────────────────────────────────────

def _r(x: float | None, nd: int = 4) -> float | None:
    if x is None or not math.isfinite(x):
        return None
    return round(float(x), nd)


def latency_summary(values: Iterable[float]) -> dict[str, Any]:
    """n, p50, p95 (numpy.percentile, linear), mean, max in seconds."""
    vals = [float(v) for v in values]
    if not vals:
        return {"n": 0, "p50": None, "p95": None, "mean": None, "max": None}
    arr = np.asarray(vals)
    return {
        "n": len(vals),
        "p50": _r(np.percentile(arr, 50), 3),
        "p95": _r(np.percentile(arr, 95), 3),
        "mean": _r(arr.mean(), 3),
        "max": _r(arr.max(), 3),
    }


def describe(values: Iterable[float]) -> dict[str, Any]:
    """n, mean, sample sd, min, max."""
    vals = [float(v) for v in values]
    if not vals:
        return {"n": 0, "mean": None, "sd": None, "min": None, "max": None}
    return {
        "n": len(vals),
        "mean": _r(statistics.fmean(vals)),
        "sd": _r(statistics.stdev(vals)) if len(vals) > 1 else 0.0,
        "min": _r(min(vals)),
        "max": _r(max(vals)),
    }


def score_distribution(values: Iterable[float]) -> dict[str, Any]:
    """describe() plus distinct values, share of the most common value and a 5-bin histogram."""
    vals = [round(float(v), 4) for v in values]
    out = describe(vals)
    if not vals:
        out.update(distinct=0, max_tie_share=None, histogram=[0] * 5)
        return out
    hist = [0] * 5  # bins of width 0.2; 1.0 goes in the top bin
    for v in vals:
        hist[min(4, max(0, int(v * 5)))] += 1
    out.update(
        distinct=len(set(vals)),
        max_tie_share=_r(Counter(vals).most_common(1)[0][1] / len(vals), 3),
        histogram=hist,
    )
    return out


def spearman(x: list[float], y: list[float]) -> dict[str, Any]:
    """scipy Spearman rho with p-value; rho is None when undefined (n < 3 or a constant input)."""
    n = len(x)
    if n < 3:
        return {"rho": None, "p": None, "n": n, "note": "fewer than 3 paired values"}
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        res = sps.spearmanr(x, y)
    rho, p = float(res.statistic), float(res.pvalue)
    if not math.isfinite(rho):
        return {"rho": None, "p": None, "n": n, "note": "undefined: one side is constant"}
    return {"rho": _r(rho), "p": _r(p, 6), "n": n}


# ── C1 / C2 from llm_client.CALL_LOG ─────────────────────────────────────────

def _api_error_first_attempt(rec: Any) -> bool:
    """The transport failed before the model produced anything, so the reply's validity is unknown."""
    return (rec.error or "").startswith("api:") and rec.attempts == 1


def call_stats(records: Iterable[Any]) -> dict[str, dict[str, Any]]:
    """
    Per-tag C1/C2 summary of CallRecords.

    c1_first_try_valid_rate: first-try valid / calls where the model replied at least
        once (an API error on the first attempt says nothing about output validity;
        those are counted in api_errors instead).
    eventual_success_rate:  valid output in the end / all calls (API errors included).
    latency_s:               per call, all attempts, failed calls included.
    """
    by_tag: dict[str, list] = defaultdict(list)
    for rec in records:
        by_tag[rec.tag].append(rec)

    out: dict[str, dict[str, Any]] = {}
    for tag in sorted(by_tag):
        recs = by_tag[tag]
        answered = [r for r in recs if not _api_error_first_attempt(r)]
        c1 = sum(r.first_try_ok for r in answered) / len(answered) if answered else None
        lat = latency_summary(r.latency_s for r in recs)
        out[tag] = {
            "calls": len(recs),
            "api_errors": sum((r.error or "").startswith("api:") for r in recs),
            "failed_calls": sum(not r.ok for r in recs),
            "c1_first_try_valid_rate": _r(c1),
            "c1_target": C1_TARGET,
            "c1_pass": None if c1 is None else c1 >= C1_TARGET,
            "eventual_success_rate": _r(sum(r.ok for r in recs) / len(recs)),
            "mean_attempts": _r(statistics.fmean(r.attempts for r in recs), 3),
            "latency_s": lat,
            "c2_target_p95_s": C2_TARGET_S,
            "c2_pass": None if lat["p95"] is None else lat["p95"] <= C2_TARGET_S,
            "errors": sorted({(r.error or "")[:200] for r in recs if r.error})[:10],
        }
    return out
