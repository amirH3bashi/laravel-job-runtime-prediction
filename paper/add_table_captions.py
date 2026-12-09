"""Insert numbered table captions before every markdown table in the filled manuscript.

Captions are position-based, so numbering always matches the rendered order. Idempotent: existing
markers are stripped first.
"""

from __future__ import annotations

import pathlib
import re
import sys

PAPER = pathlib.Path(__file__).resolve().parent / "paper_filled.md"

CAPTIONS = [
    "Timing quantities used in this paper.",
    "Features available at dispatch time, with type and source.",
    "Why web-framework jobs are not HPC jobs.",
    "Prior work and what it does not cover.",
    "Search record used to establish the gap.",
    "Workload families and their size parameter.",
    "Metrics reported at each layer.",
    "Prediction error by arm, held-out batches only.",
    "Prediction error per workload family for the local model.",
    "Cost of a prediction call on loopback (n = 399).",
    "Wide-area round trips per endpoint, cold and warm connections.",
    "Scheduling outcome per profile at zero overhead with six workers, measured error.",
    "Break-even overhead: simulated crossing versus the closed-form estimate.",
    "Leave-one-profile-out: training and test sizes with held-out error.",
    "Leave-one-family-out: model versus median fallback on the held-out family's test subset.",
    "Job lifecycle during the sweep.",
    "Live comparison of FIFO and three-level priority on a single worker.",
]


def add_captions(path: pathlib.Path = PAPER) -> int:
    text = path.read_text(encoding="utf-8")
    text = re.sub(r"^\[\[TABLE \d+: .*?\]\]\n", "", text, flags=re.M)

    lines = text.split("\n")
    out: list[str] = []
    n = 0
    for line in lines:
        is_table = line.startswith("|") and (not out or not out[-1].startswith("|"))
        if is_table:
            n += 1
            if n > len(CAPTIONS):
                raise SystemExit(f"more tables than captions: table {n}")
            out.append(f"[[TABLE {n}: {CAPTIONS[n - 1]}]]")
        out.append(line)

    if n != len(CAPTIONS):
        raise SystemExit(f"found {n} tables but have {len(CAPTIONS)} captions")

    path.write_text("\n".join(out), encoding="utf-8")
    return n


if __name__ == "__main__":
    target = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else PAPER
    print(f"inserted {add_captions(target)} captions into {target.name}")
