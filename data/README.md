# Data

| File | Contents |
| --- | --- |
| `jobs.csv` | one row per job: dispatch-time features, measured queue wait, runtime, completion |
| `runs.csv` | per-batch aggregates (n, mean, CV, p95 runtime, p95 wait) |
| `traces/queue_sweep.jsonl` | raw event log of the main sweep (3 rows per job) |
| `traces/live_linux.jsonl` | raw event log of the live single-worker comparison |

## Trace schema

One JSON object per line, appended under an exclusive lock.

| Field | Meaning |
| --- | --- |
| `ts` | float seconds from `microtime(true)` |
| `event` | `dispatch`, `start` or `end` |
| `benchId` | identifier shared by the three rows of one job |
| `class`, `family`, `knob` | job class and its size parameter |
| `payload`, `blob` | serialised payload bytes and padding bytes |
| `depth` | queue depth observed at dispatch |
| `run`, `workers`, `profile` | batch identity |
| `pid` | worker process, so concurrent execution is visible |

## Feature derivation

`jobs.csv` is produced by `analysis/scripts/build_dataset.py`. History features are causal: for each
job only completions whose `end` timestamp precedes that job's `dispatch` timestamp are used.
Cold-start jobs keep a null and are filled from training medians downstream, never from evaluation
data.

## Stalled jobs

A job whose reservation is lost is re-released after `retry_after`. Those rows show a queue wait of
about 30 s and are flagged `stalled`; their measured runtime is kept, their wait is excluded.

## Live run

`live_linux.jsonl` uses the same schema with `arm` (`fifo` or `sjf`) instead of `profile`. Completion
in the paper is measured from the moment the queue is fully populated, which is why the analysis
recomputes `t0` per run.
