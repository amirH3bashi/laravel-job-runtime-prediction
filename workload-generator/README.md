# Workload generator

The four job families, the tracing trait, and the dispatch command. These files are mirrored from
`laravel-app/` so the workload can be read on its own; the application copy is the one that runs.

| File | Destination in the app |
| --- | --- |
| `Bench.php` | `app/Support/Bench.php` |
| `TracesJob.php` | `app/Jobs/Concerns/TracesJob.php` |
| `CpuJob.php`, `DbJob.php`, `IoJob.php`, `ApiJob.php` | `app/Jobs/` |
| `DispatchWorkload.php` | `app/Console/Commands/DispatchWorkload.php` |

## What each family does

| Family | Work | Sizes (`knob`) |
| --- | --- | --- |
| `CpuJob` | iterated SHA-256 | 8k, 40k, 160k iterations |
| `DbJob` | insert, count and delete rows | 40, 160, 640 rows |
| `IoJob` | write, flush and read a file | 64 KB, 512 KB, 2 MB |
| `ApiJob` | call the stub HTTP dependency | 10, 50, 150 ms |

## Dispatch

```bash
php artisan bench:dispatch --run=w4-mixed-r1 --jobs=250 --profile=mixed --seed=11 --workers=4
```

Profiles: `uniform` (every job at the medium size), `mixed` (sizes drawn uniformly) and `skewed`
(80% smallest, 20% largest). Each job writes a `dispatch` row before it is queued; the job itself
writes `start` and `end` rows. The three rows carry the same `benchId`, which is how the analysis
reconstructs queue wait and runtime.

`knob` is a public property of the job and therefore part of the serialised payload. It is the
operation size, available at dispatch; the paper's ablation removes it to show how much accuracy
depends on knowing the work size rather than inferring it from payload bytes.
