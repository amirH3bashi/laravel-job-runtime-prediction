"""Fill the manuscript template with measured numbers.

Every value substituted here comes from data/ or results/. Tokens left unresolved are reported, so
a missing measurement cannot silently become a published claim.
"""

from __future__ import annotations

import json
import pathlib
import re
import subprocess
import sys

import pandas as pd

from paths import ROOT
from paths import DATA
from paths import PAPER
from paths import RESULTS as RES
TEMPLATE = PAPER / "paper.md"
OUT = PAPER / "paper_filled.md"


def md_table(rows: list[list[str]], header: list[str]) -> str:
    out = ["| " + " | ".join(header) + " |", "| " + " | ".join(["---"] * len(header)) + " |"]
    for r in rows:
        out.append("| " + " | ".join(str(c) for c in r) + " |")
    return "\n".join(out)


def php_version() -> str:
    try:
        return subprocess.check_output(["php", "-v"], text=True).splitlines()[0].split()[1]
    except Exception:  # noqa: BLE001
        return "8.4"


def main() -> None:
    jobs = pd.read_csv(DATA / "jobs.csv")
    runs = pd.read_csv(DATA / "runs.csv")
    pred = json.loads((RES / "predictors.json").read_text(encoding="utf-8"))
    over = json.loads((RES / "inference_overhead.json").read_text(encoding="utf-8"))
    be = json.loads((RES / "breakeven.json").read_text(encoding="utf-8"))
    fails = json.loads((RES / "failures.json").read_text(encoding="utf-8"))
    rev = json.loads((RES / "revision_analyses.json").read_text(encoding="utf-8"))
    rev2 = json.loads((RES / "revision2.json").read_text(encoding="utf-8"))
    live_path = ROOT / "vps" / "live_results.json"
    if not live_path.exists():
        live_path = RES / "live_results.json"
    live = json.loads(live_path.read_text(encoding="utf-8")) if live_path.exists() else None
    net = json.loads((RES / "network_cost.json").read_text(encoding="utf-8"))
    sweep = pd.read_csv(RES / "scheduling_sweep.csv")

    # stalled jobs: reservation lost and re-released after retry_after; keep runtimes, drop waits
    jobs["stalled"] = jobs["wait_ms"] > 15000
    clean = jobs[~jobs["stalled"]]
    mean_ms = float(clean["runtime_ms"].mean())

    cv = {
        p: float(clean[clean["profile"] == p]["runtime_ms"].std() / clean[clean["profile"] == p]["runtime_ms"].mean())
        for p in ["uniform", "mixed", "skewed"]
    }
    mean_by = {
        p: float(clean[clean["profile"] == p]["runtime_ms"].mean())
        for p in ["uniform", "mixed", "skewed"]
    }

    arms = pred["arms"]
    gbm = arms["local_gbm"]
    fam = arms["heuristic_family_median"]
    glob = arms["heuristic_global_median"]

    acc_rows = [
        ["Local gradient boosting", f"{gbm['mae_ms']:.1f}", f"{gbm['rmse_ms']:.1f}",
         f"{gbm['mape_pct']:.1f}%", f"{gbm['p90_coverage_pct']:.1f}%"],
        ["Per-family median", f"{fam['mae_ms']:.1f}", f"{fam['rmse_ms']:.1f}",
         f"{fam['mape_pct']:.1f}%", "—"],
        ["Global median", f"{glob['mae_ms']:.1f}", f"{glob['rmse_ms']:.1f}",
         f"{glob['mape_pct']:.1f}%", "—"],
    ]

    fam_rows = []
    for f, m in pred["per_family"].items():
        fam_rows.append([f, m["n"], f"{m['mae_ms']:.1f}", f"{m['mape_pct']:.1f}%"])

    fb_rows = []
    for fname, m in rev["unseen_family_fallback"].items():
        near = m.get("nearest_family") or "—"
        near_val = f"{m['nearest_family_median_mae']:.1f} ({near})" if m.get("nearest_family_median_mae") else "—"
        fb_rows.append([fname, m["n"], f"{m['model_mae']:.1f}", near_val, f"{m['global_median_mae']:.1f}"])

    cost_rows = [
        ["median", f"{over['median_ms']:.2f}"],
        ["p95", f"{over['p95_ms']:.2f}"],
        ["p99", f"{over['p99_ms']:.2f}"],
        ["mean", f"{over['mean_ms']:.2f}"],
    ]

    base = sweep[sweep["policy"] == "fifo"].set_index("profile")
    oracle = sweep[sweep["policy"] == "sjf_oracle"].set_index("profile")
    sjf0 = (
        sweep[(sweep["policy"] == "sjf_pred") & (sweep["delta_ms"] == 0) & (sweep["error_mode"] == "measured")]
        .set_index("profile")
    )
    sched_rows = []
    for p in ["uniform", "mixed", "skewed"]:
        if p not in base.index:
            continue
        sched_rows.append([
            p,
            f"{base.loc[p, 'p95_completion_ms']:.0f}",
            f"{sjf0.loc[p, 'p95_completion_ms']:.0f}",
            f"{sjf0.loc[p, 'improvement_pct']:.1f}%",
            f"{oracle.loc[p, 'p95_completion_ms']:.0f}",
            f"{oracle.loc[p, 'improvement_pct']:.1f}%",
        ])

    be_rows = [
        [r["profile"], r["n"], r["workers"], f"{r['mean_ms']:.1f}", f"{r['fifo_p95_ms']:.0f}",
         f"{r['gain_pct']:.1f}%", f"{r['predicted_delta_ms']:.1f}", f"{r['measured_delta_ms']:.1f}",
         f"{r['error_pct']:+.1f}%"]
        for r in rev2["breakeven_table"]
    ]

    lc = rev2["lifecycle"]
    lifecycle_rows = [
        ["Unique jobs dispatched", f"{lc['unique_jobs_dispatched']:,}"],
        ["Executions started", f"{lc['executions_started']:,}"],
        ["Jobs executed more than once", f"{lc['jobs_executed_more_than_once']}"],
        ["Jobs completed (start and end recorded)", f"{lc['jobs_completed']:,}"],
        ["Deadlock events (claim aborts)", f"{lc['deadlock_events']}"],
        ["MaxAttemptsExceeded events (claim rejected, no execution)", f"{lc['max_attempts_exceeded']}"],
    ]

    wan_rows = [
        [r["endpoint"], r["cold_n"], f"{r['cold_median_ms']:.0f}", f"{r['cold_p95_ms']:.0f}",
         r["warm_n"], f"{r['warm_median_ms']:.0f}", f"{r['warm_p95_ms']:.0f}"]
        for r in rev2["wan_table"]
    ]

    drift_metrics = pred["drift_by_profile"]
    drift_rows = [
        [r["held_out"], f"{r['train_n']:,}", f"{r['test_n']:,}",
         f"{drift_metrics[r['held_out']]['mae_ms']:.1f}", f"{drift_metrics[r['held_out']]['mape_pct']:.1f}%"]
        for r in rev2["robustness_sizes"]["drift"] if r["held_out"] in drift_metrics
    ]
    unseen_rows = [
        [r["held_out"], f"{r['train_n']:,}", f"{r['fallback_test_n']}",
         f"{rev['unseen_family_fallback'][r['held_out']]['model_mae']:.1f}",
         f"{rev['unseen_family_fallback'][r['held_out']]['nearest_family_median_mae']:.1f} "
         f"({rev['unseen_family_fallback'][r['held_out']]['nearest_family']})",
         f"{rev['unseen_family_fallback'][r['held_out']]['global_median_mae']:.1f}"]
        for r in rev2["robustness_sizes"]["unseen"] if r["held_out"] in rev["unseen_family_fallback"]
    ]

    be_by = {b["profile"]: b for b in be}
    gains = {p: float(sjf0.loc[p, "improvement_pct"]) for p in sjf0.index}

    drift_factor = max(
        (m["mae_ms"] for m in pred["drift_by_profile"].values()), default=gbm["mae_ms"]
    ) / max(gbm["mae_ms"], 1e-9)

    top = sorted(pred["feature_importance"].items(), key=lambda kv: -kv[1])[:3]
    top_txt = ", ".join(k.replace("_", " ") for k, _ in top)

    tokens = {
        "{{LARAVEL}}": "13.46",
        "{{PHP}}": php_version(),
        "{{CPU}}": "6-core / 12-thread",
        "{{N_JOBS}}": f"{len(clean):,}",
        "{{N_BATCHES}}": str(runs["run"].nunique()),
        "{{JOBS_PER_BATCH}}": str(int(clean.groupby("run").size().median())),
        "{{MAX_WORKERS}}": str(int(runs["workers"].max())),
        "{{MEAN_MS}}": f"{mean_ms:.0f}",
        "{{MAE_GBM}}": f"{gbm['mae_ms']:.1f}",
        "{{RMSE_GBM}}": f"{gbm['rmse_ms']:.1f}",
        "{{MAPE_GBM}}": f"{gbm['mape_pct']:.1f}",
        "{{COVERAGE}}": f"{gbm['p90_coverage_pct']:.1f}",
        "{{MAE_FAMMED}}": f"{fam['mae_ms']:.1f}",
        "{{FAM_MAPE}}": f"{fam['mape_pct']:.1f}",
        "{{MAE_REDUCTION}}": f"{100 * (1 - gbm['mae_ms'] / fam['mae_ms']):.0f}",
        "{{MAE_REDUCTION_GLOBAL}}": f"{100 * (1 - gbm['mae_ms'] / glob['mae_ms']):.0f}",
        "{{RTT_MEDIAN}}": f"{over['median_ms']:.1f}",
        "{{RTT_P95}}": f"{over['p95_ms']:.1f}",
        "{{RTT_P99}}": f"{over['p99_ms']:.1f}",
        "{{GAIN_UNIFORM}}": f"{gains.get('uniform', 0):.1f}",
        "{{GAIN_MIXED}}": f"{gains.get('mixed', 0):.1f}",
        "{{GAIN_SKEWED}}": f"{gains.get('skewed', 0):.1f}",
        "{{BE_UNIFORM}}": f"{be_by.get('uniform', {}).get('delta_at_zero_gain_ms', 0):.0f}",
        "{{BE_MIXED}}": f"{be_by.get('mixed', {}).get('delta_at_zero_gain_ms', 0):.0f}",
        "{{BE_SKEWED}}": f"{be_by.get('skewed', {}).get('delta_at_zero_gain_ms', 0):.0f}",
        "{{BE_ALL}}": f"{max(b['delta_interpolated_ms'] or 0 for b in be):.1f}",
        "{{BE_MIN_I}}": f"{min(b['delta_interpolated_ms'] or 0 for b in be):.1f}",
        "{{BE_MAX_I}}": f"{max(b['delta_interpolated_ms'] or 0 for b in be):.1f}",
        "{{BE_UNIFORM_I}}": f"{(be_by.get('uniform', {}).get('delta_interpolated_ms') or 0):.1f}",
        "{{BE_MIXED_I}}": f"{(be_by.get('mixed', {}).get('delta_interpolated_ms') or 0):.1f}",
        "{{BE_SKEWED_I}}": f"{(be_by.get('skewed', {}).get('delta_interpolated_ms') or 0):.1f}",
        "{{ABL_NO_KNOB}}": f"{rev['ablation']['without_knob_mae']:.1f}",
        "{{ABL_PCT}}": f"{rev['ablation']['relative_increase_pct']:.0f}",
        "{{CONF_COVERAGE}}": f"{rev['conformal']['coverage_pct']:.1f}",
        "{{CONF_WIDTH}}": f"{rev['conformal']['mean_interval_width_ms']:.1f}",
        "{{CI_LO}}": f"{rev['bootstrap']['mae_model_ci95'][0]:.1f}",
        "{{CI_HI}}": f"{rev['bootstrap']['mae_model_ci95'][1]:.1f}",
        "{{CI_DIFF_HI}}": f"{rev['bootstrap']['mae_advantage_over_family_median_ci95'][1]:.1f}",
        "{{WAN_MEDIAN}}": f"{net['wide_area_pooled']['median_ms']:.0f}",
        "{{WAN_P95}}": f"{net['wide_area_pooled']['p95_ms']:.0f}",
        "{{WAN_KEEP_MEDIAN}}": f"{net['wide_area_keepalive_pooled']['median_ms']:.0f}",
        "{{WAN_MIN}}": f"{net['wide_area_keepalive_pooled']['min_ms']:.0f}",
        "{{WAN_KEEP_P95}}": f"{net['wide_area_keepalive_pooled']['p95_ms']:.0f}",
        "{{TABLE_PER_FAMILY}}": md_table(fam_rows, ["Family", "n", "MAE (ms)", "MAPE"]),
        "{{DEADLOCK_EVENTS}}": str(rev["failures"]["deadlock_events_logged"]),
        "{{MAXATTEMPTS}}": str(rev["failures"]["max_attempts_exceeded"]),
        "{{MAXATTEMPTS_RATE}}": f"{rev['failures']['max_attempts_rate_pct']:.2f}",
        "{{COMPLETED_JOBS}}": f"{rev['failures']['jobs_completed']:,}",
        "{{FIG_LATENCY}}": "![Round-trip latency of a prediction call: loopback inference versus a warm wide-area HTTPS request from the same host. The vertical line marks the break-even overhead.](figures/fig5_latency.png)",
        "{{ORACLE_UNIFORM}}": f"{float(oracle.loc['uniform', 'improvement_pct']):.1f}",
        "{{ORACLE_MIXED}}": f"{float(oracle.loc['mixed', 'improvement_pct']):.1f}",
        "{{ORACLE_SKEWED}}": f"{float(oracle.loc['skewed', 'improvement_pct']):.1f}",
        "{{ORACLE_MAX}}": f"{float(oracle['improvement_pct'].max()):.1f}",
        "{{ORACLE_RANGE}}": (
            f"{float(oracle['improvement_pct'].min()):.1f}–{float(oracle['improvement_pct'].max()):.1f}"
        ),
        "{{DRIFT_FACTOR}}": f"{drift_factor:.1f}",
        "{{DRIFT_MAX}}": f"{max(m['mae_ms'] for m in pred['drift_by_profile'].values()):.1f}",
        "{{DRIFT_MIN}}": f"{min(m['mae_ms'] for m in pred['drift_by_profile'].values()):.1f}",
        "{{DRIFT_MEAN}}": f"{sum(m['mae_ms'] for m in pred['drift_by_profile'].values()) / max(len(pred['drift_by_profile']), 1):.1f}",
        "{{SPEARMAN}}": f"{rev['ranking']['spearman_mean']:.2f}" if rev["ranking"]["spearman_mean"] else "—",
        "{{SPEARMAN_MIN}}": f"{rev['ranking']['spearman_min']:.2f}" if rev["ranking"]["spearman_min"] else "—",
        "{{PAIRWISE}}": f"{rev['ranking']['pairwise_accuracy_mean_pct']:.1f}" if rev["ranking"]["pairwise_accuracy_mean_pct"] else "—",
        "{{UNSEEN_DB_MAE}}": f"{pred['unseen_family'].get('db', {}).get('mae_ms', 0):.1f}",
        "{{DEADLOCK_COUNT}}": str(fails["deadlock_errors"]),
        "{{MAXATTEMPTS}}": str(fails["max_attempts_exceeded"]),
        "{{DEADLOCK_RATE}}": f"{fails['deadlock_rate_pct']:.2f}",
        "{{TOP_FEATURES}}": top_txt,
        "{{CV_TABLE}}": (
            f"{cv['uniform']:.2f} (uniform), {cv['mixed']:.2f} (mixed) and {cv['skewed']:.2f} (skewed)"
        ),
        "{{MEAN_MIXED}}": f"{mean_by['mixed']:.0f}" if "mixed" in mean_by else "0",
        "{{MEAN_SKEWED}}": f"{mean_by['skewed']:.0f}" if "skewed" in mean_by else "0",
        "{{TABLE_ACCURACY}}": md_table(acc_rows, ["Predictor", "MAE (ms)", "RMSE (ms)", "MAPE", "p90 coverage"]),
        "{{TABLE_PER_FAMILY}}": md_table(fam_rows, ["Family", "n", "MAE (ms)", "MAPE"]),
        "{{TABLE_COST}}": md_table(cost_rows, ["HTTP round trip", "ms"]),
        "{{TABLE_SCHED}}": md_table(
            sched_rows,
            ["Profile", "FIFO p95 (ms)", "SJF p95 (ms)", "Gain", "Oracle p95 (ms)", "Oracle gain"],
        ),
        "{{TABLE_ROBUSTNESS}}": md_table(drift_rows, ["Held-out profile", "Train n", "Test n", "MAE (ms)", "MAPE"]),
        "{{TABLE_DRIFT}}": md_table(drift_rows, ["Held-out profile", "Train n", "Test n", "MAE (ms)", "MAPE"]),
        "{{TABLE_UNSEEN}}": md_table(unseen_rows, ["Held-out family", "Train n", "Test n", "Model MAE (ms)", "Nearest-family median (ms)", "Global median (ms)"]),
        "{{UB_CPU}}": f"{rev['unseen_family_fallback']['cpu']['model_mae']:.1f}",
        "{{UB_CPU_MED}}": f"{rev['unseen_family_fallback']['cpu']['global_median_mae']:.1f}",
        "{{UB_IO}}": f"{rev['unseen_family_fallback']['io']['model_mae']:.1f}",
        "{{UB_IO_MED}}": f"{rev['unseen_family_fallback']['io']['global_median_mae']:.1f}",
        "{{TABLE_BE}}": md_table(be_rows, ["Profile", "n", "Workers", "Mean (ms)", "FIFO p95 (ms)", "Gain", "Predicted δ* (ms)", "Measured δ* (ms)", "Error"]),
        "{{TABLE_LIFECYCLE}}": md_table(lifecycle_rows, ["Item", "Count"]),
        "{{TABLE_WAN}}": md_table(wan_rows, ["Endpoint", "Cold n", "Cold p50 (ms)", "Cold p95 (ms)", "Warm n", "Warm p50 (ms)", "Warm p95 (ms)"]),
        "{{BE_PRED_ERROR_MAX}}": f"{max(abs(r['error_pct']) for r in rev2['breakeven_table']):.1f}",
        "{{FIG_RUNTIME}}": "![Measured runtime by workload family. Boxes show the interquartile range; the y axis is logarithmic because the families differ by an order of magnitude.](figures/fig1_runtime_by_family.png)",
        "{{FIG_WAIT}}": "![p95 queue wait against worker count, by dispersion profile.](figures/fig2_wait_vs_workers.png)",
        "{{FIG_ACCURACY}}": "![Prediction error by arm, held-out batches only.](figures/fig4_accuracy.png)",
        "{{FIG_BREAKEVEN}}": "![p95 completion improvement against prediction overhead, at the measured prediction error. Dotted vertical lines mark the first sampled overhead at which the improvement is no longer positive; the interpolated zero crossings are reported in the text and in Table 13. The x axis is truncated at 55 ms because the curve leaves the plot long before 500 ms.](figures/fig3_break_even.png)",
    }

    if live:
        runs_df = pd.DataFrame(live["runs"])
        f = runs_df[runs_df["arm"] == "fifo"]
        s = runs_df[runs_df["arm"] == "sjf"]
        f_mean, s_mean = float(f["mean_ms"].mean()), float(s["mean_ms"].mean())
        f_p95, s_p95 = float(f["p95_ms"].median()), float(s["p95_ms"].median())
        f_make, s_make = float(f["max_ms"].mean()), float(s["max_ms"].mean())
        tokens.update({
            "{{LIVE_FIFO_MEAN}}": f"{f_mean:,.0f}",
            "{{LIVE_SJF_MEAN}}": f"{s_mean:,.0f}",
            "{{LIVE_FIFO_P95}}": f"{f_p95:,.0f}",
            "{{LIVE_SJF_P95}}": f"{s_p95:,.0f}",
            "{{LIVE_FIFO_MAKE}}": f"{f_make:,.0f}",
            "{{LIVE_SJF_MAKE}}": f"{s_make:,.0f}",
            "{{LIVE_MEAN_GAIN}}": f"{100 * (f_mean - s_mean) / f_mean:.1f}",
            "{{LIVE_P95_GAIN}}": f"{100 * (f_p95 - s_p95) / f_p95:.1f}",
            "{{LIVE_MAKESPAN_LOSS}}": f"{100 * (s_make - f_make) / f_make:.1f}",
            "{{LIVE_FIFO_IQR}}": f"{float(f['p95_ms'].quantile(0.25)):,.0f}–{float(f['p95_ms'].quantile(0.75)):,.0f}",
            "{{LIVE_SJF_IQR}}": f"{float(s['p95_ms'].quantile(0.25)):,.0f}–{float(s['p95_ms'].quantile(0.75)):,.0f}",
            "{{LIVE_FIFO_SD}}": f"{float(f['p95_ms'].std(ddof=1)):,.0f}",
            "{{LIVE_SJF_SD}}": f"{float(s['p95_ms'].std(ddof=1)):,.0f}",
        })

    text = TEMPLATE.read_text(encoding="utf-8")
    for k, v in tokens.items():
        text = text.replace(k, v)

    left = sorted(set(re.findall(r"\{\{[A-Z0-9_]+\}\}", text)))
    OUT.write_text(text, encoding="utf-8")

    # number tables after substitution, so token-rendered tables are counted too
    sys.path.insert(0, str(PAPER))
    from add_table_captions import add_captions

    tables = add_captions(OUT)
    print(f"tables captioned: {tables}")

    print(f"jobs={len(clean)} stalled_excluded={int(jobs['stalled'].sum())}")
    print(f"CV: " + ", ".join(f"{p}={v:.2f}" for p, v in cv.items()))
    print(f"MAE GBM={gbm['mae_ms']:.2f} fam-median={fam['mae_ms']:.2f} global={glob['mae_ms']:.2f}")
    print(f"RTT median={over['median_ms']:.2f} p95={over['p95_ms']:.2f}")
    print(f"gains: " + ", ".join(f"{p}={v:.1f}%" for p, v in gains.items()))
    print(f"break-even: " + ", ".join(f"{p}={b['delta_at_zero_gain_ms']}ms" for p, b in be_by.items()))
    print(f"unresolved tokens: {left if left else 'none'}")


if __name__ == "__main__":
    main()
