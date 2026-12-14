# Predicting Job Runtime in Laravel Queues

[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.25025711.svg)](https://doi.org/10.5281/zenodo.25025711)

Artifact for the paper **"Predicting Job Runtime in Laravel Queues: Accuracy, Scheduling Benefits,
and Inference Overhead"** by Amirhosein Bagheri Sheshtamad and Ali Zahedi (Imam Reza International
University, Mashhad, Iran).

Archived on Zenodo under the concept DOI `10.5281/zenodo.25025711` (always the latest version).
Version DOIs: `v1.0.3` → `10.5281/zenodo.25206695`, `v1.0.1` → `10.5281/zenodo.25025908`,
`v1.0.0` → `10.5281/zenodo.25025712`.

The study asks whether a runtime predictor can change a Laravel queue's scheduling decision for the
better, and what the prediction may cost. It measures 9,000 jobs in a controlled deployment, prices
the inference call on loopback and across the wide area, and replays the traces through FIFO,
shortest-predicted-job-first and oracle policies.

## Headline numbers

| Quantity | Value |
| --- | --- |
| Jobs measured | 9,000 in 36 batches (250 each) |
| Main host | Intel i5-12400F (6C/12T), 15.8 GB, Windows 11 |
| Stack | PHP 8.4.27, Laravel 13.46, MariaDB 10.4.32, database queue |
| Local model | 19.2 ms MAE (95% CI 17.8–20.7), Spearman 0.81, pairwise ordering 81.2% |
| Per-family median | 26.2 ms MAE |
| Loopback prediction call | 2.0 ms median |
| Wide-area call, warm | 143 ms median |
| p95 gain (replay, 6 workers) | 11.8–15.5% |
| Break-even overhead | 9.2–14.4 ms per job |
| Live check (1 worker) | mean −14.3%, p95 −6.6%, makespan +16.7% |

## Structure

```
laravel-app/          the Laravel 13 application under test (jobs, dispatch command, queue config)
workload-generator/   the four job families, tracing trait, and the dispatch command
worker-harness/       batch runners, the stub HTTP dependency, the live Linux runner
model/                train.py, predict.py (HTTP inference endpoint), requirements.txt
data/                 jobs.csv, runs.csv, raw JSONL traces (queue sweep and live run)
analysis/             all analysis scripts and the generated figures
results/              predictor metrics, scheduling sweep, break-even, failures, live results
paper/                manuscript (docx, pdf, md) and its figures
```

## Reproduce

```bash
# 1. application
cd laravel-app
composer install
cp .env.example .env
php artisan key:generate
php artisan migrate

# 2. stub third-party dependency (separate terminal, from the repository root)
php -S 127.0.0.1:8099 worker-harness/stub_api.php

# 3. measurement sweep: 36 batches, randomised (repository root)
powershell -File worker-harness/run_all.ps1 -Jobs 250 -Reps 3

# 4. analysis, in order
pip install -r model/requirements.txt
python analysis/scripts/build_dataset.py
python analysis/scripts/train_eval.py
python analysis/scripts/simulate.py
python analysis/scripts/measure_inference_overhead.py
python analysis/scripts/network_cost.py
python analysis/scripts/revision_analyses.py
python analysis/scripts/revision2.py
python analysis/scripts/failures.py
python analysis/scripts/figures.py

# 5. numbers into the manuscript, then render
python analysis/scripts/fill_paper.py
cd paper && python build_paper.py
```

`fill_paper.py` reads the manuscript template, substitutes every measured number, numbers the
tables, and reports any token it could not fill. Rendering needs `python-docx`; the PDF export uses
the installed Word instance on Windows, so another platform can rebuild the `.docx` but not the
`.pdf`.

Scripts resolve `data/`, `results/tables/`, `analysis/figures/` and `paper/` relative to the
repository root, so no absolute path needs editing. The end-to-end pipeline in this repository was
run after the last commit that touched the data.

## Data

`data/traces/queue_sweep.jsonl` is the append-only event log of the main sweep (27,000 rows: three
events per job). `data/traces/live_linux.jsonl` is the live single-worker run. The schema is
documented in `data/README.md`.

`jobs.csv` is the joined table used by every model: one row per job with the features observable at
dispatch and the measured outcomes. `runs.csv` aggregates it per batch.

## Scope and honesty notes

- The workloads are synthetic and the main sweep runs on one host. Accuracy is an upper bound.
- Scheduling is evaluated by replaying measured traces through a work-conserving simulator; a live
  single-worker check on a second host validates the mechanism, not the predictor.
- The prediction service is a controlled endpoint, not a commercial API. Wide-area numbers measure
  the network path from one host.
- Unseen job families are better served by a median fallback than by the model; this is reported in
  the paper rather than hidden.

## Authors and contributors

| Role | Name | GitHub |
| --- | --- | --- |
| Author | Amirhosein Bagheri Sheshtamad | [@amirH3bashi](https://github.com/amirH3bashi) |
| Author | Ali Zahedi | [@AliZahedi82](https://github.com/AliZahedi82) |
| Supervisor | Dr. Mojtaba Najafi Fadafan | — |

Repository access is limited to the two authors; both have write permission and both are credited as
co-authors of the artifact (`Co-authored-by` trailers in the commit history, and in `CITATION.cff`).

## Citation

See `CITATION.cff`. If you use the artifact, please cite the paper and the archived release:

```
Bagheri Sheshtamad, A., & Zahedi, A. (2026). Artifact for "Predicting Job Runtime in Laravel
Queues: Accuracy, Scheduling Benefits, and Inference Overhead" (v1.0.3). Zenodo.
https://doi.org/10.5281/zenodo.25025711
```

The concept DOI resolves to the latest version; cite the version DOI when the exact snapshot
matters (`10.5281/zenodo.25206695` for `v1.0.3`, `10.5281/zenodo.25025908` for `v1.0.1`,
`10.5281/zenodo.25025712` for `v1.0.0`).

## License

MIT, see `LICENSE`.
