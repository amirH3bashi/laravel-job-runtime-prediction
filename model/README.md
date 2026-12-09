# Model

Fits the runtime predictor used in the paper and serves it over HTTP so the "external service" cost
can be measured rather than assumed.

## Files

| File | Purpose |
| --- | --- |
| `train.py` | trains the gradient-boosted model on `data/jobs.csv`, writes `model.pkl` and `metrics.json` |
| `predict.py` | HTTP endpoint that loads `model.pkl` and answers `POST /predict` with a predicted runtime |
| `requirements.txt` | Python dependencies |

## Train

```bash
pip install -r requirements.txt
python train.py --data ../data/jobs.csv --out model.pkl
```

The script reproduces the paper's protocol: batches are split 70/30 by run id (seed 7), history
features are filled from training medians only, and metrics are reported on held-out batches.

## Serve

```bash
python predict.py --model model.pkl --port 8100 --delay-ms 0
```

`--delay-ms` adds artificial latency inside the handler, which is how the paper emulates a remote
inference service without a second machine. The measured client-side round trip includes
serialisation, transport, the model call and deserialisation.

Request body:

```json
{
  "family": "cpu",
  "knob": 40000,
  "blob": 1024,
  "payload": 1200,
  "depth": 12,
  "workers": 6,
  "hist_mean_ms": 35.0,
  "hist_count": 20
}
```

Response:

```json
{"pred_ms": 38.4}
```
