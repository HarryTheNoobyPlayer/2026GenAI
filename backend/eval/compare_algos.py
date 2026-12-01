"""
Algorithm comparison: run all 4 novelty strategies on the same request and pool,
then print a side-by-side table of the places each one picks and their novelty scores.

    cd backend
    .venv/bin/python -m eval.compare_algos
    .venv/bin/python -m eval.compare_algos --destination "Paris" --days "2 days" --activity "food"
    .venv/bin/python -m eval.compare_algos --level high
    .venv/bin/python -m eval.compare_algos --pool osm        # live Overpass fetch (network)
    .venv/bin/python -m eval.compare_algos --no-embedding    # skip embedding_distance
"""
from pathlib import Path
from dotenv import load_dotenv
load_dotenv(Path(__file__).resolve().parent.parent.parent / ".env")

import argparse
import sys
import time

from app.models.schemas import TripProfile
from app.services.data import mock_pool as _mock
from app.services.novelty import (
    llm_curator,
    verbalised_sampling,
    repeated_sampling,
    embedding_distance,
    banding,
)

ALGORITHMS = {
    "llm":                  llm_curator,
    "verbalised_sampling":  verbalised_sampling,
    "repeated_sampling":    repeated_sampling,
    "embedding_distance":   embedding_distance,
}

COL_W = 32   # place name column width
SCORE_W = 7  # novelty score column width


def _hr(char="─", width=120):
    print(char * width)


def _fetch_pool(args) -> list[dict]:
    if args.pool == "mock":
        return [dict(p) for p in _mock.MOCK_POOL]
    from app.services.data import overpass_pool
    profile = TripProfile(destination=args.destination, dates=args.days)
    return overpass_pool.fetch(profile)


def _run_algo(name: str, module, profile: TripProfile, pool: list[dict], level: str, count: int):
    t0 = time.perf_counter()
    try:
        places = module.curate(profile, pool, level, count)
        elapsed = time.perf_counter() - t0
        return places, elapsed, None
    except Exception as exc:
        elapsed = time.perf_counter() - t0
        return [], elapsed, str(exc)


def _bar(score: float | None, width: int = 10) -> str:
    if score is None:
        return " " * width
    filled = round((score or 0.0) * width)
    return "█" * filled + "░" * (width - filled)


def _print_results(results: dict, level: str, pool_size: int):
    algo_names = list(results.keys())
    n_algos = len(algo_names)

    _hr("═")
    print(f"  NOVELTY ALGORITHM COMPARISON  |  level: {level}  |  pool: {pool_size} places")
    _hr("═")

    # Header row
    header = f"{'#':<3} {'Place':<{COL_W}}"
    for name in algo_names:
        label = name.replace("_", " ")[:COL_W]
        header += f"  {label:<{COL_W}}"
    print(header)
    _hr()

    # Collect all unique place names across algos and assign a rank
    all_places: dict[str, dict] = {}  # id → place
    for name, (places, _, _) in results.items():
        for i, p in enumerate(places):
            if p.id not in all_places:
                all_places[p.id] = {"name": p.name, "category": p.category}

    # Per-algo: map place id → (rank, score)
    algo_maps = {}
    for name, (places, _, _) in results.items():
        algo_maps[name] = {p.id: (i + 1, p.novelty_score) for i, p in enumerate(places)}

    # Print one row per unique place (union of all picks)
    for row_i, (pid, info) in enumerate(all_places.items(), 1):
        name_str = info["name"][:COL_W]
        line = f"{row_i:<3} {name_str:<{COL_W}}"
        for algo in algo_names:
            if pid in algo_maps[algo]:
                rank, score = algo_maps[algo][pid]
                score_str = f"{score:.3f}" if score is not None else "  — "
                bar = _bar(score)
                cell = f"#{rank} {score_str} {bar}"
                line += f"  {cell:<{COL_W}}"
            else:
                line += f"  {'·':<{COL_W}}"
        print(line)

    _hr()

    # Summary row: timing + errors
    timing_row = f"{'':3} {'Time / status':<{COL_W}}"
    for name in algo_names:
        _, elapsed, err = results[name]
        if err:
            cell = f"ERROR: {err}"[:COL_W]
        else:
            cell = f"{elapsed:.1f}s  ({len(results[name][0])} places)"
        timing_row += f"  {cell:<{COL_W}}"
    print(timing_row)

    # Score summary row
    score_row = f"{'':3} {'Mean novelty score':<{COL_W}}"
    for name in algo_names:
        places, _, err = results[name]
        if err or not places:
            cell = "–"
        else:
            scores = [p.novelty_score for p in places if p.novelty_score is not None]
            cell = f"{sum(scores)/len(scores):.3f}" if scores else "–"
        score_row += f"  {cell:<{COL_W}}"
    print(score_row)

    _hr("═")


def main(argv=None):
    p = argparse.ArgumentParser(
        prog="python -m eval.compare_algos",
        description="Compare all 4 novelty algorithms on the same request.",
    )
    p.add_argument("--destination", default="Amsterdam")
    p.add_argument("--days", default="3 days")
    p.add_argument("--activity", default=None)
    p.add_argument("--style", default=None)
    p.add_argument("--level", default="mixed", choices=[*banding.LEVELS, "mixed"])
    p.add_argument("--count", type=int, default=5, help="places to request per algorithm (default: 5)")
    p.add_argument("--pool", default="mock", choices=["mock", "osm"], help="candidate pool source")
    p.add_argument("--no-embedding", action="store_true", help="skip embedding_distance (no model needed)")
    args = p.parse_args(argv)

    profile = TripProfile(
        destination=args.destination,
        dates=args.days,
        activity_type=args.activity,
        travel_style=args.style,
    )

    print(f"\nRequest: {args.days} in {args.destination}"
          + (f", {args.activity}" if args.activity else "")
          + (f", {args.style}" if args.style else ""))
    print(f"Level: {args.level}  |  Count: {args.count}  |  Pool: {args.pool}\n")

    print("Fetching pool...", end=" ", flush=True)
    pool = _fetch_pool(args)
    print(f"{len(pool)} places")

    algos = dict(ALGORITHMS)
    if args.no_embedding:
        del algos["embedding_distance"]

    levels = banding.LEVELS if args.level == "mixed" else [args.level]

    for level in levels:
        print(f"\nRunning algorithms for level={level}...")
        results = {}
        for name, module in algos.items():
            print(f"  {name}...", end=" ", flush=True)
            places, elapsed, err = _run_algo(name, module, profile, pool, level, args.count)
            results[name] = (places, elapsed, err)
            if err:
                print(f"ERROR: {err}")
            else:
                print(f"{elapsed:.1f}s")

        _print_results(results, level, len(pool))


if __name__ == "__main__":
    main()
