"""Serve the trained predictor over HTTP so its cost can be measured.

Kept to the standard library so the endpoint has no framework overhead of its own. `--delay-ms`
emulates the compute time of a remote service; the client-observed round trip then covers
serialisation, transport, the handler and deserialisation.
"""

from __future__ import annotations

import argparse
import json
import pickle
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np

STATE: dict = {}


def vector(payload: dict) -> np.ndarray:
    meta = STATE["meta"]
    families = STATE["families"]
    fam = payload.get("family", "cpu")
    hist = payload.get("hist_mean_ms")
    if hist is None or (isinstance(hist, float) and np.isnan(hist)):
        hist = meta["family_medians"].get(fam, meta["global_median"])
    row = [
        float(np.log1p(payload.get("knob", 1))),
        float(payload.get("blob", 0)),
        float(payload.get("payload", 0)),
        float(payload.get("depth", 0)),
        float(payload.get("workers", 1)),
        float(hist),
        float(payload.get("hist_count", 0)),
    ] + [1.0 if fam == f else 0.0 for f in families]
    return np.array([row], dtype=float)


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):  # noqa: N802
        if self.path != "/predict":
            self.send_error(404)
            return
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length)
        try:
            payload = json.loads(body or b"{}")
            pred = float(STATE["model"].predict(vector(payload))[0])
        except Exception as exc:  # noqa: BLE001
            self.send_error(400, str(exc))
            return
        if STATE["delay_ms"]:
            time.sleep(STATE["delay_ms"] / 1000.0)
        out = json.dumps({"pred_ms": round(pred, 3)}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def do_GET(self):  # noqa: N802
        if self.path == "/health":
            out = b'{"ok":true}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)
            return
        self.send_error(404)

    def log_message(self, *args):
        return


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="model.pkl")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8100)
    ap.add_argument("--delay-ms", type=float, default=0.0)
    args = ap.parse_args()

    with open(args.model, "rb") as fh:
        bundle = pickle.load(fh)
    STATE.update(bundle)
    STATE["delay_ms"] = args.delay_ms

    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"serving on http://{args.host}:{args.port}/predict (delay {args.delay_ms} ms)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.shutdown()


if __name__ == "__main__":
    main()
