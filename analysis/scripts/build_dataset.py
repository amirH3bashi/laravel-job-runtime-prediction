"""Turn raw trace events into one row per job.

Input : storage/app/bench/traces.jsonl   (append-only event log)
Output: data/jobs.csv, data/runs.csv

Each job row carries only features that were observable at dispatch time, plus the measured
outcomes. The history feature is computed causally: it uses only jobs that had already finished
before this job was dispatched, never later ones.
"""

from __future__ import annotations

import bisect
import json
import pathlib

import pandas as pd

ROOT = pathlib.Path(__file__).resolve().parents[1]
TRACES = ROOT / "app" / "storage" / "app" / "bench" / "traces.jsonl"
OUT = ROOT / "data"


def load_events() -> pd.DataFrame:
    rows = []
    with TRACES.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    df = pd.DataFrame(rows)
    df = df.dropna(subset=["benchId"])
    return df


def build() -> tuple[pd.DataFrame, pd.DataFrame]:
    ev = load_events()

    disp = ev[ev["event"] == "dispatch"].copy()
    start = ev[ev["event"] == "start"].copy()
    end = ev[ev["event"] == "end"].copy()

    # keep the first attempt of each job
    start = start.sort_values("ts").drop_duplicates("benchId", keep="first")
    end = end.sort_values("ts").drop_duplicates("benchId", keep="first")

    jobs = disp.merge(
        start[["benchId", "ts"]].rename(columns={"ts": "start_ts"}), on="benchId", how="inner"
    ).merge(end[["benchId", "ts"]].rename(columns={"ts": "end_ts"}), on="benchId", how="inner")

    jobs["wait_ms"] = (jobs["start_ts"] - jobs["ts"]) * 1000
    jobs["runtime_ms"] = (jobs["end_ts"] - jobs["start_ts"]) * 1000
    jobs["lead_ms"] = (jobs["end_ts"] - jobs["ts"]) * 1000
    jobs["knob_log"] = jobs["knob"].astype(float).map(lambda v: __import__("math").log1p(v))

    # causal history: average runtime of the same family over jobs completed before this dispatch
    jobs = jobs.sort_values("ts").reset_index(drop=True)
    completed = sorted(zip(jobs["end_ts"].tolist(), jobs["family"].tolist(), jobs["runtime_ms"].tolist()))
    end_keys = [c[0] for c in completed]

    hist_mean, hist_count = [], []
    for family, ts in zip(jobs["family"], jobs["ts"]):
        cutoff = bisect.bisect_left(end_keys, ts)
        seen = [r for (_, fam, r) in completed[:cutoff] if fam == family]
        hist_count.append(len(seen))
        hist_mean.append(sum(seen) / len(seen) if seen else float("nan"))

    jobs["hist_mean_ms"] = hist_mean
    jobs["hist_count"] = hist_count
    # Cold-start jobs keep NaN here; the fallback is filled from training statistics only, never
    # from the evaluation data, so no future information reaches the features.

    # A lost reservation is re-released after retry_after (30 s), so the job shows a queue wait of
    # about 30 s. Ordinary waiting in a 250-job burst stays under ~10 s even with one worker, so a
    # 15 s threshold separates the two without discarding normal queueing time.
    jobs["stalled"] = (jobs["wait_ms"] > 15000).astype(int)

    clean = jobs[jobs["stalled"] == 0]
    runs = (
        clean.groupby("run")
        .agg(
            workers=("workers", "first"),
            profile=("profile", "first"),
            n=("benchId", "count"),
            mean_ms=("runtime_ms", "mean"),
            sd_ms=("runtime_ms", "std"),
            p95_ms=("runtime_ms", lambda s: s.quantile(0.95)),
            wait_p95=("wait_ms", lambda s: s.quantile(0.95)),
            stalled=("stalled", "count"),
        )
        .reset_index()
    )
    runs["cv"] = runs["sd_ms"] / runs["mean_ms"]

    OUT.mkdir(parents=True, exist_ok=True)
    jobs.to_csv(OUT / "jobs.csv", index=False)
    runs.to_csv(OUT / "runs.csv", index=False)
    return jobs, runs


if __name__ == "__main__":
    jobs, runs = build()
    print(f"jobs={len(jobs)} runs={len(runs)}")
    print(runs[["run", "workers", "profile", "n", "mean_ms", "cv"]].to_string(index=False))
    print("\nby family:")
    print(jobs.groupby("family")["runtime_ms"].describe()[["count", "mean", "50%", "max"]].round(2))
