"""
Phase 2 of the simulation: offline analysis of what collect.py gathered.

    cd backend
    .venv/Scripts/python -m simulation.analyse

Makes no network or LLM calls. Writes simulation/results/summary.json,
tables/*.csv and figures/*.png.

Unit of analysis: a profile (city x theme x ladder level) per strategy. Families
(city x theme) are the independent replications; confidence intervals come from a
cluster bootstrap over families. The slope of a metric on constraint_count is the
mean within-family OLS slope (family fixed effects).
"""
import csv
import json
import math
import random
import statistics
from pathlib import Path

import numpy as np
from scipy import stats

from simulation import config
from simulation.users import simulate_session
from app.services.novelty import banding

import os
ROOT = Path(os.environ.get("SIM_RESULTS") or Path(__file__).resolve().parent / "results")
RAW = ROOT / "raw"
FIG = ROOT / "figures"
TAB = ROOT / "tables"
LEVEL_INDEX = {"low": 0, "medium": 1, "high": 2}
BOOT = 2000
SEED = 20261204


# ── Loading and dealing ──────────────────────────────────────────────────────

def load() -> tuple[dict, dict[str, dict[str, list[dict]]]]:
    pools = json.loads((RAW / "pools.json").read_text(encoding="utf-8"))
    records: dict[str, dict[str, list[dict]]] = {}
    excluded = {x.strip() for x in os.environ.get("SIM_EXCLUDE", "").split(",") if x.strip()}
    for strategy in config.STRATEGIES:
        path = RAW / f"strategy_{strategy}.jsonl"
        if strategy in excluded or not path.exists():
            continue
        by_profile: dict[str, list[dict]] = {}
        for line in path.read_text(encoding="utf-8").splitlines():
            rec = json.loads(line)
            if rec["ok"]:
                by_profile.setdefault(rec["profile_id"], []).append(rec)
        records[strategy] = by_profile
    return pools, records


def decks_for(strategy: str, recs: list[dict], pid: str) -> list[list[dict]]:
    """Every deck to analyse for one profile: re-dealt from stored scores, or as dealt (llm)."""
    if strategy not in config.SCORE_BASED:
        return [r["deck"] for r in recs if r["deck"]]
    decks = []
    for r in recs:
        for deal in range(config.DEALS_PER_PROFILE):
            rng = random.Random(f"{pid}|{strategy}|{r['repeat']}|{deal}")
            picked = banding.select_mixed(r["scores"], config.DECK_SIZE, mode="rank", rng=rng)
            decks.append([{"id": pid_, "level": level, "score": r["scores"][pid_]}
                          for level, ids in picked.items() for pid_ in ids])
    return decks


def _spearman(x, y) -> float:
    if len(x) < 3 or len(set(x)) < 2 or len(set(y)) < 2:
        return float("nan")
    return float(stats.spearmanr(x, y).statistic)


def _nanmean(values) -> float:
    vals = [v for v in values if v is not None and not (isinstance(v, float) and math.isnan(v))]
    return float(np.mean(vals)) if vals else float("nan")


def deck_metrics(deck: list[dict], places: dict[str, dict]) -> dict:
    o = [places[c["id"]]["o"] for c in deck]
    pool_o = float(np.mean([p["o"] for p in places.values()]))
    by_level = {lv: [places[c["id"]]["o"] for c in deck if c["level"] == lv] for lv in LEVEL_INDEX}
    sep = (np.mean(by_level["high"]) - np.mean(by_level["low"])) if by_level["high"] and by_level["low"] else float("nan")
    return {
        "deck_novelty": float(np.mean(o)) if o else float("nan"),
        "deck_wellknown_share": float(np.mean([v < 0.5 for v in o])) if o else float("nan"),
        "band_separation": float(sep),
        "novelty_lift": float(np.mean(o)) - pool_o if o else float("nan"),
        "high_band_novelty": float(np.mean(by_level["high"])) if by_level["high"] else float("nan"),
        "low_band_novelty": float(np.mean(by_level["low"])) if by_level["low"] else float("nan"),
        "band_validity": _spearman([LEVEL_INDEX[c["level"]] for c in deck], o),
        "fill_rate": len(deck) / config.DECK_SIZE,
        "category_diversity": len({places[c["id"]]["category"] for c in deck}) / max(1, len(deck)),
        "deck_relevance": float(np.mean([min(1.0, places[c["id"]]["rel_true"] / 5) for c in deck])) if deck else float("nan"),
    }


