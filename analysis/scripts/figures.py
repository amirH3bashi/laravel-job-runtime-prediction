"""Figures for the paper. Reads only files produced by the measurement stage."""

from __future__ import annotations

import json
import pathlib

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

from paths import ROOT
from paths import DATA
from paths import RESULTS as RES
from paths import FIGURES as FIG
FIG.mkdir(parents=True, exist_ok=True)

plt.rcParams.update({
    "font.family": "serif",
    "font.serif": ["Times New Roman", "DejaVu Serif"],
    "font.size": 9,
    "axes.titlesize": 10,
    "axes.labelsize": 9,
    "figure.dpi": 300,
    "savefig.bbox": "tight",
})

FAMILY_LABEL = {"cpu": "CPU-bound", "db": "Database", "io": "I/O-bound", "api": "API-bound"}


def fig_runtime(jobs: pd.DataFrame) -> None:
    fig, ax = plt.subplots(figsize=(5.2, 3.0))
    order = ["cpu", "db", "io", "api"]
    data = [jobs[jobs["family"] == f]["runtime_ms"].clip(lower=0.05) for f in order]
    bp = ax.boxplot(data, tick_labels=[FAMILY_LABEL[f] for f in order], showfliers=False,
                    patch_artist=True, widths=0.55)
    for patch, color in zip(bp["boxes"], ["#d9e2f3", "#e2efd9", "#fff2cc", "#fbe4e4"]):
        patch.set_facecolor(color)
    ax.set_yscale("log")
    ax.set_ylabel("Job runtime (ms, log scale)")
    ax.set_title("Measured runtime by workload family")
    ax.grid(axis="y", linestyle=":", alpha=0.5)
    fig.savefig(FIG / "fig1_runtime_by_family.png")
    plt.close(fig)


def fig_wait(runs: pd.DataFrame) -> None:
    fig, ax = plt.subplots(figsize=(5.2, 3.0))
    for profile, marker in [("uniform", "o"), ("mixed", "s"), ("skewed", "^")]:
        g = runs[runs["profile"] == profile].groupby("workers")["wait_p95"].mean()
        ax.plot(g.index, g.values, marker=marker, label=profile)
    ax.set_xlabel("Concurrent workers")
    ax.set_ylabel("p95 queue wait (ms)")
    ax.set_title("Queue wait against worker count")
    ax.set_xticks(sorted(runs["workers"].unique()))
    ax.grid(linestyle=":", alpha=0.5)
    ax.legend(frameon=False)
    fig.savefig(FIG / "fig2_wait_vs_workers.png")
    plt.close(fig)


def fig_breakeven(sweep: pd.DataFrame) -> None:
    fig, ax = plt.subplots(figsize=(5.2, 3.1))
    for profile, color in [("uniform", "#4a6fa5"), ("mixed", "#c1873b"), ("skewed", "#8a3b3b")]:
        g = sweep[(sweep["profile"] == profile) & (sweep["policy"] == "sjf_pred")
                  & (sweep["error_mode"] == "measured")]
        g = g.sort_values("delta_ms")
        ax.plot(g["delta_ms"], g["improvement_pct"], marker="o", color=color,
                label=f"{profile} (CV={g['cv'].iloc[0]:.2f})")
        zero = g[g["improvement_pct"] <= 0]
        if not zero.empty:
            ax.axvline(zero["delta_ms"].iloc[0], color=color, linestyle=":", linewidth=0.9, alpha=0.7)
    ax.axhline(0, color="black", linewidth=0.8)
    ax.set_xlim(-5, 55)
    ax.set_ylim(-40, 20)
    ax.set_xlabel("Prediction overhead per job, δ (ms)")
    ax.set_ylabel("p95 completion improvement (%)")
    ax.set_title("Where prediction stops paying for itself")
    ax.grid(linestyle=":", alpha=0.5)
    ax.legend(frameon=False, title="Workload", fontsize=8)
    fig.savefig(FIG / "fig3_break_even.png")
    plt.close(fig)


def fig_accuracy(pred: dict) -> None:
    arms = pred["arms"]
    labels = ["External (HTTP)\nsame model", "Local GBM", "Family median", "Global median"]
    order = ["local_gbm", "heuristic_family_median", "heuristic_global_median"]
    vals = [arms[k]["mae_ms"] for k in order]

    fig, ax = plt.subplots(figsize=(5.2, 2.8))
    bars = ax.bar(range(len(vals)), vals, color=["#c9d6e8", "#b7cbb2", "#e8d9b7", "#e8c1c1"][:len(vals)])
    ax.set_xticks(range(len(vals)))
    ax.set_xticklabels([labels[1], labels[2], labels[3]])
    ax.set_ylabel("MAE (ms)")
    ax.set_title("Prediction error by arm")
    for b, v in zip(bars, vals):
        ax.text(b.get_x() + b.get_width() / 2, v, f"{v:.1f}", ha="center", va="bottom", fontsize=8)
    ax.grid(axis="y", linestyle=":", alpha=0.5)
    fig.savefig(FIG / "fig4_accuracy.png")
    plt.close(fig)


def fig_latency() -> None:
    loop = json.loads((RES / "inference_samples.json").read_text(encoding="utf-8"))
    net = json.loads((RES / "network_cost.json").read_text(encoding="utf-8"))
    import urllib.request

    # keep-alive samples are not stored raw; derive the median marker only
    fig, ax = plt.subplots(figsize=(5.2, 2.9))
    xs = sorted(loop)
    ys = [(i + 1) / len(xs) * 100 for i in range(len(xs))]
    ax.plot(xs, ys, label="loopback inference", color="#4a6fa5")
    ax.axvline(net["wide_area_keepalive_pooled"]["median_ms"], color="#8a3b3b", linestyle="--",
               label=f"wide-area median ({net['wide_area_keepalive_pooled']['median_ms']:.0f} ms)")
    ax.axvline(10.0, color="black", linestyle=":", label="break-even (~10 ms)")
    ax.set_xscale("log")
    ax.set_xlabel("Prediction round trip (ms, log scale)")
    ax.set_ylabel("Cumulative share of calls (%)")
    ax.set_title("Cost of a prediction call: loopback vs wide area")
    ax.grid(linestyle=":", alpha=0.5)
    ax.legend(frameon=False, fontsize=7.5, loc="lower right")
    fig.savefig(FIG / "fig5_latency.png")
    plt.close(fig)


def main() -> None:
    jobs = pd.read_csv(DATA / "jobs.csv")
    runs = pd.read_csv(DATA / "runs.csv")
    sweep = pd.read_csv(RES / "scheduling_sweep.csv")
    pred = json.loads((RES / "predictors.json").read_text(encoding="utf-8"))

    fig_runtime(jobs)
    fig_wait(runs)
    fig_breakeven(sweep)
    fig_accuracy(pred)
    fig_latency()
    print("figures written to", FIG)


if __name__ == "__main__":
    main()
