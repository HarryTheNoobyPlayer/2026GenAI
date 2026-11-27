"""
Smoke test for the eval script (eval/run_eval.py) in --fake mode: offline, no
API key, mock pool. Runs as a subprocess so the CLI and its .env-before-app
import order are exercised exactly as the team will run it.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from eval import metrics

BACKEND = Path(__file__).resolve().parent.parent


def run_eval(out: Path, *args: str) -> dict:
    env = dict(os.environ, REPEATED_SAMPLING_RUNS="3", REPEATED_SAMPLING_CONCURRENCY="2")
    proc = subprocess.run(
        [sys.executable, "-m", "eval.run_eval", "--fake", "--pool", "mock", "--out", str(out), *args],
        cwd=BACKEND, env=env, capture_output=True, text=True, timeout=120,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    files = list(out.glob("eval_*_fake_fake-llm.json"))
    assert len(files) == 1, files
    assert "results:" in proc.stdout
    return json.loads(files[0].read_text())


def test_all_suites_fake(tmp_path):
    data = run_eval(
        tmp_path, "--suite", "all", "--runs", "2", "--vs-repeats", "2", "--rs-runs", "3",
        "--strategies", "llm,verbalised_sampling,repeated_sampling",
    )

    meta = data["meta"]
    assert {"timestamp", "provider", "model", "seed", "pool", "targets", "fake_llm"} <= set(meta)
    assert (meta["provider"], meta["model"], meta["fake"]) == ("fake", "fake-llm", True)
    assert meta["pool"]["size"] == 15 and meta["fake_llm"]["calls"] > 0
    assert set(data["suites"]) == {"interpreter", "curation", "calibration"}

    interp = data["suites"]["interpreter"]
    assert {"b3_field_accuracy", "b3_pass", "per_field_accuracy", "failed_calls", "cases", "llm_calls"} <= set(interp)
    assert set(interp["per_field_accuracy"]) == set(metrics.FIELDS)
    assert interp["n_cases"] == len(interp["cases"]) >= 10
    assert interp["total_fields"] == interp["n_cases"] * len(metrics.FIELDS)
    assert 0.0 <= interp["b3_field_accuracy"] <= 1.0

    cur = data["suites"]["curation"]
    assert set(cur["strategies"]) == {"llm", "verbalised_sampling", "repeated_sampling"}
    for strat in cur["strategies"].values():
        assert set(strat["levels"]) == {"low", "medium", "high"}
        for level in strat["levels"].values():
            assert {"c3_variety", "fill_rate", "unique_places", "total_picks", "failed_runs",
                    "latency_s", "novelty_score"} <= set(level)
            assert {"p50", "p95"} <= set(level["latency_s"])
            assert {"mean", "sd", "min", "max"} <= set(level["novelty_score"])
            assert 0.0 <= level["fill_rate"] <= 1.0
            assert level["runs"] == 2
        assert {"c3_variety", "fill_rate", "latency_s", "c2_e2e_pass"} <= set(strat["overall"])
    assert {"curator", "verbalised_sampling", "repeated_sampling"} <= set(cur["llm_calls"])

    cal = data["suites"]["calibration"]
    assert {"rho", "p", "n", "positive"} <= set(cal["spearman_typicality_vs_pick_frequency"])
    assert {"pairs", "mean_rho"} <= set(cal["vs_test_retest"])
    assert len(cal["vs_test_retest"]["pairs"]) == 1
    assert {"sd", "distinct", "max_tie_share", "clustered"} <= set(cal["typicality_distribution"])
    assert set(cal["llm_calls"]) == {"verbalised_sampling", "repeated_sampling"}

    for suite in data["suites"].values():
        for stats in suite["llm_calls"].values():
            assert {"calls", "c1_first_try_valid_rate", "c1_pass", "eventual_success_rate",
                    "mean_attempts", "latency_s", "c2_pass", "api_errors"} <= set(stats)
            assert {"p50", "p95"} <= set(stats["latency_s"])
    assert data["checks"] and all({"suite", "check", "value", "target", "pass"} <= set(c) for c in data["checks"])


def test_calibration_with_embedding_fake(tmp_path):
    data = run_eval(tmp_path, "--suite", "calibration", "--vs-repeats", "1", "--rs-runs", "3", "--embedding")

    emb = data["suites"]["calibration"]["embedding"]
    assert emb["error"] is None and (emb["model"], emb["reference"]) == ("fake-embed", "centroid")
    for key in ("spearman_vs_vs_novelty", "spearman_vs_rs_novelty"):
        assert emb[key]["n"] == 15 and -1.0 <= emb[key]["rho"] <= 1.0
    places = data["suites"]["calibration"]["places"]
    assert all(0.0 <= row["embedding_novelty"] <= 1.0 for row in places.values())


def test_failed_calls_are_counted_not_fatal(tmp_path):
    data = run_eval(tmp_path, "--suite", "interpreter", "--fake-invalid-rate", "1.0")

    interp = data["suites"]["interpreter"]
    assert interp["failed_calls"] == interp["n_cases"]
    assert interp["b3_field_accuracy"] == 0.0 and interp["b3_pass"] is False
    stats = interp["llm_calls"]["interpreter"]
    assert stats["c1_first_try_valid_rate"] == 0.0 and stats["eventual_success_rate"] == 0.0
    assert stats["mean_attempts"] == 2.0  # first try plus chat_json's one retry


@pytest.mark.parametrize("field, got, expected, ok", [
    ("destination", "Kraków, Poland", "Krakow", True),
    ("destination", "Warsaw", "Kraków", False),
    ("dates", "December, three days", "3 days in December", True),
    ("dates", "December", "3 days in December", False),
    ("dates", "not specified", {"unstated": True}, True),
    ("activity_type", "art museums", "museums", True),
    ("activity_type", "food", "street food", True),
    ("activity_type", "nightlife", "museums", False),
    ("budget_per_day", 84.0, 80, True),
    ("budget_per_day", 450.0, 150, False),
    ("budget_per_day", None, None, True),
    ("budget_per_day", 70.0, {"any_of": [60, 70]}, True),
    ("companion_type", "couple", "couple", True),
    ("companion_type", None, "couple", False),
    ("time_of_day", ["evening", "afternoon"], ["afternoon", "evening"], True),
    ("time_of_day", ["evening"], [], False),
    ("time_of_day", [], {"any_of": [["evening"], []]}, True),
    ("extra_wishes", "", None, True),
])
def test_field_matching(field, got, expected, ok):
    assert metrics.field_match(field, got, expected) is ok


def test_cases_file_labels_every_field():
    cases = json.loads((BACKEND / "eval" / "interpreter_cases.json").read_text())["cases"]
    assert 10 <= len(cases) <= 20
    assert all(set(c["expected"]) == set(metrics.FIELDS) for c in cases)