# ── Building the profile-level table ─────────────────────────────────────────

POOL_METRICS = ("n_after_filters", "log10_after_filters", "pool_size", "pool_novelty", "pool_notable_share",
                "pool_relevance", "pool_categories")
DECK_METRICS = ("deck_novelty", "novelty_lift", "high_band_novelty", "low_band_novelty",
                "deck_wellknown_share", "band_separation", "band_validity", "fill_rate",
                "category_diversity", "deck_relevance")
SCORE_METRICS = ("score_mean", "score_sd", "score_validity")
USER_METRICS = ("keep_rate", "mean_surprise", "mean_appeal", "serendipity_rate", "already_knew_rate")


def pool_row(info: dict) -> dict:
    pool = info["pool"]
    n_after = info["funnel"]["readable"]
    return {
        "n_after_filters": n_after,
        "log10_after_filters": math.log10(max(1, n_after)),
        "pool_size": len(pool),
        "pool_novelty": float(np.mean([p["o"] for p in pool])) if pool else float("nan"),
        "pool_notable_share": float(np.mean([p["notable"] for p in pool])) if pool else float("nan"),
        "pool_relevance": float(np.mean([min(1.0, p["rel_true"] / 5) for p in pool])) if pool else float("nan"),
        "pool_categories": len({p["category"] for p in pool}),
    }


def simulate_users(strategy_decks: dict[str, dict[str, list]], pools: dict, params: dict,
                   sessions: int, seed: str) -> tuple[dict, list[dict]]:
    """{(strategy, pid): user metrics} and the session-level rows."""
    out, session_rows = {}, []
    for strategy, by_pid in strategy_decks.items():
        for pid, decks in by_pid.items():
            if not decks:
                continue
            info = pools["profiles"][pid]
            places = {p["id"]: p for p in info["pool"]}
            rng = random.Random(f"{seed}|{strategy}|{pid}")
            per_session = []
            for s in range(sessions):
                rows = simulate_session(decks[s % len(decks)], places, config.DISTANCE_KM, params, rng)
                if not rows:
                    continue
                m = {
                    "keep_rate": np.mean([r["right"] for r in rows]),
                    "mean_surprise": np.mean([r["surprise"] for r in rows]),
                    "mean_appeal": np.mean([r["appeal"] for r in rows]),
                    "serendipity_rate": np.mean([r["appeal"] >= 4 and r["surprise"] >= 4 for r in rows]),
                    "already_knew_rate": np.mean([r["already_knew"] for r in rows]),
                }
                per_session.append(m)
                session_rows.append({"strategy": strategy, "profile_id": pid, "level": info["level"], **m})
            out[(strategy, pid)] = {k: float(np.mean([m[k] for m in per_session])) for k in USER_METRICS}
    return out, session_rows


def build_table(pools: dict, records: dict) -> tuple[list[dict], dict[str, dict[str, list]]]:
    rows, all_decks = [], {}
    for strategy, by_pid in records.items():
        all_decks[strategy] = {}
        for pid, recs in by_pid.items():
            info = pools["profiles"][pid]
            places = {p["id"]: p for p in info["pool"]}
            decks = decks_for(strategy, recs, pid)
            all_decks[strategy][pid] = decks
            row = {"strategy": strategy, "profile_id": pid, "city": info["city"], "theme": info["theme"],
                   "family": f"{info['city']}|{info['theme']}", "level": info["level"],
                   "constraint_count": info["constraint_count"], **pool_row(info)}
            dm = [deck_metrics(d, places) for d in decks if d]
            for k in DECK_METRICS:
                row[k] = _nanmean([m[k] for m in dm])
            if strategy in config.SCORE_BASED:
                sc = [r["scores"] for r in recs]
                ids = [p["id"] for p in info["pool"] if all(p["id"] in s for s in sc)]
                mean_score = {i: np.mean([s[i] for s in sc]) for i in ids}
                row["score_mean"] = float(np.mean(list(mean_score.values()))) if ids else float("nan")
                row["score_sd"] = float(np.std(list(mean_score.values()))) if ids else float("nan")
                row["score_validity"] = _spearman([mean_score[i] for i in ids], [places[i]["o"] for i in ids])
                if strategy == "embedding_distance":
                    row["embedding_reference"] = recs[0].get("reference")
            else:
                for k in SCORE_METRICS:
                    row[k] = float("nan")
            row["seconds"] = float(np.mean([r["seconds"] for r in recs]))
            row["llm_calls"] = float(np.mean([r["llm_calls"] for r in recs]))
            rows.append(row)
    return rows, all_decks


