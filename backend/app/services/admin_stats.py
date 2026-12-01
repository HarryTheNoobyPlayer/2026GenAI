"""
KPI summaries for the admin panel, computed from queries.card_rows() and
queries.list_sessions(). Pure functions: no database or LLM access.

  A1 keep rate         right swipes / swiped cards
  A4 serendipity rate  cards rated >= 4 on both appeal and surprise / rated cards
  A5 strategy compare  keep rate, mean surprise, serendipity by novelty_strategy
  B2 novelty check     Spearman(novelty_score, surprise) over rated cards
"""
import math
from statistics import fmean

from scipy.stats import spearmanr

LEVELS = ("low", "medium", "high")
SERENDIPITY_MIN = 4


def _rate(numerator: int, denominator: int) -> float | None:
    return round(numerator / denominator, 3) if denominator else None


def _mean(values: list[float]) -> float | None:
    return round(fmean(values), 2) if values else None


def card_stats(rows: list[dict]) -> dict:
    """Counts and rates for one group of card rows."""
    swiped = [r for r in rows if r["direction"]]
    rated = [r for r in rows if r["appeal"] is not None]
    kept = sum(r["direction"] == "right" for r in swiped)
    serendipitous = sum(r["appeal"] >= SERENDIPITY_MIN and r["surprise"] >= SERENDIPITY_MIN for r in rated)
    return {
        "shown": len(rows),
        "swiped": len(swiped),
        "kept": kept,
        "keep_rate": _rate(kept, len(swiped)),
        "rated": len(rated),
        "mean_appeal": _mean([r["appeal"] for r in rated]),
        "mean_surprise": _mean([r["surprise"] for r in rated]),
        "serendipity_rate": _rate(serendipitous, len(rated)),
        "already_knew_rate": _rate(sum(bool(r["already_knew"]) for r in rated), len(rated)),
        "mean_novelty_score": _mean([r["novelty_score"] for r in rows]),
    }


def novelty_check(rows: list[dict]) -> dict:
    """B2: Spearman correlation between the logged novelty score and the surprise rating."""
    rated = [r for r in rows if r["surprise"] is not None]
    result = {"n": len(rated), "rho": None, "p": None, "note": None}
    if len(rated) < 3:
        result["note"] = "needs at least 3 rated cards"
        return result
    scores = [r["novelty_score"] for r in rated]
    surprise = [r["surprise"] for r in rated]
    if len(set(scores)) < 2 or len(set(surprise)) < 2:
        result["note"] = "no variation in novelty score or in surprise"
        return result
    rho, p = spearmanr(scores, surprise)
    if math.isnan(rho):
        result["note"] = "correlation undefined"
        return result
    result.update(rho=round(float(rho), 3), p=round(float(p), 4))
    return result


def session_summary(session: dict, rows: list[dict]) -> dict:
    """One line of the session list."""
    profile = session["profile"]
    stats = card_stats(rows)
    return {
        "session_id": session["session_id"],
        "created_at": session["created_at"],
        "destination": profile.get("destination"),
        "constraint_count": profile.get("constraint_count"),
        "novelty_strategy": session.get("novelty_strategy"),
        "llm_model": session.get("llm_model"),
        "data_source": session.get("data_source"),
        "pool_size": session.get("pool_size"),
        "requested_count": session.get("requested_count"),
        "cards": stats["shown"],
        "swiped": stats["swiped"],
        "kept": stats["kept"],
        "rated": stats["rated"],
        "complete": stats["shown"] > 0 and stats["rated"] == stats["shown"],
    }


def overview(sessions: list[dict], rows: list[dict]) -> dict:
    by_session: dict[str, list[dict]] = {}
    for row in rows:
        by_session.setdefault(row["session_id"], []).append(row)

    # A5: by novelty strategy
    strategies = sorted({s.get("novelty_strategy") for s in sessions if s.get("novelty_strategy")})
    by_strategy = []
    for strategy in strategies:
        group = [s for s in sessions if s.get("novelty_strategy") == strategy]
        group_rows = [r for s in group for r in by_session.get(s["session_id"], [])]
        by_strategy.append({
            "strategy": strategy,
            "sessions": len(group),
            **card_stats(group_rows),
            "novelty_check": novelty_check(group_rows),
        })

    # A6-lite: by constraint count (kept for backward compat)
    by_constraints = []
    counts = sorted({s["profile"].get("constraint_count") for s in sessions}, key=lambda c: (c is None, c))
    for count in counts:
        group = [s for s in sessions if s["profile"].get("constraint_count") == count]
        group_rows = [r for s in group for r in by_session.get(s["session_id"], [])]
        pool_sizes = [s["pool_size"] for s in group if s.get("pool_size") is not None]
        with_request = [s for s in group if s.get("requested_count")]
        delivered = sum(len(by_session.get(s["session_id"], [])) for s in with_request)
        by_constraints.append({
            "constraint_count": count,
            "sessions": len(group),
            "mean_pool_size": _mean(pool_sizes),
            "fill_rate": _rate(delivered, sum(s["requested_count"] for s in with_request)),
            **card_stats(group_rows),
        })

    return {
        "totals": {
            "sessions": len(sessions),
            "complete_sessions": sum(
                session_summary(s, by_session.get(s["session_id"], []))["complete"] for s in sessions),
            **card_stats(rows),
        },
        "by_level": {level: card_stats([r for r in rows if r["novelty_level"] == level]) for level in LEVELS},
        "by_strategy": by_strategy,
        "by_constraint_count": by_constraints,
        "novelty_check": novelty_check(rows),
    }
