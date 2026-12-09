# Worker harness

Scripts that run the queue sweep and the live Linux check.

## Windows (main sweep)

| Script | Purpose |
| --- | --- |
| `run_batch.ps1` | one batch: truncate the queue, boot workers, dispatch, drain, record failures |
| `run_all.ps1` | 36 batches over workers {1,2,4,6} × profiles {uniform,mixed,skewed} × 3 repetitions, randomised |
| `stub_api.php` | the third-party HTTP dependency used by `ApiJob` (`php -S 127.0.0.1:8099 stub_api.php`) |

Workers poll at 200 ms. A zero-poll pilot was rejected: idle workers turn into a tight loop against
the `jobs` table and dominate the measurement.

## Linux (live check)

`run_live.sh` compares FIFO with a three-level priority scheme on a real worker:

- FIFO: one queue.
- Priority: dispatch into `short`, `medium`, `long` and consume with
  `--queue=short,medium,long`, the closest approximation to shortest-job-first that stock Laravel
  supports.

180 jobs per arm, five runs per arm, alternating which arm goes first.

## Caveats

- The database driver deadlocks under concurrent claims; the harness records `failed_jobs` per batch
  so the paper can report the rate instead of hiding it.
- Jobs whose reservation is lost are re-released after `retry_after` and show a ~30 s wait; the
  analysis flags waits above 15 s and excludes them from wait statistics while keeping their
  measured runtime.