# ── Statistics ───────────────────────────────────────────────────────────────

def _family_matrix(rows: list[dict], strategy: str, metric: str) -> tuple[list[str], np.ndarray]:
    fams = sorted({r["family"] for r in rows if r["strategy"] == strategy})
    mat = np.full((len(fams), len(config.LEVELS)), np.nan)
    for r in rows:
        if r["strategy"] == strategy and r["family"] in fams:
            mat[fams.index(r["family"]), config.LEVELS.index(r["level"])] = r.get(metric, np.nan)
    return fams, mat


def _slopes(mat: np.ndarray) -> np.ndarray:
    """Within-family OLS slope per family (NaN-aware)."""
    x = np.array(config.LEVELS, dtype=float)
    out = []
    for y in mat:
        ok = ~np.isnan(y)
        out.append(np.polyfit(x[ok], y[ok], 1)[0] if ok.sum() >= 3 else np.nan)
    return np.array(out)


def summarise(rows: list[dict], metrics: tuple[str, ...], strategies: list[str], rng: np.random.Generator) -> dict:
    out = {}
    for strategy in strategies:
        out[strategy] = {}
        for metric in metrics:
            fams, mat = _family_matrix(rows, strategy, metric)
            if np.all(np.isnan(mat)):
                continue
            slopes = _slopes(mat)
            boot_means, boot_slopes = [], []
            for _ in range(BOOT):
                idx = rng.integers(0, len(fams), len(fams))
                boot_means.append(np.nanmean(mat[idx], axis=0))
                boot_slopes.append(np.nanmean(slopes[idx]))
            boot_means = np.array(boot_means)
            xs = [lv for r in rows for lv in [r["level"]] if r["strategy"] == strategy and not math.isnan(r.get(metric, np.nan))]
            ys = [r[metric] for r in rows if r["strategy"] == strategy and not math.isnan(r.get(metric, np.nan))]
            rho = stats.spearmanr(xs, ys) if len(set(ys)) > 1 else None
            out[strategy][metric] = {
                "by_level": {str(lv): float(np.nanmean(mat[:, i])) for i, lv in enumerate(config.LEVELS)},
                "by_level_ci": {str(lv): [float(np.nanpercentile(boot_means[:, i], 2.5)),
                                          float(np.nanpercentile(boot_means[:, i], 97.5))]
                                for i, lv in enumerate(config.LEVELS)},
                "steps": {f"C{lv}->C{lv + 1}": float(np.nanmean(mat[:, i + 1] - mat[:, i]))
                          for i, lv in enumerate(config.LEVELS[:-1])},
                "slope": float(np.nanmean(slopes)),
                "slope_ci": [float(np.nanpercentile(boot_slopes, 2.5)), float(np.nanpercentile(boot_slopes, 97.5))],
                "spearman_rho": float(rho.statistic) if rho else float("nan"),
                "spearman_p": float(rho.pvalue) if rho else float("nan"),
                "n_profiles": len(ys),
                "family_slopes": {f: float(s) for f, s in zip(fams, slopes)},
            }
    return out


def slope_differences(rows: list[dict], metrics: tuple[str, ...], strategies: list[str],
                      rng: np.random.Generator, reference: str = "llm") -> dict:
    """Slope(strategy) - slope(reference), paired cluster bootstrap over families."""
    out = {}
    if reference not in strategies:
        return out
    for strategy in strategies:
        if strategy == reference:
            continue
        out[strategy] = {}
        for metric in metrics:
            fams_a, mat_a = _family_matrix(rows, strategy, metric)
            fams_b, mat_b = _family_matrix(rows, reference, metric)
            common = [f for f in fams_a if f in fams_b]
            if not common:
                continue
            sa = _slopes(mat_a[[fams_a.index(f) for f in common]])
            sb = _slopes(mat_b[[fams_b.index(f) for f in common]])
            diff = sa - sb
            if np.all(np.isnan(diff)):
                continue
            boot = [np.nanmean(diff[rng.integers(0, len(common), len(common))]) for _ in range(BOOT)]
            out[strategy][metric] = {"diff": float(np.nanmean(diff)),
                                     "ci": [float(np.nanpercentile(boot, 2.5)), float(np.nanpercentile(boot, 97.5))]}
    return out


