# Analysis

Scripts run in this order. Every table and figure in the paper is generated here from `data/`.

| Script | Produces |
| --- | --- |
| `build_dataset.py` | `data/jobs.csv`, `data/runs.csv` from the raw JSONL traces |
| `train_eval.py` | predictor comparison, per-family error, drift, unseen family, quantile coverage |
| `simulate.py` | scheduling replay, overhead/error sweep, break-even |
| `measure_inference_overhead.py` | loopback round-trip distribution |
| `network_cost.py` | wide-area round trips (cold and warm) |
| `revision_analyses.py` | ablation, conformal calibration, bootstrap CIs, ranking quality, failure accounting |
| `revision2.py` | break-even table, job lifecycle, per-endpoint network table, robustness sample sizes |
| `failures.py` | deadlock and max-attempt counts from the Laravel log |
| `figures.py` | the five figures used in the paper |
| `fill_paper.py` | substitutes measured numbers into the manuscript template |

## Notes

- `simulate.py` models prediction overhead as worker time consumed per job, so it scales with
  throughput; arrival timestamps are the measured ones.
- `revision_analyses.py` computes Spearman and pairwise ordering accuracy per held-out batch; the
  scheduler consumes an ordering, so these complement MAE.
- `fill_paper.py` refuses to leave an unresolved `{{TOKEN}}` silently: it prints any that remain.

Python dependencies are listed in `model/requirements.txt`.
