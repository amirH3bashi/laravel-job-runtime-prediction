"""Analyses added in response to review.

1. Ablation: how much of the accuracy depends on the operation-size feature (`knob`)?
2. Fallback for an unseen job family: global median vs a similar family's median vs the model.
3. Conformal calibration of the 90% interval, evaluated on the same held-out batches.
4. Bootstrap confidence intervals for MAE and for the paired model-minus-median difference.
5. Failure accounting: deadlock events, unique jobs that never completed, and final failures.
"""

from __future__ import annotations

import json
import pathlib

import numpy as np
import pandas as pd
from sklearn.ensemble import GradientBoostingRegressor
from sklearn.metrics import mean_absolute_error

ROOT = pathlib.Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
RES = ROOT / "results"

BASE_FEATURES = ["blob", "payload", "depth", "workers", "hist_mean_ms", "hist_count"]
WITH_KNOB = ["knob_log"] + BASE_FEATURES
FAMILIES = ["cpu", "db", "io", "api"]


def design(df: pd.DataFrame, features: list[str]) -> pd.DataFrame:
    X = df[features].copy()
    for fam in FAMILIES:
        X[f"fam_{fam}"] = (df["family"] == fam).astype(int)
    return X


def split_runs(df: pd.DataFrame, seed: int = 7):
    runs = sorted(df["run"].unique())
    rng = np.random.default_rng(seed)
    rng.shuffle(runs)
    cut = max(1, int(len(runs) * 0.7))
    return set(runs[:cut]), set(runs[cut:])


def fill_history(df: pd.DataFrame, reference: pd.DataFrame) -> pd.DataFrame:
    med = reference.groupby("family")["runtime_ms"].median()
    global_med = float(reference["runtime_ms"].median())
    out = df.copy()
    out["hist_mean_ms"] = pd.to_numeric(out["hist_mean_ms"], errors="coerce").astype(float)
    fallback = out["family"].map(med).fillna(global_med).astype(float)
    out["hist_mean_ms"] = out["hist_mean_ms"].fillna(fallback)
    return out


def fit(df: pd.DataFrame, features: list[str]) -> GradientBoostingRegressor:
    m = GradientBoostingRegressor(n_estimators=350, max_depth=3, learning_rate=0.06,
                                  subsample=0.9, random_state=7)
    m.fit(design(df, features), df["runtime_ms"])
    return m