def power(session_rows: list[dict], metric: str, ns: tuple[int, ...], draws: int = 1000) -> dict:
    """
    Share of simulated studies of n sessions (random constraint levels, as in the real study
    where testers write their own request) in which Spearman(constraint_count, metric) is
    significant at .05 in the same direction as in the full simulation.
    """
    rng = random.Random(SEED)
    out = {}
    for strategy in sorted({r["strategy"] for r in session_rows}):
        rows = [r for r in session_rows if r["strategy"] == strategy]
        if len({r["level"] for r in rows}) < len(config.LEVELS):
            continue  # not every ladder level collected yet
        full = stats.spearmanr([r["level"] for r in rows], [r[metric] for r in rows]).statistic
        sign = np.sign(full)
        out[strategy] = {"full_rho": float(full)}
        for n in ns:
            if n > len(rows):
                continue
            hits = 0
            for _ in range(draws):
                sample = rng.sample(rows, n)
                x, y = [r["level"] for r in sample], [r[metric] for r in sample]
                if len(set(x)) < 2 or len(set(y)) < 2:
                    continue
                res = stats.spearmanr(x, y)
                hits += res.pvalue < 0.05 and np.sign(res.statistic) == sign
            out[strategy][str(n)] = hits / draws
    return out


# ── Figures ──────────────────────────────────────────────────────────────────

# Reference categorical palette (dataviz skill), fixed order: slot follows the strategy.
COLORS = {"llm": "#257de0", "verbalised_sampling": "#f47230", "repeated_sampling": "#00b894",
          "embedding_distance": "#f2a600"}
LABELS = {"llm": "LLM (control)", "verbalised_sampling": "Verbalised sampling",
          "repeated_sampling": "Repeated sampling", "embedding_distance": "Embedding distance"}
MARKERS = {"llm": "o", "verbalised_sampling": "s", "repeated_sampling": "^", "embedding_distance": "D"}
INK, INK2, GRID = "#191919", "#666666", "#e6e6e6"


def _style(ax, title: str, ylabel: str) -> None:
    ax.set_title(title, loc="left", fontsize=10.5, color=INK, pad=8)
    ax.set_ylabel(ylabel, fontsize=9, color=INK2)
    ax.set_xlabel("Number of constraints", fontsize=9, color=INK2)
    ax.set_xticks(config.LEVELS)
    ax.set_xticklabels([f"C{lv}" for lv in config.LEVELS])
    ax.tick_params(colors=INK2, labelsize=8.5, length=0)
    ax.grid(axis="y", color=GRID, linewidth=0.8)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color("#bbbbbb")


def strategy_lines(ax, summary: dict, metric: str, title: str, ylabel: str, label_ends: bool = True) -> None:
    x = np.array(config.LEVELS)
    for strategy in config.STRATEGIES:
        s = summary.get(strategy, {}).get(metric)
        if not s:
            continue
        y = np.array([s["by_level"][str(lv)] for lv in config.LEVELS])
        lo = np.array([s["by_level_ci"][str(lv)][0] for lv in config.LEVELS])
        hi = np.array([s["by_level_ci"][str(lv)][1] for lv in config.LEVELS])
        ax.fill_between(x, lo, hi, color=COLORS[strategy], alpha=0.10, linewidth=0)
        ax.plot(x, y, color=COLORS[strategy], linewidth=2, marker=MARKERS[strategy], markersize=6,
                markeredgecolor="white", markeredgewidth=1.2, label=LABELS[strategy])
    _style(ax, title, ylabel)


