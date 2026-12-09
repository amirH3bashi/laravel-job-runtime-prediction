"""One-off: replace hard-coded ROOT paths with the shared paths module."""

from __future__ import annotations

import pathlib
import re

HERE = pathlib.Path(__file__).parent

RULES = [
    ('ROOT = pathlib.Path(__file__).resolve().parents[1]', 'from paths import ROOT'),
    ('DATA = ROOT / "data"', 'from paths import DATA'),
    ('RES = ROOT / "results"', 'from paths import RESULTS as RES'),
    ('OUT = ROOT / "results"', 'from paths import RESULTS as OUT'),
    ('OUT = ROOT / "data"', 'from paths import DATA as OUT'),
    ('FIG = ROOT / "figures"', 'from paths import FIGURES as FIG'),
    ('TRACES = ROOT / "app" / "storage" / "app" / "bench" / "traces.jsonl"', 'from paths import TRACES'),
    ('LOG = ROOT / "app" / "storage" / "logs" / "laravel.log"', 'from paths import LARAVEL_LOG as LOG'),
    ('OUT = ROOT / "results" / "failures.json"', 'from paths import RESULTS\nOUT = RESULTS / "failures.json"'),
    ('OUT.mkdir(exist_ok=True)', 'OUT.mkdir(parents=True, exist_ok=True)'),
    ('FIG.mkdir(exist_ok=True)', 'FIG.mkdir(parents=True, exist_ok=True)'),
]

for path in sorted(HERE.glob("*.py")):
    if path.name in {"paths.py", "migrate_paths.py"}:
        continue
    text = path.read_text(encoding="utf-8")
    original = text
    for old, new in RULES:
        text = text.replace(old, new)
    # collapse duplicated imports of the same name on consecutive lines
    text = re.sub(r"(from paths import [^\n]+\n)(?:\s*from paths import [^\n]+\n)+", r"\1", text) if False else text
    if text != original:
        path.write_text(text, encoding="utf-8")
        print("patched", path.name)
    else:
        print("unchanged", path.name)
