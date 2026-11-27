"""
Model evaluation: C1 valid outputs, C2 waiting time, C3 variety, B3 interpreter
accuracy, and calibration of verbalised-sampling typicality.

    cd backend
    .venv/bin/python -m eval.run_eval --fake                    # offline, all suites
    .venv/bin/python -m eval.run_eval --suite interpreter       # real model from ../.env
    .venv/bin/python -m eval.run_eval --suite curation --strategies llm,verbalised_sampling,repeated_sampling

See eval/README.md for what each number means and the targets.
"""
# llm_client, banding and repeated_sampling read env vars at import time, so the
# repo-root .env has to be loaded before anything under app.* is imported.
from pathlib import Path

from dotenv import load_dotenv

EVAL_DIR = Path(__file__).resolve().parent
REPO_ROOT = EVAL_DIR.parent.parent
load_dotenv(REPO_ROOT / ".env")  # no-op if the file is missing

import argparse  # noqa: E402
import itertools  # noqa: E402
import json  # noqa: E402
import logging  # noqa: E402
import math  # noqa: E402
import random  # noqa: E402
import re  # noqa: E402
import statistics  # noqa: E402
import sys  # noqa: E402
import textwrap  # noqa: E402
import time  # noqa: E402
from collections import Counter  # noqa: E402
from datetime import datetime  # noqa: E402
from typing import Any  # noqa: E402

from app.models.schemas import TripProfile  # noqa: E402
from app.services import llm_client  # noqa: E402
from app.services.data import mock_pool  # noqa: E402
from app.services.interpreter import count_constraints, interpret  # noqa: E402
from app.services.novelty import banding, embedding_distance, llm_curator, repeated_sampling, verbalised_sampling  # noqa: E402
from eval import metrics  # noqa: E402
from eval.fake_llm import FakeLLM, fake_embed  # noqa: E402

logger = logging.getLogger("eval")

SUITES = ("interpreter", "curation", "calibration")
STRATEGIES = {
    "llm": llm_curator.curate,
    "verbalised_sampling": verbalised_sampling.curate,
    "repeated_sampling": repeated_sampling.curate,  # REPEATED_SAMPLING_RUNS calls per curate()
}
# A typicality spread below these looks clustered (the known small-model failure mode).
CLUSTER_SD = 0.10
CLUSTER_DISTINCT_SHARE = 0.4


# ── CLI ──────────────────────────────────────────────────────────────────────

