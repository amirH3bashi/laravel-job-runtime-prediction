"""Replay measured job runtimes through scheduling policies.

Why simulation: ordering and worker occupancy can be replayed exactly from measured durations and
arrival timestamps. Running every (overhead, error) combination on the live pool would need weeks;
replay is the standard way to cover the parameter space and is labelled as such in the paper.

Prediction error is anchored to the *measured* model error rather than to zero. With error
multiplier 0 the predictor is an oracle (an upper bound, not achievable); multiplier 1 injects the
relative error actually measured on held-out batches; multiplier 2 is a pessimistic doubling.

Overhead is modelled as worker time consumed per job (the prediction is obtained on the dequeue
path), so it is paid on every job and scales with throughput, which is how a synchronous call to an
external service actually behaves.
"""

from __future__ import annotations

import heapq
import json
import pathlib

import numpy as np
import pandas as pd

from paths import ROOT
from paths import DATA
from paths import RESULTS as RES
from paths import RESULTS as OUT
OUT.mkdir(parents=True, exist_ok=True)


def simulate(arrivals, runtimes, preds, workers, policy):
    n = len(arrivals)
    order = np.argsort(arrivals)
    arrivals = np.asarray(arrivals, float)[order]
    runtimes = np.asarray(runtimes, float)[order]
    preds = np.asarray(preds, float)[order]

    waiting: list[tuple] = []
    completions: list[tuple] = []
    free = workers
    idx = 0
    t = 0.0
    waits = np.empty(n)
    completion = np.empty(n)

    while idx < n or waiting or completions:
        if free == 0:
            t = heapq.heappop(completions)[0]
            free += 1
            continue

        if idx < n and arrivals[idx] <= t:
            while idx < n and arrivals[idx] <= t:
                key = arrivals[idx] if policy == "fifo" else preds[idx]
                heapq.heappush(waiting, (key, arrivals[idx], idx))
                idx += 1
            continue

        if waiting:
            _, arrival, j = heapq.heappop(waiting)
            waits[j] = t - arrival
            completion[j] = t + runtimes[j]
            heapq.heappush(completions, (completion[j], j))
            free -= 1
            continue

        if idx < n:
            t = max(t, arrivals[idx])
            continue

        if completions:
            t = heapq.heappop(completions)[0]
            free += 1
            continue

        break

    return waits, completion


def summarise(waits, completion):
    return {
        "mean_wait_ms": float(np.mean(waits)),
        "p95_wait_ms": float(np.quantile(waits, 0.95)),
        "p95_completion_ms": float(np.quantile(completion, 0.95)),
        "makespan_ms": float(np.max(completion)),
        "throughput_jobs_s": float(len(completion) / (np.max(completion) / 1000)),
    }


def main() -> None:
    jobs = pd.read_csv(DATA / "jobs.csv")
    pred = json.loads((RES / "predictors.json").read_text(encoding="utf-8"))
    rel_error = pred["arms"]["local_gbm"]["mae_ms"] / jobs["runtime_ms"].mean()

    rows = []
    for profile in ["uniform", "mixed", "skewed"]:
        sub = jobs[jobs["profile"] == profile]
        if sub.empty:
            continue
        cv = float(sub["runtime_ms"].std() / sub["runtime_ms"].mean())
        mean_ms = float(sub["runtime_ms"].mean())

        run = (
            sub.groupby("run").agg(n=("benchId", "count"), w=("workers", "first"))
            .sort_values(["w", "n"], ascending=False).index[0]
        )
        batch = sub[sub["run"] == run].sort_values("ts")
        arrivals = (batch["ts"] - batch["ts"].min()).to_numpy() * 1000
        runtimes = batch["runtime_ms"].to_numpy()
        workers = int(batch["workers"].iloc[0])

        base = {"profile": profile, "cv": cv, "mean_ms": mean_ms, "workers": workers}

        w, c = simulate(arrivals, runtimes, runtimes, workers, "fifo")
        rows.append({**base, "policy": "fifo", "delta_ms": 0, "error_mode": "none", **summarise(w, c)})

        w, c = simulate(arrivals, runtimes, runtimes, workers, "sjf")
        rows.append({**base, "policy": "sjf_oracle", "delta_ms": 0, "error_mode": "oracle",
                     **summarise(w, c)})

        for mode, mult in (("measured", 1.0), ("double", 2.0), ("perfect", 0.0)):
            for delta in [0, 5, 10, 25, 50, 100, 200, 300, 500]:
                p95s, waits, makes = [], [], []
                for seed in range(5):
                    rng = np.random.default_rng(42 + seed)
                    z = rng.normal(0, 1, len(runtimes))
                    preds = np.maximum(1.0, runtimes * (1 + rel_error * mult * z))
                    w, c = simulate(arrivals, runtimes + delta, preds, workers, "sjf")
                    s = summarise(w, c)
                    p95s.append(s["p95_completion_ms"])
                    waits.append(s["p95_wait_ms"])
                    makes.append(s["makespan_ms"])
                rows.append({**base, "policy": "sjf_pred", "delta_ms": delta, "error_mode": mode,
                             "p95_completion_ms": float(np.mean(p95s)),
                             "p95_wait_ms": float(np.mean(waits)),
                             "makespan_ms": float(np.mean(makes)),
                             "throughput_jobs_s": float(len(runtimes) / (np.mean(makes) / 1000)),
                             "mean_wait_ms": float("nan")})

    df = pd.DataFrame(rows)
    base_by_profile = df[df["policy"] == "fifo"].set_index("profile")["p95_completion_ms"]
    df["improvement_pct"] = df.apply(
        lambda r: 0.0 if r["policy"] == "fifo"
        else 100 * (base_by_profile[r["profile"]] - r["p95_completion_ms"]) / base_by_profile[r["profile"]],
        axis=1,
    )
    df.to_csv(OUT / "scheduling_sweep.csv", index=False)

    breakeven = []
    for profile in df["profile"].unique():
        g = df[(df["profile"] == profile) & (df["error_mode"] == "measured")].sort_values("delta_ms")
        pts = list(zip(g["delta_ms"], g["improvement_pct"]))
        # linear interpolation between the last improving point and the first non-improving one
        interp = None
        for (d0, g0), (d1, g1) in zip(pts, pts[1:]):
            if g0 > 0 >= g1:
                interp = d0 + (d1 - d0) * (g0 / (g0 - g1))
                break
        helpful = g[g["improvement_pct"] > 1.0]
        breakeven.append({
            "profile": profile,
            "cv": float(g["cv"].iloc[0]),
            "mean_ms": float(g["mean_ms"].iloc[0]),
            "delta_at_zero_gain_ms": float(helpful["delta_ms"].max()) if len(helpful) else 0.0,
            "delta_interpolated_ms": round(float(interp), 2) if interp is not None else None,
            "gain_at_delta0_pct": float(g[g["delta_ms"] == 0]["improvement_pct"].iloc[0]),
        })

    (OUT / "breakeven.json").write_text(json.dumps(breakeven, indent=2), encoding="utf-8")

    view = df[df["policy"].isin(["fifo", "sjf_oracle"]) | (df["error_mode"] == "measured")]
    print(f"relative model error used for injection: {rel_error:.2f}")
    print(view[["profile", "cv", "policy", "error_mode", "delta_ms", "p95_completion_ms", "improvement_pct"]]
          .head(30).round(2).to_string(index=False))
    print("\nbreak-even (measured error):")
    print(pd.DataFrame(breakeven).round(2).to_string(index=False))


if __name__ == "__main__":
    main()
