"""Measure the round-trip cost of obtaining a prediction over HTTP from the application process.

The application calls an inference endpoint synchronously; that call is pure overhead added to
every job it is meant to speed up. This script serves a trivial predictor over HTTP and measures
the client-observed latency, so the paper can report the overhead distribution instead of assuming
a number.

Loopback is the floor. Real deployments add WAN distance, which the paper models as an additive
delta sweep rather than pretending to measure it here.
"""

from __future__ import annotations

import json
import pathlib
import statistics
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = pathlib.Path(__file__).resolve().parents[1]
OUT = ROOT / "results"
OUT.mkdir(exist_ok=True)

N = 400
PAYLOAD_BYTES = [128, 512, 2048]


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length)
        features = json.loads(body or b"{}")

        # a real model does work here; the stub keeps it constant so the measurement isolates
        # transport and serialisation cost
        pred = 10.0 + float(features.get("knob_log", 0.0)) * 2.5

        time.sleep(0.001)  # 1 ms of nominal model compute
        out = json.dumps({"pred_ms": pred}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *args):  # silence
        return


def client(port: int, size: int) -> list[float]:
    url = f"http://127.0.0.1:{port}/predict"
    body = json.dumps({"knob_log": 9.0, "blob": size}).encode()
    samples = []
    for _ in range(N // len(PAYLOAD_BYTES)):
        req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
        t0 = time.perf_counter()
        with urllib.request.urlopen(req, timeout=10) as resp:
            resp.read()
        samples.append((time.perf_counter() - t0) * 1000)
    return samples


def main() -> None:
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    time.sleep(0.3)

    samples: list[float] = []
    for size in PAYLOAD_BYTES:
        samples += client(port, size)

    server.shutdown()

    samples.sort()
    q = statistics.quantiles(samples, n=100)
    result = {
        "n": len(samples),
        "mean_ms": statistics.mean(samples),
        "median_ms": statistics.median(samples),
        "p95_ms": q[94],
        "p99_ms": q[98],
        "min_ms": samples[0],
        "max_ms": samples[-1],
        "note": "loopback only; WAN latency modelled separately as an additive sweep",
    }
    with (OUT / "inference_overhead.json").open("w", encoding="utf-8") as fh:
        json.dump(result, fh, indent=2)
    with (OUT / "inference_samples.json").open("w", encoding="utf-8") as fh:
        json.dump(sorted(samples), fh)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