def _csv(text: str) -> list[str]:
    return [t.strip() for t in text.split(",") if t.strip()]


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        prog="python -m eval.run_eval",
        description="Evaluate the LLM pipeline against the pre-study targets (C1, C2, C3, B3, calibration).",
    )
    p.add_argument("--suite", nargs="+", choices=[*SUITES, "all"], default=["all"],
                   help="suites to run (default: all)")
    p.add_argument("--fake", action="store_true",
                   help="use the offline fake LLM (no API key; no network with --pool mock)")
    p.add_argument("--strategies", default="llm,verbalised_sampling",
                   help="curation strategies, comma-separated: llm, verbalised_sampling, repeated_sampling "
                        "(repeated_sampling costs REPEATED_SAMPLING_RUNS calls per curate) (default: %(default)s)")
    p.add_argument("--levels", default=",".join(banding.LEVELS), help="novelty levels (default: %(default)s)")
    p.add_argument("--runs", type=int, default=20, help="curate() calls per strategy and level (default: 20)")
    p.add_argument("--count", type=int, default=5, help="places requested per curate() call (default: 5)")
    p.add_argument("--vs-repeats", type=int, default=3,
                   help="score_typicality repeats for calibration (default: 3)")
    p.add_argument("--rs-runs", type=int, default=None,
                   help="pick_frequencies runs for calibration (default: REPEATED_SAMPLING_RUNS, 20)")
    p.add_argument("--embedding", action="store_true",
                   help="calibration: also compare with embedding-distance novelty "
                        "(needs EMBEDDING_MODEL on EMBEDDING_BASE_URL; --fake uses a fake embedder)")
    p.add_argument("--embedding-reference", choices=embedding_distance.REFERENCES, default="auto",
                   help="embedding reference vector (default: %(default)s)")
    p.add_argument("--cases", type=Path, default=EVAL_DIR / "interpreter_cases.json",
                   help="labelled interpreter requests (default: eval/interpreter_cases.json)")
    p.add_argument("--pool", choices=["mock", "osm"], default="mock", help="candidate pool (default: mock)")
    p.add_argument("--destination", default="Amsterdam", help="destination for --pool osm (default: Amsterdam)")
    p.add_argument("--seed", type=int, default=0, help="seeds the fake LLM and prompt shuffles (default: 0)")
    p.add_argument("--out", type=Path, default=EVAL_DIR / "results", help="output directory (default: eval/results/)")
    p.add_argument("--fake-invalid-rate", type=float, default=0.08,
                   help="share of fake replies that are invalid (default: 0.08)")
    p.add_argument("-v", "--verbose", action="store_true", help="show INFO logs from the app modules")
    args = p.parse_args(argv)

    args.suites = SUITES if "all" in args.suite else tuple(s for s in SUITES if s in args.suite)
    args.strategy_list = _csv(args.strategies)
    if not args.strategy_list or set(args.strategy_list) - set(STRATEGIES):
        p.error(f"--strategies must be a comma-separated subset of {', '.join(STRATEGIES)}")
    args.level_list = _csv(args.levels)
    if not args.level_list or set(args.level_list) - set(banding.LEVELS):
        p.error(f"--levels must be a comma-separated subset of {', '.join(banding.LEVELS)}")
    for name in ("runs", "count", "vs_repeats", "rs_runs"):
        value = getattr(args, name)
        if value is not None and value < 1:
            p.error(f"--{name.replace('_', '-')} must be >= 1")
    if not 0.0 <= args.fake_invalid_rate <= 1.0:
        p.error("--fake-invalid-rate must be between 0 and 1")
    if args.pool == "mock" and args.destination.strip().lower() != "amsterdam":
        p.error("the mock pool is Amsterdam only; use --pool osm for other destinations")
    return args


# ── Helpers ──────────────────────────────────────────────────────────────────

