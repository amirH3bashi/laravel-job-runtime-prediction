"""Count queue-level failures observed during the sweep.

The database driver claims rows with SELECT ... FOR UPDATE; under concurrent workers MariaDB can
abort a claim with a deadlock (1213). Those aborted jobs surface as MaxAttemptsExceeded and leave
the row reserved until retry_after. The count belongs in the paper: it is the reason a database
queue is a poor host for high worker concurrency, and it is measured, not assumed.
"""

from __future__ import annotations

import json
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[1]
LOG = ROOT / "app" / "storage" / "logs" / "laravel.log"
OUT = ROOT / "results" / "failures.json"


def main() -> None:
    text = LOG.read_text(encoding="utf-8", errors="replace") if LOG.exists() else ""
    errors = re.findall(r"^\[[^\]]+\] \w+\.ERROR: (.*)$", text, flags=re.M)

    deadlocks = [e for e in errors if "Deadlock found" in e]
    attempts = [e for e in errors if "attempted too many times" in e]
    lock_waits = [e for e in errors if "Lock wait timeout" in e]

    # total job executions, for a rate rather than a raw count
    import pandas as pd

    jobs = pd.read_csv(ROOT / "data" / "jobs.csv")
    executions = int(len(jobs))

    result = {
        "job_executions": executions,
        "deadlock_errors": len(deadlocks),
        "max_attempts_exceeded": len(attempts),
        "lock_wait_timeouts": len(lock_waits),
        "deadlock_rate_pct": round(100 * len(deadlocks) / max(executions, 1), 3),
    }
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
