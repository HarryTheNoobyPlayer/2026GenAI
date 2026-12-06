"""
Phase 1 of the simulation: real data and real model calls.

    cd backend
    .venv/Scripts/python -m simulation.collect --pools-only        # Overpass only, no keys needed
    .venv/Scripts/python -m simulation.collect                     # all four strategies
    .venv/Scripts/python -m simulation.collect --strategies verbalised_sampling --rs-runs 10

For every profile of the constraint ladder (config.py) it
  1. builds the candidate pool with the app's own Overpass pipeline and records
     every funnel step (city -> hard filters -> distance -> type cap -> trim to 40);
  2. runs each novelty strategy through app.services.novelty, exactly as the live app:
     score-based strategies score the whole pool (score_pool), the llm control deals
     one mixed deck (curate_mixed, three LLM calls).

Nothing is written to the app's SQLite database. Results go to simulation/results/raw/
and the run is resumable: finished (profile, strategy, repeat) entries are skipped.
"""
import argparse
import json
import logging
import os
import random
import sys
import time
from pathlib import Path

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[2]
RAW_DIR = Path(__file__).resolve().parent / "results" / "raw"


def _args() -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pools-only", action="store_true", help="fetch and trace the pools, run no strategy")
    ap.add_argument("--strategies", default="embedding_distance,llm,verbalised_sampling,repeated_sampling")
    ap.add_argument("--repeats", type=int, default=1, help="independent runs per profile and strategy")
    ap.add_argument("--rs-runs", type=int, default=None, help="REPEATED_SAMPLING_RUNS for this run")
    ap.add_argument("--limit", type=int, default=None, help="only the first N profiles (smoke test)")
    ap.add_argument("--pause", type=float, default=0.0, help="seconds to wait between strategy calls")
    ap.add_argument("--max-tries", type=int, default=4, help="attempts per call on API / output errors")
    ap.add_argument("--wait-on-quota", action="store_true",
                    help="on a daily quota, wait for the rolling window to free tokens instead of skipping")
    ap.add_argument("--level-order", default="2,3,5,4,6",
                    help="ladder levels in the order to run them (most informative first when quota is short)")
    ap.add_argument("--out", default=None, help="raw output directory (default simulation/results/raw)")
    return ap.parse_args()