def _err(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {exc}"[:300]


def _progress(msg: str | None) -> None:
    if sys.stderr.isatty():
        sys.stderr.write("\r\033[K" + (msg or ""))
        sys.stderr.flush()


def _copy(pool: list[dict]) -> list[dict]:
    return [dict(p) for p in pool]


def _jsonable(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {str(k): _jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set)):
        return [_jsonable(v) for v in obj]
    if isinstance(obj, Path):
        return str(obj)
    if hasattr(obj, "item") and not isinstance(obj, (str, bytes)):  # numpy scalars
        obj = obj.item()
    if isinstance(obj, float) and not math.isfinite(obj):
        return None
    return obj


def _slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", text).strip("-") or "unknown"


def base_profile(destination: str) -> TripProfile:
    """The fixed request the curation and calibration suites repeat."""
    profile = TripProfile(destination=destination, dates="3 days", companion_type="couple")
    profile.constraint_count = count_constraints(profile)
    return profile


def load_pool(args: argparse.Namespace, profile: TripProfile) -> tuple[list[dict], dict]:
    if args.pool == "osm":
        from app.services.data import osm_pool  # network on a cache miss (backend/.osm_cache/)
        pool = osm_pool.get_candidate_pool(profile)
    else:
        pool = mock_pool.get_candidate_pool(profile)
    pool = list({p["id"]: dict(p) for p in pool}.values())
    mock_ids = {p["id"] for p in mock_pool.MOCK_POOL}
    info = {
        "source": args.pool,
        "destination": profile.destination,
        "size": len(pool),
        "fell_back_to_mock": args.pool == "osm" and bool(pool) and all(p["id"] in mock_ids for p in pool),
        "places": {p["id"]: p["name"] for p in pool},
    }
    return pool, info


# ── Suite 1: interpreter (B3) ────────────────────────────────────────────────

def _check_cases(cases: Any, path: Path) -> None:
    if not isinstance(cases, list) or not cases:
        raise ValueError(f"{path}: 'cases' must be a non-empty list")
    ids = [c.get("id") for c in cases]
    if len(set(ids)) != len(ids):
        raise ValueError(f"{path}: case ids must be unique")
    for c in cases:
        if not isinstance(c.get("text"), str) or not isinstance(c.get("expected"), dict):
            raise ValueError(f"{path}: case {c.get('id')!r} needs 'text' and 'expected'")
        keys = set(c["expected"])
        if keys != set(metrics.FIELDS):
            raise ValueError(
                f"{path}: case {c['id']!r} must label exactly {list(metrics.FIELDS)}; "
                f"missing {sorted(set(metrics.FIELDS) - keys)}, extra {sorted(keys - set(metrics.FIELDS))}"
            )


def run_interpreter(args: argparse.Namespace) -> dict:
    data = json.loads(args.cases.read_text(encoding="utf-8"))
    cases = data.get("cases")
    _check_cases(cases, args.cases)

    rows = []
    for i, case in enumerate(cases, start=1):
        _progress(f"interpreter {i}/{len(cases)}")
        start = time.perf_counter()
        try:
            got, error = interpret(case["text"]).model_dump(), None
        except Exception as exc:  # one bad call must not end the run
            got, error = None, _err(exc)
        latency = time.perf_counter() - start
        correct = {
            f: got is not None and metrics.field_match(f, got.get(f), case["expected"][f])
            for f in metrics.FIELDS
        }
        rows.append({
            "id": case["id"],
            "text": case["text"],
            "ok": got is not None,
            "error": error,
            "latency_s": round(latency, 3),
            "correct_fields": sum(correct.values()),
            "wrong_fields": [f for f, ok in correct.items() if not ok],
            "got": got,
            "expected": case["expected"],
        })

    n_fields = len(metrics.FIELDS)
    total = len(rows) * n_fields
    correct_total = sum(r["correct_fields"] for r in rows)
    ok_rows = [r for r in rows if r["ok"]]
    accuracy = correct_total / total
    return {
        "labels_status": data.get("_meta", {}).get("status"),
        "cases_file": args.cases,
        "n_cases": len(rows),
        "failed_calls": len(rows) - len(ok_rows),
        "b3_field_accuracy": round(accuracy, 4),
        "correct_fields": correct_total,
        "total_fields": total,
        "b3_field_accuracy_successful_calls": (
            round(sum(r["correct_fields"] for r in ok_rows) / (len(ok_rows) * n_fields), 4) if ok_rows else None
        ),
        "b3_target": metrics.B3_TARGET,
        "b3_pass": accuracy >= metrics.B3_TARGET,
        "per_field_accuracy": {
            f: round(sum(f not in r["wrong_fields"] for r in rows) / len(rows), 4) for f in metrics.FIELDS
        },
        "interpret_latency_s": metrics.latency_summary(r["latency_s"] for r in rows),
        "cases": rows,
    }


# ── Suite 2: curation (C3, fill rate, end-to-end latency) ────────────────────

def _level_stats(runs: int, count: int, delivered: list[int], picks: list[str], scores: list[float],
                 latencies: list[float], errors: list[str]) -> dict:
    requested = runs * count
    unique = len(set(picks))
    return {
        "runs": runs,
        "failed_runs": len(errors),
        "requested": requested,
        "delivered": sum(delivered),
        "fill_rate": round(sum(delivered) / requested, 4),
        "unique_places": unique,
        "total_picks": len(picks),
        "c3_variety": round(unique / len(picks), 4) if picks else None,
        "latency_s": metrics.latency_summary(latencies),
        "novelty_score": metrics.describe(scores),
        "pick_counts": dict(Counter(picks).most_common()),
        "errors": errors[:10],
    }


def run_curation(args: argparse.Namespace, profile: TripProfile, pool: list[dict]) -> dict:
    out: dict[str, Any] = {
        "profile": profile.model_dump(),
        "runs": args.runs,
        "count": args.count,
        "levels": args.level_list,
        "banding": banding.BANDING_MODE,
        "strategies": {},
    }
    for name in args.strategy_list:
        curate = STRATEGIES[name]
        levels: dict[str, dict] = {}
        all_picks: list[str] = []
        all_lat: list[float] = []
        all_delivered: list[int] = []
        all_errors = 0
        for level in args.level_list:
            delivered, picks, scores, latencies, errors = [], [], [], [], []
            for i in range(args.runs):
                _progress(f"curation {name} {level} {i + 1}/{args.runs}")
                start = time.perf_counter()
                try:
                    places = curate(profile, _copy(pool), level, args.count)
                except Exception as exc:  # counted as a failed run with 0 cards delivered
                    places = []
                    errors.append(_err(exc))
                latencies.append(time.perf_counter() - start)
                delivered.append(len(places))
                picks += [p.id for p in places]
                scores += [p.novelty_score for p in places]
            levels[level] = _level_stats(args.runs, args.count, delivered, picks, scores, latencies, errors)
            all_picks += picks
            all_lat += latencies
            all_delivered += delivered
            all_errors += len(errors)

        means = [levels[lv]["novelty_score"]["mean"] for lv in banding.LEVELS if lv in levels]
        lat = metrics.latency_summary(all_lat)
        out["strategies"][name] = {
            "novelty_score_measured": name != "llm",  # the baseline returns a nominal score per band
            "levels": levels,
            "overall": {
                "runs": len(all_delivered),
                "failed_runs": all_errors,
                "fill_rate": round(sum(all_delivered) / (len(all_delivered) * args.count), 4),
                "unique_places": len(set(all_picks)),
                "total_picks": len(all_picks),
                "c3_variety": round(len(set(all_picks)) / len(all_picks), 4) if all_picks else None,
                "latency_s": lat,
                "c2_e2e_target_p95_s": metrics.C2_TARGET_S,
                "c2_e2e_pass": None if lat["p95"] is None else lat["p95"] <= metrics.C2_TARGET_S,
            },
            "novelty_mean_increases_with_level": (
                all(a < b for a, b in itertools.pairwise(means))
                if len(means) > 1 and None not in means else None
            ),
        }
    return out


# ── Suite 3: calibration (VS typicality vs repeated-sampling frequency) ──────

def run_calibration(args: argparse.Namespace, profile: TripProfile, pool: list[dict]) -> dict:
    repeats: list[dict[str, float]] = []
    vs_errors: list[str] = []
    for i in range(args.vs_repeats):
        _progress(f"calibration score_typicality {i + 1}/{args.vs_repeats}")
        try:
            repeats.append(verbalised_sampling.score_typicality(
                profile, _copy(pool), rng=random.Random(f"{args.seed}:vs:{i}")))
        except Exception as exc:
            vs_errors.append(_err(exc))

    rs_runs = args.rs_runs or repeated_sampling.RUNS
    _progress(f"calibration pick_frequencies ({rs_runs} runs)")
    try:
        freq = repeated_sampling.pick_frequencies(
            profile, _copy(pool), runs=rs_runs, rng=random.Random(f"{args.seed}:rs"))
        rs_error = None
    except Exception as exc:
        freq, rs_error = None, _err(exc)

    ids = [p["id"] for p in pool]
    mean_typ = {}
    for pid in ids:
        vals = [r[pid] for r in repeats if pid in r]
        if vals:
            mean_typ[pid] = statistics.fmean(vals)

    if not mean_typ:
        calib = {"rho": None, "p": None, "n": 0, "note": "no verbalised-sampling scores"}
    elif freq is None:
        calib = {"rho": None, "p": None, "n": 0, "note": "pick_frequencies failed"}
    else:
        common = [pid for pid in ids if pid in mean_typ and pid in freq]
        calib = metrics.spearman([mean_typ[p] for p in common], [freq[p] for p in common])
    calib["positive"] = None if calib["rho"] is None else calib["rho"] > 0

    pairs = []
    for a, b in itertools.combinations(range(len(repeats)), 2):
        common = [pid for pid in ids if pid in repeats[a] and pid in repeats[b]]
        pairs.append({"a": a, "b": b, **metrics.spearman(
            [repeats[a][p] for p in common], [repeats[b][p] for p in common])})
    rhos = [p["rho"] for p in pairs if p["rho"] is not None]

    dist = metrics.score_distribution(v for r in repeats for v in r.values())
    per_repeat = [
        {"n": len(r), "sd": metrics.describe(r.values())["sd"], "distinct": len({round(v, 4) for v in r.values()})}
        for r in repeats
    ]
    mean_sd = statistics.fmean(r["sd"] for r in per_repeat) if per_repeat else None
    mean_distinct_share = statistics.fmean(r["distinct"] / r["n"] for r in per_repeat) if per_repeat else None
    dist.update(
        per_repeat=per_repeat,
        mean_sd_per_repeat=None if mean_sd is None else round(mean_sd, 4),
        mean_distinct_share_per_repeat=None if mean_distinct_share is None else round(mean_distinct_share, 4),
        clustered=(
            None if mean_sd is None
            else mean_sd < CLUSTER_SD or mean_distinct_share < CLUSTER_DISTINCT_SHARE
        ),
        clustered_rule=f"mean per-repeat sd < {CLUSTER_SD} or distinct/n < {CLUSTER_DISTINCT_SHARE}",
    )

    freq_dist = None
    if freq is not None:
        freq_dist = metrics.score_distribution(freq.values())
        freq_dist["never_picked"] = sum(v == 0 for v in freq.values())

    emb_scores: dict[str, float] = {}
    embedding = None
    if args.embedding:
        _progress("calibration embedding distance")
        embedding = {
            "model": "fake-embed" if args.fake else embedding_distance.EMBEDDING_MODEL,
            "reference": embedding_distance.reference_used(profile, args.embedding_reference),
            "error": None,
        }
        try:
            emb_scores = embedding_distance.novelty_scores(
                profile, _copy(pool), embed=fake_embed if args.fake else None,
                reference=args.embedding_reference)
        except Exception as exc:
            embedding["error"] = _err(exc)
        # Both sides as novelty, so a positive rho means the signals agree.
        others = {
            "spearman_vs_vs_novelty": {pid: 1.0 - t for pid, t in mean_typ.items()},
            "spearman_vs_rs_novelty": {pid: 1.0 - f for pid, f in (freq or {}).items()},
        }
        for key, other in others.items():
            common = [pid for pid in ids if pid in emb_scores and pid in other]
            embedding[key] = (
                metrics.spearman([emb_scores[p] for p in common], [other[p] for p in common])
                if len(common) >= 3 else {"rho": None, "p": None, "n": len(common)}
            )
        embedding["distribution"] = metrics.score_distribution(emb_scores.values()) if emb_scores else None

    return {
        "profile": profile.model_dump(),
        "vs_repeats": args.vs_repeats,
        "vs_successful": len(repeats),
        "vs_errors": vs_errors,
        "rs_runs": rs_runs,
        "rs_k": repeated_sampling.effective_k(len(pool)),
        "rs_error": rs_error,
        "spearman_typicality_vs_pick_frequency": calib,
        "vs_test_retest": {
            "pairs": pairs,
            "mean_rho": round(statistics.fmean(rhos), 4) if rhos else None,
            "min_rho": min(rhos) if rhos else None,
        },
        "typicality_distribution": dist,
        "pick_frequency_distribution": freq_dist,
        "embedding": embedding,
        "places": {
            pid: {
                "vs_typicality": [r.get(pid) for r in repeats],
                "vs_mean": None if pid not in mean_typ else round(mean_typ[pid], 4),
                "pick_frequency": None if freq is None else freq.get(pid),
                "embedding_novelty": None if pid not in emb_scores else round(emb_scores[pid], 4),
            }
            for pid in ids
        },
    }


# ── Pass/fail checks ─────────────────────────────────────────────────────────

def collect_checks(results: dict) -> list[dict]:
    checks = []

    def add(suite: str, name: str, value: Any, target: str, ok: bool | None) -> None:
        checks.append({"suite": suite, "check": name, "value": value, "target": target, "pass": ok})

    for suite, res in results["suites"].items():
        if suite == "interpreter" and "b3_field_accuracy" in res:
            add(suite, "B3 field accuracy", res["b3_field_accuracy"], f">= {metrics.B3_TARGET}", res["b3_pass"])
        if suite == "curation":
            for name, s in res.get("strategies", {}).items():
                o = s["overall"]
                add(suite, f"C2 end-to-end curate p95 [{name}]", o["latency_s"]["p95"],
                    f"<= {metrics.C2_TARGET_S} s", o["c2_e2e_pass"])
        if suite == "calibration" and "spearman_typicality_vs_pick_frequency" in res:
            c = res["spearman_typicality_vs_pick_frequency"]
            add(suite, "VS calibration Spearman", c["rho"], "> 0", c["positive"])
        for tag, s in res.get("llm_calls", {}).items():
            add(suite, f"C1 first-try valid [{tag}]", s["c1_first_try_valid_rate"],
                f">= {metrics.C1_TARGET}", s["c1_pass"])
            add(suite, f"C2 per-call p95 [{tag}]", s["latency_s"]["p95"], f"<= {metrics.C2_TARGET_S} s", s["c2_pass"])
    return checks


# ── Summary ──────────────────────────────────────────────────────────────────

def _f(x: Any, nd: int = 2, sign: bool = False) -> str:
    if x is None:
        return "n/a"
    return f"{x:+.{nd}f}" if sign else f"{x:.{nd}f}"


def _pf(ok: bool | None) -> str:
    return "n/a" if ok is None else ("PASS" if ok else "FAIL")


def print_summary(results: dict, path: Path | None) -> None:
    m = results["meta"]
    s = results["suites"]
    print(f"\n== Swipe to Discover eval | {m['timestamp']} | provider {m['provider']} | model {m['model']} | seed {m['seed']}")
    if m.get("pool"):
        pool = m["pool"]
        note = "  (osm fetch fell back to the MOCK pool)" if pool["fell_back_to_mock"] else ""
        print(f"   pool: {pool['source']}, {pool['size']} places, {pool['destination']}{note}")
    if m["fake"]:
        print("   FAKE MODE: exercises the pipeline only; the numbers say nothing about a real model.")
    if m.get("interrupted"):
        print("   INTERRUPTED: results are partial.")

    for suite, res in s.items():
        if res.get("error"):
            print(f"\n[{suite}] SUITE ERROR: {res['error']}")

    r = s.get("interpreter")
    if r and "b3_field_accuracy" in r:
        status = (r["labels_status"] or "unknown").split(":")[0]
        print(f"\n[interpreter] {r['n_cases']} cases, {r['failed_calls']} failed calls  (labels: {status})")
        print(f"  B3 field accuracy  {_f(r['b3_field_accuracy'])} ({r['correct_fields']}/{r['total_fields']})"
              f"  target >= {metrics.B3_TARGET}  {_pf(r['b3_pass'])}"
              f"   successful calls only: {_f(r['b3_field_accuracy_successful_calls'])}")
        fields = ", ".join(f"{k} {_f(v)}" for k, v in r["per_field_accuracy"].items())
        print(textwrap.fill(fields, width=100, initial_indent="  per field: ", subsequent_indent=" " * 13))
        worst = [c for c in sorted(r["cases"], key=lambda c: c["correct_fields"]) if c["wrong_fields"]][:3]

        def wrong(c: dict) -> str:
            if not c["ok"]:
                return "call failed"
            return ", ".join(c["wrong_fields"][:4]) + (", ..." if len(c["wrong_fields"]) > 4 else "")

        if worst:
            print("  weakest cases: " + "; ".join(
                f"{c['id']} {c['correct_fields']}/{len(metrics.FIELDS)} ({wrong(c)})" for c in worst))

    r = s.get("curation")
    if r and "strategies" in r:
        print(f"\n[curation] {r['runs']} runs x {r['count']} places per strategy and level, banding={r['banding']}")
        print(f"  {'strategy':<20} {'level':<7} {'C3':>5} {'unique/picks':>12} {'fill':>5} {'fails':>5} "
              f"{'e2e p50/p95 s':>14}  novelty mean (sd) [min, max]")
        for name, st in r["strategies"].items():
            for level, lv in st["levels"].items():
                ns = lv["novelty_score"]
                lat = lv["latency_s"]
                print(f"  {name:<20} {level:<7} {_f(lv['c3_variety']):>5} "
                      f"{str(lv['unique_places']) + '/' + str(lv['total_picks']):>12} {_f(lv['fill_rate']):>5} "
                      f"{lv['failed_runs']:>5} {_f(lat['p50']) + '/' + _f(lat['p95']):>14}  "
                      f"{_f(ns['mean'])} ({_f(ns['sd'])}) [{_f(ns['min'])}, {_f(ns['max'])}]"
                      f"{'' if st['novelty_score_measured'] else '  nominal'}")
            o = st["overall"]
            inc = st["novelty_mean_increases_with_level"]
            print(f"  {'':<20} all     {_f(o['c3_variety']):>5} "
                  f"{str(o['unique_places']) + '/' + str(o['total_picks']):>12} {_f(o['fill_rate']):>5} "
                  f"{o['failed_runs']:>5} {_f(o['latency_s']['p50']) + '/' + _f(o['latency_s']['p95']):>14}  "
                  f"e2e p95 <= {metrics.C2_TARGET_S:g}s {_pf(o['c2_e2e_pass'])}, "
                  f"novelty rises with level: {'n/a' if inc is None else 'yes' if inc else 'NO'}")

    r = s.get("calibration")
    if r and "spearman_typicality_vs_pick_frequency" in r:
        c = r["spearman_typicality_vs_pick_frequency"]
        tr = r["vs_test_retest"]
        d = r["typicality_distribution"]
        print(f"\n[calibration] score_typicality x{r['vs_repeats']} ({len(r['vs_errors'])} failed), "
              f"pick_frequencies {r['rs_runs']} runs k={r['rs_k']}"
              f"{' FAILED: ' + r['rs_error'] if r['rs_error'] else ''}")
        print(f"  Spearman(mean VS typicality, pick frequency)  rho {_f(c['rho'], sign=True)}  p {'<0.001' if c['p'] is not None and c['p'] < 0.001 else _f(c['p'], 3)}  "
              f"n {c['n']}  positive (calibrated): {_pf(c['positive'])}{'  ' + c['note'] if c.get('note') else ''}")
        print(f"  VS test-retest Spearman  mean {_f(tr['mean_rho'], sign=True)}  min {_f(tr['min_rho'], sign=True)}"
              f"  over {len(tr['pairs'])} pairs")
        if d["n"]:
            print(f"  typicality  sd {_f(d['sd'])} (per repeat {_f(d['mean_sd_per_repeat'])})  "
                  f"distinct/n per repeat {_f(d['mean_distinct_share_per_repeat'])}  "
                  f"max tie share {_f(d['max_tie_share'])}  hist {'|'.join(map(str, d['histogram']))}"
                  f"{'  CLUSTERED' if d['clustered'] else ''}")
        fd = r["pick_frequency_distribution"]
        if fd:
            print(f"  pick frequency  sd {_f(fd['sd'])}  distinct {fd['distinct']}  "
                  f"never picked {fd['never_picked']}/{fd['n']}")

        e = r.get("embedding")
        if e:
            if e["error"]:
                print(f"  embedding distance FAILED: {e['error']}")
            else:
                a, b = e["spearman_vs_vs_novelty"], e["spearman_vs_rs_novelty"]
                print(f"  embedding novelty ({e['model']}, reference: {e['reference']})  "
                      f"vs VS novelty rho {_f(a['rho'], sign=True)} (n {a['n']})  "
                      f"vs RS novelty rho {_f(b['rho'], sign=True)} (n {b['n']})  [informational, no target]")

    rows = [(suite, tag, st) for suite, res in s.items() for tag, st in res.get("llm_calls", {}).items()]
    if rows:
        print(f"\nLLM calls by tag  (C1 first-try valid >= {metrics.C1_TARGET}, C2 per-call p95 <= {metrics.C2_TARGET_S:g} s)")
        print(f"  {'suite':<12} {'tag':<20} {'calls':>5} {'fail':>4} {'api':>4} {'C1':>5} {'success':>7} "
              f"{'attempts':>8} {'p50 s':>6} {'p95 s':>6}  C1    C2")
        for suite, tag, st in rows:
            lat = st["latency_s"]
            print(f"  {suite:<12} {tag:<20} {st['calls']:>5} {st['failed_calls']:>4} {st['api_errors']:>4} "
                  f"{_f(st['c1_first_try_valid_rate']):>5} {_f(st['eventual_success_rate']):>7} "
                  f"{_f(st['mean_attempts']):>8} {_f(lat['p50']):>6} {_f(lat['p95']):>6}  "
                  f"{_pf(st['c1_pass']):<5} {_pf(st['c2_pass'])}")

    checks = results["checks"]
    failed = [c for c in checks if c["pass"] is False]
    print(f"\nchecks: {sum(c['pass'] is True for c in checks)} pass, {len(failed)} fail, "
          f"{sum(c['pass'] is None for c in checks)} n/a")
    for c in failed:
        print(f"  FAIL {c['suite']}: {c['check']} = {c['value']} (target {c['target']})")
    if path:
        print(f"results: {path}")


# ── Main ─────────────────────────────────────────────────────────────────────

def write_results(results: dict, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    meta = results["meta"]
    stamp = datetime.fromisoformat(meta["timestamp"]).strftime("%Y%m%d-%H%M%S")
    base = f"eval_{stamp}_{_slug(meta['provider'])}_{_slug(meta['model'])}"
    path = out_dir / f"{base}.json"
    n = 2
    while path.exists():
        path = out_dir / f"{base}_{n}.json"
        n += 1
    path.write_text(json.dumps(_jsonable(results), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    level = logging.INFO if args.verbose else (logging.ERROR if args.fake else logging.WARNING)
    logging.basicConfig(level=level, format="%(levelname)s %(name)s: %(message)s")

    fake = None
    if args.fake:
        fake = FakeLLM(seed=args.seed, invalid_rate=args.fake_invalid_rate)
        llm_client.set_client(fake)
    else:
        try:
            llm_client.get_client()  # fail fast on a missing key instead of failing every call
        except Exception as exc:
            print(f"error: {exc}\n(use --fake to run offline)", file=sys.stderr)
            return 2
    llm_curator._rng = random.Random(args.seed)  # the baseline's candidate shuffle (module-level by design)

    results: dict[str, Any] = {
        "meta": {
            "timestamp": datetime.now().astimezone().isoformat(timespec="seconds"),
            "provider": "fake" if args.fake else llm_client.LLM_PROVIDER,
            "model": "fake-llm" if args.fake else llm_client.LLM_MODEL,
            "configured_provider": llm_client.LLM_PROVIDER,
            "configured_model": llm_client.LLM_MODEL,
            "base_url": None if args.fake else llm_client.LLM_BASE_URL,
            "llm_extra_kwargs": llm_client.LLM_EXTRA_KWARGS,
            "fake": args.fake,
            "seed": args.seed,
            "suites": list(args.suites),
            "args": {k: v for k, v in vars(args).items() if k not in ("suite", "strategies", "levels")},
            "env": {
                "NOVELTY_BANDING": banding.BANDING_MODE,
                "REPEATED_SAMPLING_RUNS": repeated_sampling.RUNS,
                "REPEATED_SAMPLING_K": repeated_sampling.K,
                "REPEATED_SAMPLING_CONCURRENCY": repeated_sampling.CONCURRENCY,
                "LLM_TIMEOUT": llm_client.LLM_TIMEOUT,
            },
            "targets": {
                "c1_first_try_valid_rate": metrics.C1_TARGET,
                "c2_p95_s": metrics.C2_TARGET_S,
                "b3_field_accuracy": metrics.B3_TARGET,
                "calibration_spearman": "> 0",
            },
            "interrupted": False,
        },
        "suites": {},
    }

    profile = pool = None
    if {"curation", "calibration"} & set(args.suites):
        profile = base_profile(args.destination)
        try:
            pool, results["meta"]["pool"] = load_pool(args, profile)
        except Exception as exc:
            print(f"error: could not load the {args.pool} pool: {_err(exc)}", file=sys.stderr)
            return 2
        if not pool:
            print(f"error: the {args.pool} pool for {args.destination!r} is empty", file=sys.stderr)
            return 2

    runners = {
        "interpreter": lambda: run_interpreter(args),
        "curation": lambda: run_curation(args, profile, pool),
        "calibration": lambda: run_calibration(args, profile, pool),
    }
    try:
        for suite in args.suites:
            llm_client.reset_call_log()
            start = time.perf_counter()
            try:
                res = runners[suite]()
            except KeyboardInterrupt:
                results["meta"]["interrupted"] = True
                res = {"interrupted": True}
            except Exception as exc:  # e.g. a malformed cases file; keep the other suites
                logger.exception("suite %s failed", suite)
                res = {"error": _err(exc)}
            res["duration_s"] = round(time.perf_counter() - start, 2)
            res["llm_calls"] = metrics.call_stats(list(llm_client.CALL_LOG))
            results["suites"][suite] = res
            _progress(None)
            if results["meta"]["interrupted"]:
                break
    finally:
        if fake is not None:
            results["meta"]["fake_llm"] = fake.stats()
            llm_client.set_client(None)

    results["checks"] = collect_checks(results)
    path = write_results(results, args.out)
    print_summary(results, path)
    return 130 if results["meta"]["interrupted"] else 0


if __name__ == "__main__":
    sys.exit(main())