def figures(rows: list[dict], summary: dict, user_summary: dict, pw: dict) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({"font.family": "DejaVu Sans", "figure.dpi": 160})
    FIG.mkdir(parents=True, exist_ok=True)

    # 1. Funnel: candidates after the hard filters and novelty of the final pool (strategy-independent).
    pool_rows = [r for r in rows if r["strategy"] == rows[0]["strategy"]]
    fig, axes = plt.subplots(1, 2, figsize=(9, 3.4))
    # Themes are not strategies: they take slots 5-7 of the palette so no colour means two things.
    theme_colors = {"museums": "#ee7fac", "food": "#008a17", "parks": "#6a4ce2"}
    theme_markers = {"museums": "o", "food": "s", "parks": "^"}
    for theme, color in theme_colors.items():
        for ax, metric in zip(axes, ("n_after_filters", "pool_novelty")):
            ys = [np.mean([r[metric] for r in pool_rows if r["theme"] == theme and r["level"] == lv])
                  for lv in config.LEVELS]
            ax.plot(config.LEVELS, ys, color=color, linewidth=2, marker=theme_markers[theme], markersize=6,
                    markeredgecolor="white", label=theme)
    axes[0].set_yscale("log")
    _style(axes[0], "Candidates left after hard filters", "Places (log scale)")
    axes[0].set_yticks([30, 100, 300, 1000, 3000])
    axes[0].set_yticklabels(["30", "100", "300", "1,000", "3,000"])
    axes[0].minorticks_off()
    _style(axes[1], "Objective novelty of the 40-place pool", "Mean novelty (0-1)")
    axes[1].legend(frameon=False, fontsize=8.5, loc="best")
    fig.tight_layout()
    fig.savefig(FIG / "fig1_pool_funnel.png")
    plt.close(fig)

    # 2. Deck novelty and band validity per strategy.
    fig, axes = plt.subplots(1, 2, figsize=(9, 3.6))
    strategy_lines(axes[0], summary, "deck_novelty", "Objective novelty of the dealt deck", "Mean novelty (0-1)")
    strategy_lines(axes[1], summary, "band_separation", "High-band minus low-band novelty", "Difference (0-1)")
    axes[1].axhline(0, color="#bbbbbb", linewidth=0.8)
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="lower center", ncol=4, frameon=False, fontsize=8.5)
    fig.tight_layout(rect=(0, 0.08, 1, 1))
    fig.savefig(FIG / "fig2_deck_novelty.png")
    plt.close(fig)

    # 3. Does the algorithm's own score still track objective novelty? (score-based only)
    fig, axes = plt.subplots(1, 2, figsize=(9, 3.6))
    strategy_lines(axes[0], summary, "score_validity", "Score vs objective novelty (pool)", "Spearman rho")
    strategy_lines(axes[1], summary, "score_sd", "Spread of novelty scores in the pool", "SD of score")
    axes[0].axhline(0, color="#bbbbbb", linewidth=0.8)
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="lower center", ncol=4, frameon=False, fontsize=8.5)
    fig.tight_layout(rect=(0, 0.08, 1, 1))
    fig.savefig(FIG / "fig3_score_validity.png")
    plt.close(fig)

    # 4. Simulated testers.
    fig, axes = plt.subplots(1, 3, figsize=(11, 3.6))
    strategy_lines(axes[0], user_summary, "mean_surprise", "Mean surprise (sim.)", "Rating 1-5")
    strategy_lines(axes[1], user_summary, "serendipity_rate", "Serendipity rate (sim.)", "Share of cards")
    strategy_lines(axes[2], user_summary, "keep_rate", "Keep rate (sim.)", "Share swiped right")
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="lower center", ncol=4, frameon=False, fontsize=8.5)
    fig.tight_layout(rect=(0, 0.08, 1, 1))
    fig.savefig(FIG / "fig4_sim_users.png")
    plt.close(fig)

    # 5. Power for the real study.
    fig, ax = plt.subplots(figsize=(5.6, 3.6))
    for strategy in config.STRATEGIES:
        if strategy not in pw:
            continue
        ns = [int(k) for k in pw[strategy] if k.isdigit()]
        ax.plot(ns, [pw[strategy][str(n)] for n in ns], color=COLORS[strategy], linewidth=2,
                marker=MARKERS[strategy], markersize=6, markeredgecolor="white", label=LABELS[strategy])
    ax.axhline(0.8, color="#999999", linewidth=0.8, linestyle="--")
    _style(ax, "Power to detect the constraint effect on surprise", "Power")
    ax.set_xscale("log")
    ax.set_xticks([5, 10, 20, 40, 80, 160, 320])
    ax.set_xticklabels(["5", "10", "20", "40", "80", "160", "320"])
    ax.minorticks_off()
    ax.set_xlabel("Sessions per algorithm", fontsize=9, color=INK2)
    ax.set_ylim(0, 1.02)
    ax.legend(frameon=False, fontsize=8, loc="lower right")
    fig.tight_layout()
    fig.savefig(FIG / "fig5_power.png")
    plt.close(fig)