def main() -> None:
    jobs = pd.read_csv(DATA / "jobs.csv")
    train_runs, test_runs = split_runs(jobs)
    tr = fill_history(jobs[jobs["run"].isin(train_runs)].copy(), jobs[jobs["run"].isin(train_runs)])
    te = fill_history(jobs[jobs["run"].isin(test_runs)].copy(), jobs[jobs["run"].isin(train_runs)])
    y = te["runtime_ms"].to_numpy()

    # ---- 1. ablation
    pred_knob = fit(tr, WITH_KNOB).predict(design(te, WITH_KNOB))
    pred_noknob = fit(tr, BASE_FEATURES).predict(design(te, BASE_FEATURES))
    ablation = {
        "with_knob_mae": float(mean_absolute_error(y, pred_knob)),
        "without_knob_mae": float(mean_absolute_error(y, pred_noknob)),
        "relative_increase_pct": float(
            100 * (mean_absolute_error(y, pred_noknob) - mean_absolute_error(y, pred_knob))
            / mean_absolute_error(y, pred_knob)
        ),
        "note": "knob is a public property of the job and therefore present in the serialised payload",
    }

    # ---- 2. fallback for an unseen family
    fam_med = tr.groupby("family")["runtime_ms"].median()
    global_med = float(tr["runtime_ms"].median())
    family_mean = tr.groupby("family")["runtime_ms"].mean().sort_values()
    fallback = {}
    for held in FAMILIES:
        tr_u = fill_history(tr[tr["family"] != held].copy(), tr[tr["family"] != held])
        te_u = fill_history(te[te["family"] == held].copy(), tr[tr["family"] != held])
        if te_u.empty:
            continue
        m = fit(tr_u, WITH_KNOB)
        pred_u = m.predict(design(te_u, WITH_KNOB))
        # nearest family in mean runtime among those seen
        nearest = None
        if len(tr_u):
            target = te_u["runtime_ms"].mean()
            nearest = (family_mean[family_mean.index != held] - target).abs().idxmin()
        fallback[held] = {
            "n": int(len(te_u)),
            "model_mae": float(mean_absolute_error(te_u["runtime_ms"], pred_u)),
            "global_median_mae": float(mean_absolute_error(te_u["runtime_ms"], np.full(len(te_u), global_med))),
            "nearest_family_median_mae": (
                float(mean_absolute_error(te_u["runtime_ms"], np.full(len(te_u), fam_med[nearest])))
                if nearest else None
            ),
            "nearest_family": nearest,
        }

    # ---- 3. split conformal calibration
    cal_runs = sorted(train_runs)[: max(1, len(train_runs) // 5)]
    fit_runs = [r for r in train_runs if r not in cal_runs]
    tr_fit = tr[tr["run"].isin(fit_runs)]
    tr_cal = tr[tr["run"].isin(cal_runs)]
    m_cal = fit(tr_fit, WITH_KNOB)
    resid = np.abs(tr_cal["runtime_ms"].to_numpy() - m_cal.predict(design(tr_cal, WITH_KNOB)))
    q90 = float(np.quantile(resid, 0.90))
    pred_cal = m_cal.predict(design(te, WITH_KNOB))
    coverage = float(np.mean((y >= pred_cal - q90) & (y <= pred_cal + q90)) * 100)
    width = float(np.mean(2 * q90))
    conformal = {
        "calibration_runs": len(cal_runs),
        "q90_absolute_residual_ms": q90,
        "coverage_pct": coverage,
        "mean_interval_width_ms": width,
    }

    # ---- 4. bootstrap CIs
    rng = np.random.default_rng(11)
    err_model = np.abs(y - pred_knob)
    err_fam = np.abs(y - te["family"].map(fam_med).to_numpy())
    boot_model, boot_diff = [], []
    n = len(y)
    for _ in range(2000):
        idx = rng.integers(0, n, n)
        boot_model.append(err_model[idx].mean())
        boot_diff.append(err_model[idx].mean() - err_fam[idx].mean())
    bootstrap = {
        "mae_model_ci95": [float(np.quantile(boot_model, 0.025)), float(np.quantile(boot_model, 0.975))],
        "mae_advantage_over_family_median_ci95": [
            float(np.quantile(boot_diff, 0.025)), float(np.quantile(boot_diff, 0.975))
        ],
        "note": "paired bootstrap over held-out jobs, 2000 resamples",
    }

    # ---- 3b. ranking quality: does the model order jobs correctly, not just predict their level?
    te_pred = te.assign(pred=pred_knob)
    spearman, pairwise = [], []
    for _, g in te_pred.groupby("run"):
        if len(g) < 10:
            continue
        ranks_pred = g["pred"].rank()
        ranks_true = g["runtime_ms"].rank()
        rho = float(ranks_pred.corr(ranks_true))
        spearman.append(rho)
        a = g["runtime_ms"].to_numpy()
        p = g["pred"].to_numpy()
        order = np.argsort(a)
        a_sorted, p_sorted = a[order], p[order]
        concordant = discordant = 0
        for i in range(len(a_sorted)):
            concordant += int(np.sum(p_sorted[i + 1:] > p_sorted[i]))
            discordant += int(np.sum(p_sorted[i + 1:] < p_sorted[i]))
        total = concordant + discordant
        if total:
            pairwise.append(concordant / total)
    ranking = {
        "spearman_mean": float(np.mean(spearman)) if spearman else None,
        "spearman_min": float(np.min(spearman)) if spearman else None,
        "pairwise_accuracy_mean_pct": float(100 * np.mean(pairwise)) if pairwise else None,
        "batches": len(spearman),
        "note": "computed per held-out batch, then averaged; pairwise counts only pairs with "
                "different true runtimes",
    }

    # ---- 5. failure accounting from traces
    jobs_all = jobs.copy()
    completed = int(jobs_all["end_ts"].notna().sum()) if "end_ts" in jobs_all else len(jobs_all)
    dispatched = int(len(jobs_all))
    # a job that never emitted an end row never completed
    finished = int((jobs_all["runtime_ms"] > 0).sum())
    lost = dispatched - finished
    log_text = (ROOT / "app" / "storage" / "logs" / "laravel.log").read_text(
        encoding="utf-8", errors="replace") if (ROOT / "app" / "storage" / "logs" / "laravel.log").exists() else ""
    import re

    # one line per error event; the raw text repeats the message in the "previous exception" block
    error_lines = re.findall(r"^\[[^\]]+\] \w+\.ERROR: (.*)$", log_text, flags=re.M)
    deadlock_events = sum(1 for line in error_lines if "Deadlock found" in line)
    max_attempts = sum(1 for line in error_lines if "attempted too many times" in line)
    failures = {
        "jobs_dispatched": dispatched,
        "jobs_completed": finished,
        "jobs_without_completion": lost,
        "loss_rate_pct": round(100 * lost / max(dispatched, 1), 3),
        "deadlock_events_logged": deadlock_events,
        "deadlock_event_rate_pct": round(100 * deadlock_events / max(dispatched, 1), 3),
        "max_attempts_exceeded": max_attempts,
        "max_attempts_rate_pct": round(100 * max_attempts / max(dispatched, 1), 3),
        "note": "events and jobs are different denominators; a job may log several deadlocks before failing",
    }

    out = {
        "ablation": ablation,
        "unseen_family_fallback": fallback,
        "conformal": conformal,
        "bootstrap": bootstrap,
        "ranking": ranking,
        "failures": failures,
    }
    (RES / "revision_analyses.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