def main() -> None:
    args = _args()
    global RAW_DIR
    if args.out:
        RAW_DIR = Path(args.out)
    load_dotenv(REPO_ROOT / ".env")
    if args.rs_runs:
        os.environ["REPEATED_SAMPLING_RUNS"] = str(args.rs_runs)
    os.environ.setdefault("NOVELTY_BANDING", "rank")
    # One call at a time: parallel runs only collide on the provider's tokens-per-minute limit.
    os.environ.setdefault("REPEATED_SAMPLING_CONCURRENCY", "1")
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")

    # Imported after the env is set: these modules read it at import time.
    from simulation import config
    from app.services import llm_client, novelty
    from app.services.data import osm_pool, overpass_pool
    from app.services.interpreter import count_constraints

    RAW_DIR.mkdir(parents=True, exist_ok=True)
    order = [int(x) for x in args.level_order.split(",")]
    profiles = sorted(config.all_profiles(), key=lambda p: (order.index(p[3]) if p[3] in order else 99))
    profiles = [p for p in profiles if p[3] in order][: args.limit]

    # ── 1. Pools ───────────────────────────────────────────────────────────
    pools_path = RAW_DIR / "pools.json"
    pools = json.loads(pools_path.read_text(encoding="utf-8")) if pools_path.exists() else {"cities": {}, "profiles": {}}

    for city in sorted({c for _, c, _, _ in profiles}):
        if city in pools["cities"]:
            continue
        data = None
        for attempt in range(6):  # public Overpass servers time out under load
            data = overpass_pool._fetch(city)
            if data is not None:
                break
            print(f"[pool] {city}: Overpass failed, retry in {60 * (attempt + 1)}s", flush=True)
            time.sleep(60 * (attempt + 1))
        if data is None:
            sys.exit(f"No Overpass data for {city}: check the network and retry.")
        if len(data["places"]) < 500:
            sys.exit(f"{city}: only {len(data['places'])} places at {data.get('centre')}; probably the wrong "
                     "place was geocoded. Make the name unambiguous (e.g. 'Lisbon, Portugal') and delete its cache.")
        fames = sorted(p.get("fame", 0) for p in data["places"])
        pools["cities"][city] = {
            "n_places": len(fames),
            "fame_source": data.get("fame_source"),
            "fame_p99": fames[int(0.99 * (len(fames) - 1))],
            "share_fame_zero": round(sum(f == 0 for f in fames) / len(fames), 4),
        }
        print(f"[pool] {city}: {len(fames)} places, fame p99 = {pools['cities'][city]['fame_p99']}", flush=True)

    for pid, city, theme, level in profiles:
        if pid in pools["profiles"]:
            continue
        profile = config.profile_for(city, theme, level)
        truth = config.true_profile(city, theme)
        data = overpass_pool._fetch(city)
        p99 = pools["cities"][city]["fame_p99"]

        # Trace the same steps as overpass_pool.get_candidate_pool.
        funnel = {"city": len(data["places"])}
        places = osm_pool._apply_filters(data["places"], profile)
        funnel["hard_filters"] = len(places)
        if profile.distance_km:
            places = [p for p in places if p.get("distance_km", 0.0) <= profile.distance_km]
        funnel["distance"] = len(places)
        readable = [p for p in places if p.get("latin_name", True)]
        if len(readable) >= overpass_pool.MIN_READABLE:
            places = readable
        funnel["readable"] = len(places)
        places = overpass_pool._cap_per_type(places, overpass_pool.PER_TYPE_CAP,
                                             random.Random(profile.destination.lower().strip()))
        funnel["type_cap"] = len(places)
        pool = osm_pool._trim_pool(places, profile, osm_pool.POOL_CAP)
        funnel["pool"] = len(pool)

        live = overpass_pool.get_candidate_pool(profile)
        if [p["id"] for p in live] != [p["id"] for p in pool]:
            sys.exit(f"Traced pool differs from the app's pool for {pid}; the pipeline changed.")

        pools["profiles"][pid] = {
            "city": city, "theme": theme, "level": level,
            "constraint_count": count_constraints(profile),
            "profile": profile.model_dump(),
            "funnel": funnel,
            "pool": [{
                "id": p["id"], "name": p["name"], "category": p["category"],
                "osm_type": p.get("osm_type"), "tags": p.get("tags", []),
                "description": p.get("description", ""),
                "fame": p.get("fame", 0), "notable": bool(p.get("notable")),
                "distance_km": p.get("distance_km"),
                "o": config.objective_novelty(p.get("fame", 0), bool(p.get("notable")), p99),
                "rel_stated": osm_pool._relevance_score(p, profile),
                "rel_true": osm_pool._relevance_score(p, truth),
            } for p in pool],
        }
        print(f"[pool] {pid}: {funnel}", flush=True)
        pools_path.write_text(json.dumps(pools, indent=1, ensure_ascii=False), encoding="utf-8")

    pools_path.write_text(json.dumps(pools, indent=1, ensure_ascii=False), encoding="utf-8")
    if args.pools_only:
        return

    # ── 2. Strategies ──────────────────────────────────────────────────────
    from simulation import throttle
    patient = throttle.install()
    from simulation import embed_cache
    embed_stats = embed_cache.install(RAW_DIR / "embedding_cache.json")
    print(f"LLM: {llm_client.LLM_PROVIDER} / {llm_client.LLM_MODEL}; "
          f"repeated_sampling runs = {os.environ.get('REPEATED_SAMPLING_RUNS', '20 (default)')}", flush=True)
    for strategy in [s.strip() for s in args.strategies.split(",") if s.strip()]:
        out = RAW_DIR / f"strategy_{strategy}.jsonl"
        done = set()
        if out.exists():
            for line in out.read_text(encoding="utf-8").splitlines():
                rec = json.loads(line)
                if rec["ok"]:
                    done.add((rec["profile_id"], rec["repeat"]))

        for pid, city, theme, level in profiles:
            profile = config.profile_for(city, theme, level)
            live_pool = overpass_pool.get_candidate_pool(profile)
            for repeat in range(args.repeats):
                if (pid, repeat) in done:
                    continue
                rec = {"profile_id": pid, "strategy": strategy, "repeat": repeat,
                       "provider": llm_client.LLM_PROVIDER, "model": llm_client.LLM_MODEL}
                attempt = 0
                while attempt < args.max_tries:
                    attempt += 1
                    calls_before = len(llm_client.CALL_LOG)
                    start = time.perf_counter()
                    try:
                        if strategy in config.SCORE_BASED:
                            scores = novelty.score_pool(profile, live_pool, strategy=strategy)
                            rec.update(ok=True, scores={k: round(v, 4) for k, v in scores.items()}, deck=None)
                            if strategy == "embedding_distance":
                                from app.services.novelty.embedding_distance import reference_used
                                rec["reference"] = reference_used(profile)
                        else:
                            deck = novelty.curate_mixed(profile, live_pool, config.DECK_SIZE,
                                                        rng=random.Random(f"{pid}|{repeat}"), strategy=strategy)
                            rec.update(ok=True, scores=None, deck=[
                                {"id": c.id, "level": c.novelty_level, "score": c.novelty_score} for c in deck])
                        rec["error"] = None
                    except throttle.DailyLimitReached as exc:
                        if args.wait_on_quota:
                            wait = throttle._wait_seconds(exc, 0) + 30
                            print(f"  [quota] {strategy} {pid}: daily quota, waiting {wait:.0f}s", flush=True)
                            time.sleep(wait)
                            attempt -= 1  # waiting for quota is not a failed attempt
                            continue
                        rec["ok"] = None  # not recorded: the quota, not the strategy, failed
                        print(f"Daily quota reached for {strategy}; skipping it until a later run. ({exc})", flush=True)
                        break
                    except Exception as exc:  # noqa: BLE001  (logged, retried, then recorded)
                        rec.update(ok=False, error=f"{type(exc).__name__}: {str(exc)[:300]}")
                    rec["seconds"] = round(time.perf_counter() - start, 2)
                    rec["llm_calls"] = len(llm_client.CALL_LOG) - calls_before
                    rec["attempts"] = attempt
                    rec["rate_limit_wait_s"] = round(patient.waited_s, 1)
                    if rec["ok"]:
                        break
                    wait = 20 * attempt
                    print(f"  ! {strategy} {pid}: {rec['error']} (retry in {wait}s)", flush=True)
                    time.sleep(wait)
                if rec["ok"] is None:
                    break
                with out.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
                status = "ok" if rec["ok"] else "FAILED"
                print(f"[{strategy}] {pid} r{repeat}: {status} {rec['seconds']}s, {rec['llm_calls']} calls", flush=True)
                if args.pause:
                    time.sleep(args.pause)
            else:
                continue
            break  # daily quota: go on with the next strategy
    print(f"Embedding cache: {embed_stats}", flush=True)


if __name__ == "__main__":
    main()
