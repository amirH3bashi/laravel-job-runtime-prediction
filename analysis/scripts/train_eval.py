"""Train and evaluate runtime predictors on the measured traces.

Arms:
  P1 "external": same model, but its predictions are obtained through an HTTP call, so accuracy is
     identical and the only difference is the measured round-trip overhead. This is stated
     explicitly in the paper; the point is that serving mode changes cost, not accuracy.
  P2 "local":   gradient-boosted regressor, in-process.
  P3 "heur":    per-family median and global median.

Evaluation is grouped by run (unseen batches), never a random row split, because a random split
would let the model memorise a batch and overstate accuracy.
"""

from __future__ import annotations

import json
import math
import pathlib

import numpy as np
import pandas as pd
from sklearn.ensemble import GradientBoostingRegressor
from sklearn.metrics import mean_absolute_error, mean_squared_error

ROOT = pathlib.Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
OUT = ROOT / "results"
OUT.mkdir(exist_ok=True)

FEATURES = ["knob_log", "blob", "payload", "depth", "workers", "hist_mean_ms", "hist_count"]
FAMILIES = ["cpu", "db", "io", "api"]


def design(df: pd.DataFrame) -> pd.DataFrame:
    X = df[FEATURES].copy()
    for fam in FAMILIES:
        X[f"fam_{fam}"] = (df["family"] == fam).astype(int)
    return X


def fill_history(df: pd.DataFrame, reference: pd.DataFrame) -> pd.DataFrame:
    """Fill cold-start history with the reference (training) family median.

    Jobs dispatched before any job of their family had finished have no history. Filling from the
    reference set keeps the feature causal: no statistic of the evaluation data reaches the model.
    """
    med = reference.groupby("family")["runtime_ms"].median()
    global_med = float(reference["runtime_ms"].median())
    out = df.copy()
    out["hist_mean_ms"] = pd.to_numeric(out["hist_mean_ms"], errors="coerce").astype(float)
    fallback = out["family"].map(med).fillna(global_med).astype(float)
    out["hist_mean_ms"] = out["hist_mean_ms"].fillna(fallback)
    return out


def metrics(y, p) -> dict:
    y = np.asarray(y, dtype=float)
    p = np.asarray(p, dtype=float)
    mape = float(np.mean(np.abs((y - p) / np.maximum(y, 1e-9))) * 100)
    return {
        "mae_ms": float(mean_absolute_error(y, p)),
        "rmse_ms": float(math.sqrt(mean_squared_error(y, p))),
        "mape_pct": mape,
    }


def main() -> None:
    df = pd.read_csv(DATA / "jobs.csv")
    runs = sorted(df["run"].unique())
    rng = np.random.default_rng(7)
    rng.shuffle(runs)
    cut = max(1, int(len(runs) * 0.7))
    train_runs, test_runs = set(runs[:cut]), set(runs[cut:])

    tr = df[df["run"].isin(train_runs)].copy()
    te = df[df["run"].isin(test_runs)].copy()
    tr = fill_history(tr, tr)
    te = fill_history(te, tr)

    Xtr, Xte = design(tr), design(te)
    ytr, yte = tr["runtime_ms"], te["runtime_ms"]

    model = GradientBoostingRegressor(
        n_estimators=350, max_depth=3, learning_rate=0.06, subsample=0.9, random_state=7
    )
    model.fit(Xtr, ytr)
    pred = model.predict(Xte)

    # prediction interval (90%) with two quantile models
    lo = GradientBoostingRegressor(loss="quantile", alpha=0.05, n_estimators=250, max_depth=3, random_state=7)
    hi = GradientBoostingRegressor(loss="quantile", alpha=0.95, n_estimators=250, max_depth=3, random_state=7)
    lo.fit(Xtr, ytr)
    hi.fit(Xtr, ytr)
    lo_p, hi_p = lo.predict(Xte), hi.predict(Xte)
    coverage = float(np.mean((yte >= lo_p) & (yte <= hi_p)) * 100)

    fam_median = tr.groupby("family")["runtime_ms"].median()
    global_median = float(tr["runtime_ms"].median())

    results = {
        "local_gbm": {**metrics(yte, pred), "p90_coverage_pct": coverage},
        "heuristic_family_median": metrics(yte, te["family"].map(fam_median)),
        "heuristic_global_median": metrics(yte, np.full(len(te), global_median)),
    }

    # per-family breakdown for the main model
    te = te.assign(pred=pred)
    per_family = {
        fam: {**metrics(g["runtime_ms"], g["pred"]), "n": int(len(g))}
        for fam, g in te.groupby("family")
    }

    # feature importance
    importance = dict(zip(Xtr.columns, model.feature_importances_.round(4)))

    # robustness: train on two workload profiles, test on the third (distribution shift)
    drift = {}
    for held in ["uniform", "mixed", "skewed"]:
        tr_d = fill_history(df[df["profile"] != held].copy(), df[df["profile"] != held])
        te_d = fill_history(df[df["profile"] == held].copy(), df[df["profile"] != held])
        if te_d.empty or tr_d.empty:
            continue
        m = GradientBoostingRegressor(n_estimators=250, max_depth=3, learning_rate=0.06, random_state=7)
        m.fit(design(tr_d), tr_d["runtime_ms"])
        pred_d = m.predict(design(te_d))
        drift[held] = {**metrics(te_d["runtime_ms"], pred_d), "n": int(len(te_d))}

    # robustness: a job family never seen in training
    unseen = {}
    for held in FAMILIES:
        tr_u = fill_history(df[df["family"] != held].copy(), df[df["family"] != held])
        te_u = fill_history(df[df["family"] == held].copy(), df[df["family"] != held])
        if te_u.empty:
            continue
        m = GradientBoostingRegressor(n_estimators=250, max_depth=3, learning_rate=0.06, random_state=7)
        m.fit(design(tr_u), tr_u["runtime_ms"])
        pred_u = m.predict(design(te_u))
        unseen[held] = {**metrics(te_u["runtime_ms"], pred_u), "n": int(len(te_u))}

    with (OUT / "predictors.json").open("w", encoding="utf-8") as fh:
        json.dump(
            {
                "train_runs": len(train_runs),
                "test_runs": len(test_runs),
                "n_train": int(len(tr)),
                "n_test": int(len(te)),
                "arms": results,
                "per_family": per_family,
                "feature_importance": importance,
                "drift_by_profile": drift,
                "unseen_family": unseen,
            },
            fh,
            indent=2,
        )

    print(f"train={len(tr)} test={len(te)}")
    for arm, m in results.items():
        print(f"{arm:26} MAE={m['mae_ms']:7.2f}ms  RMSE={m['rmse_ms']:7.2f}ms  MAPE={m['mape_pct']:5.1f}%")
    print(f"p90 interval coverage: {coverage:.1f}%")
    print("\ntop features:", sorted(importance.items(), key=lambda kv: -kv[1])[:5])
    print("\ndrift (held-out profile):", json.dumps(drift, indent=1)[:400])
    print("\nunseen family:", json.dumps(unseen, indent=1)[:400])


if __name__ == "__main__":
    main()