# ── Main ─────────────────────────────────────────────────────────────────────

def _write_csv(path: Path, rows: list[dict]) -> None:
    keys = list(dict.fromkeys(k for r in rows for k in r))
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=keys)
        w.writeheader()
        w.writerows(rows)


def main() -> None:
    pools, records = load()
    strategies = [s for s in config.STRATEGIES if s in records]
    rng = np.random.default_rng(SEED)
    rows, decks = build_table(pools, records)

    user, session_rows = simulate_users(decks, pools, config.USER_PARAMS, config.SESSIONS_PER_PROFILE, "base")
    for r in rows:
        r.update(user.get((r["strategy"], r["profile_id"]), {}))

    metrics = POOL_METRICS + DECK_METRICS + SCORE_METRICS
    summary = summarise(rows, metrics, strategies, rng)
    user_summary = summarise(rows, USER_METRICS, strategies, rng)
    diffs = slope_differences(rows, ("deck_novelty", "band_separation") + USER_METRICS, strategies, rng)

    sensitivity = {}
    for name, overrides in config.SENSITIVITY.items():
        params = dict(config.USER_PARAMS, **overrides)
        u, _ = simulate_users(decks, pools, params, 20, f"sens|{name}")
        alt = [dict(r, **u.get((r["strategy"], r["profile_id"]), {})) for r in rows]
        s = summarise(alt, ("mean_surprise", "serendipity_rate", "keep_rate"), strategies, np.random.default_rng(SEED))
        sensitivity[name] = {st: {m: {"slope": v["slope"], "slope_ci": v["slope_ci"]} for m, v in s[st].items()}
                             for st in s}

    ns = (5, 10, 20, 40, 80, 160, 320)
    pw = {"mean_surprise": power(session_rows, "mean_surprise", ns),
          "serendipity_rate": power(session_rows, "serendipity_rate", ns)}

    TAB.mkdir(parents=True, exist_ok=True)
    _write_csv(TAB / "profiles.csv", rows)
    _write_csv(TAB / "sessions.csv", session_rows)
    funnel = [{"profile_id": pid, **info["funnel"], "constraint_count": info["constraint_count"]}
              for pid, info in pools["profiles"].items()]
    _write_csv(TAB / "funnel.csv", funnel)

    meta = {
        "cities": pools["cities"],
        "n_profiles": len(pools["profiles"]),
        "constraint_count_matches_level": all(i["constraint_count"] == i["level"] for i in pools["profiles"].values()),
        "records": {s: sum(len(v) for v in records[s].values()) for s in strategies},
        "failed": {s: sum(1 for line in (RAW / f"strategy_{s}.jsonl").read_text(encoding="utf-8").splitlines()
                          if not json.loads(line)["ok"]) for s in strategies},
        "model": next((r["model"] for s in strategies for v in records[s].values() for r in v), None),
        "provider": next((r["provider"] for s in strategies for v in records[s].values() for r in v), None),
        "deals_per_profile": config.DEALS_PER_PROFILE,
        "sessions_per_profile": config.SESSIONS_PER_PROFILE,
        "user_params": config.USER_PARAMS,
        "cost": {s: {"seconds_mean": float(np.mean([r["seconds"] for r in rows if r["strategy"] == s])),
                     "llm_calls_mean": float(np.mean([r["llm_calls"] for r in rows if r["strategy"] == s]))}
                 for s in strategies},
        "embedding_reference_by_level": {str(lv): sorted({r.get("embedding_reference") for r in rows
                                                          if r["strategy"] == "embedding_distance" and r["level"] == lv} - {None})
                                         for lv in config.LEVELS},
    }
    out = {"meta": meta, "algorithmic": summary, "sim_users": user_summary, "slope_vs_llm": diffs,
           "sensitivity": sensitivity, "power": pw}
    (ROOT / "summary.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    figures(rows, summary, user_summary, pw["mean_surprise"])
    print(f"Wrote {ROOT / 'summary.json'}, {len(rows)} profile rows, {len(session_rows)} sessions, figures in {FIG}")


if __name__ == "__main__":
    main()
