"""Numbers required to close the second review round.

Produces:
  breakeven_table  - measured vs analytically predicted break-even, per profile
  lifecycle        - unique jobs, executions, retries, completions, duplicate-claim failures
  wan_table        - per-endpoint cold and warm round trips
  robustness_sizes - train/test sizes for each leave-one-out experiment
"""

from __future__ import annotations

import json
import pathlib
import re
from collections import Counter

import pandas as pd

ROOT = pathlib.Path(__file__).resolve().parents[1]
RES = ROOT / "results"
DATA = ROOT / "data"

TRACES = ROOT / "app" / "storage" / "app" / "bench" / "traces.jsonl"
LOG = ROOT / "app" / "storage" / "logs" / "laravel.log"


def breakeven_table() -> list[dict]:
    be = {b["profile"]: b for b in json.loads((RES / "breakeven.json").read_text(encoding="utf-8"))}
    sweep = pd.read_csv(RES / "scheduling_sweep.csv")
    fifo = sweep[sweep["policy"] == "fifo"].set_index("profile")

    rows = []
    for profile, b in be.items():
        n = 250
        workers = int(fifo.loc[profile, "workers"])
        c_fifo = float(fifo.loc[profile, "p95_completion_ms"])
        gain = b["gain_at_delta0_pct"] / 100.0
        # every job pays delta, so the queue's total work grows by n*delta and a job completed at
        # the p95 position absorbs about 0.95*n*delta/workers of that growth
        predicted = gain * c_fifo * workers / (0.95 * n)
        rows.append({
            "profile": profile,
            "n": n,
            "workers": workers,
            "mean_ms": round(float(b["mean_ms"]), 1),
            "fifo_p95_ms": round(c_fifo, 0),
            "gain_pct": round(gain * 100, 1),
            "predicted_delta_ms": round(predicted, 1),
            "measured_delta_ms": round(float(b["delta_interpolated_ms"]), 1),
            "error_pct": round(100 * (predicted - float(b["delta_interpolated_ms"]))
                               / float(b["delta_interpolated_ms"]), 1),
        })
    return rows


def lifecycle() -> dict:
    starts: Counter = Counter()
    ends: Counter = Counter()
    dispatched: set[str] = set()
    for line in TRACES.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            continue
        jid = r.get("benchId")
        if not jid:
            continue
        if r["event"] == "dispatch":
            dispatched.add(jid)
        elif r["event"] == "start":
            starts[jid] += 1
        elif r["event"] == "end":
            ends[jid] += 1

    log_text = LOG.read_text(encoding="utf-8", errors="replace") if LOG.exists() else ""
    errors = re.findall(r"^\[[^\]]+\] \w+\.ERROR: (.*)$", log_text, flags=re.M)

    return {
        "unique_jobs_dispatched": len(dispatched),
        "executions_started": sum(starts.values()),
        "jobs_executed_more_than_once": sum(1 for v in starts.values() if v > 1),
        "max_executions_per_job": max(starts.values()) if starts else 0,
        "jobs_completed": sum(1 for jid in dispatched if ends.get(jid, 0) >= 1),
        "completion_rate_pct": round(100 * sum(1 for jid in dispatched if ends.get(jid, 0) >= 1)
                                    / max(len(dispatched), 1), 2),
        "deadlock_events": sum(1 for e in errors if "Deadlock found" in e),
        "max_attempts_exceeded": sum(1 for e in errors if "attempted too many times" in e),
        "note": "MaxAttemptsExceeded is raised at claim time, before handle(), so those rows never "
                "produced a second start record",
    }


def wan_table() -> list[dict]:
    net = json.loads((RES / "network_cost.json").read_text(encoding="utf-8"))
    cold = net["wide_area_per_target"]
    warm = net["wide_area_keepalive_per_target"]
    rows = []
    for host, c in cold.items():
        w = warm.get(host, {})
        rows.append({
            "endpoint": host,
            "cold_n": c["n"],
            "cold_median_ms": c["median_ms"],
            "cold_p95_ms": c["p95_ms"],
            "warm_n": w.get("n"),
            "warm_median_ms": w.get("median_ms"),
            "warm_p95_ms": w.get("p95_ms"),
        })
    return rows


def robustness_sizes() -> dict:
    jobs = pd.read_csv(DATA / "jobs.csv")
    per_profile = jobs.groupby("profile").size().to_dict()
    per_family = jobs.groupby("family").size().to_dict()
    total = int(len(jobs))
    rev = json.loads((RES / "revision_analyses.json").read_text(encoding="utf-8"))

    drift = []
    for p, n in per_profile.items():
        drift.append({"held_out": p, "train_n": total - n, "test_n": n})
    unseen = []
    for f, n in per_family.items():
        unseen.append({
            "held_out": f,
            "train_n": total - n,
            "test_n": n,
            "fallback_test_n": rev["unseen_family_fallback"].get(f, {}).get("n"),
        })
    return {"drift": drift, "unseen": unseen, "total": total}


def main() -> None:
    out = {
        "breakeven_table": breakeven_table(),
        "lifecycle": lifecycle(),
        "wan_table": wan_table(),
        "robustness_sizes": robustness_sizes(),
    }
    (RES / "revision2.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
