"""Train the job-runtime predictor and save it with its metadata.

Protocol matches the paper: split by batch (70/30, seed 7), fill cold-start history from training
statistics only, and report metrics on held-out batches.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import pickle

import numpy as np
import pandas as pd
from sklearn.ensemble import GradientBoostingRegressor
from sklearn.metrics import mean_absolute_error, mean_squared_error

FEATURES = ["knob_log", "blob", "payload", "depth", "workers", "hist_mean_ms", "hist_count"]
FAMILIES = ["cpu", "db", "io", "api"]


def design(df: pd.DataFrame) -> pd.DataFrame:
    X = df[FEATURES].copy()
    for fam in FAMILIES:
        X[f"fam_{fam}"] = (df["family"] == fam).astype(int)
    return X


def fill_history(df: pd.DataFrame, reference: pd.DataFrame) -> pd.DataFrame:
    med = reference.groupby("family")["runtime_ms"].median()
    global_med = float(reference["runtime_ms"].median())
    out = df.copy()
    out["hist_mean_ms"] = pd.to_numeric(out["hist_mean_ms"], errors="coerce").astype(float)
    fallback = out["family"].map(med).fillna(global_med).astype(float)
    out["hist_mean_ms"] = out["hist_mean_ms"].fillna(fallback)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="../data/jobs.csv")
    ap.add_argument("--out", default="model.pkl")
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args()

    df = pd.read_csv(args.data)
    if "knob_log" not in df.columns:
        df["knob_log"] = np.log1p(df["knob"].astype(float))

    runs = sorted(df["run"].unique())
    rng = np.random.default_rng(args.seed)
    rng.shuffle(runs)
    cut = max(1, int(len(runs) * 0.7))
    train_runs, test_runs = set(runs[:cut]), set(runs[cut:])

    tr = fill_history(df[df["run"].isin(train_runs)].copy(), df[df["run"].isin(train_runs)])
    te = fill_history(df[df["run"].isin(test_runs)].copy(), df[df["run"].isin(train_runs)])

    model = GradientBoostingRegressor(
        n_estimators=350, max_depth=3, learning_rate=0.06, subsample=0.9, random_state=args.seed
    )
    model.fit(design(tr), tr["runtime_ms"])

    pred = model.predict(design(te))
    y = te["runtime_ms"].to_numpy()
    metrics = {
        "train_rows": int(len(tr)),
        "test_rows": int(len(te)),
        "train_runs": len(train_runs),
        "test_runs": len(test_runs),
        "mae_ms": float(mean_absolute_error(y, pred)),
        "rmse_ms": float(np.sqrt(mean_squared_error(y, pred))),
        "mape_pct": float(np.mean(np.abs((y - pred) / np.maximum(y, 1e-9))) * 100),
        "feature_importance": dict(zip(design(tr).columns, model.feature_importances_.round(4))),
        "family_medians": {k: float(v) for k, v in tr.groupby("family")["runtime_ms"].median().items()},
        "global_median": float(tr["runtime_ms"].median()),
    }

    with open(args.out, "wb") as fh:
        pickle.dump({"model": model, "features": FEATURES, "families": FAMILIES, "meta": metrics}, fh)

    out_metrics = pathlib.Path(args.out).with_suffix(".metrics.json")
    out_metrics.write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    print(f"saved {args.out} and {out_metrics}")
    print(json.dumps({k: metrics[k] for k in ("mae_ms", "rmse_ms", "mape_pct")}, indent=2))


if __name__ == "__main__":
    main()
