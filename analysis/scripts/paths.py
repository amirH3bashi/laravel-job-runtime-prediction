"""Resolve pipeline paths for both the working tree and the published repository.

The same scripts run in two layouts:

  working tree : experiments/analysis/*.py, data/ and results/ beside experiments/
  repository   : analysis/scripts/*.py, data/ and results/tables/ beside the scripts

Detecting the root by looking for `data/` and `analysis/` keeps every script free of absolute
paths, which is what makes the reproduction commands in the README work on a fresh clone.
"""

from __future__ import annotations

import pathlib

HERE = pathlib.Path(__file__).resolve().parent


def _find_root() -> pathlib.Path:
    for candidate in [HERE, *HERE.parents]:
        if (candidate / "data").is_dir() and (candidate / "analysis").is_dir():
            return candidate
    return HERE.parents[1]


ROOT = _find_root()
DATA = ROOT / "data"
RESULTS = ROOT / "results" / "tables" if (ROOT / "results" / "tables").is_dir() else ROOT / "results"
FIGURES = ROOT / "analysis" / "figures" if (ROOT / "analysis" / "figures").is_dir() else ROOT / "figures"
PAPER = ROOT / "paper" if (ROOT / "paper").is_dir() else ROOT.parent / "paper"

_sweep = DATA / "traces" / "queue_sweep.jsonl"
TRACES = _sweep if _sweep.exists() else ROOT / "app" / "storage" / "app" / "bench" / "traces.jsonl"
LIVE_TRACES = DATA / "traces" / "live_linux.jsonl"
LARAVEL_LOG = ROOT / "app" / "storage" / "logs" / "laravel.log"


def ensure(*paths: pathlib.Path) -> None:
    for path in paths:
        path.mkdir(parents=True, exist_ok=True)
