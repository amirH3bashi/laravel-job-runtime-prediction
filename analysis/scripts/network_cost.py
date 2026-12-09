"""Measure what a prediction call costs on this machine and across the public network.

Two numbers matter for an "external service" claim:
  loopback  - HTTP to an inference endpoint on the same host (serialisation + transport + compute)
  wide-area - HTTPS handshake-free GET to public endpoints, i.e. the network floor a remote
              service would add on top of its compute time

The paper reports both and composes them explicitly instead of pretending loopback is the internet.
"""

from __future__ import annotations

import json
import pathlib
import socket
import ssl
import statistics
import time
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[1]
RES = ROOT / "results"

WAN_TARGETS = [
    "https://api.github.com/zen",
    "https://www.google.com/generate_204",
    "https://1.1.1.1/dns-query?name=example.com&type=A",
    "https://example.com/",
]

N_WAN = 30
CTX = ssl.create_default_context()
CTX.check_hostname = False
CTX.verify_mode = ssl.CERT_NONE


def timed(url: str) -> float:
    req = urllib.request.Request(url, headers={"User-Agent": "runtime-prediction-study"})
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=10, context=CTX) as r:
            r.read(2048)
    except Exception:  # noqa: BLE001
        pass
    return (time.perf_counter() - t0) * 1000


def stats(xs: list[float]) -> dict:
    xs = sorted(xs)
    return {
        "n": len(xs),
        "median_ms": round(statistics.median(xs), 2),
        "p95_ms": round(xs[int(0.95 * (len(xs) - 1))], 2),
        "p99_ms": round(xs[int(0.99 * (len(xs) - 1))], 2),
        "min_ms": round(xs[0], 2),
        "max_ms": round(xs[-1], 2),
        "mean_ms": round(statistics.mean(xs), 2),
    }


def timed_keepalive(host_url: str, n: int = 20) -> list[float]:
    """Per-request cost on a warm TLS connection: no DNS, TCP or handshake per sample."""
    import http.client

    host = host_url.split("/")[2]
    path = "/" + "/".join(host_url.split("/")[3:])
    conn = http.client.HTTPSConnection(host, timeout=10, context=CTX)
    conn.request("GET", path, headers={"User-Agent": "runtime-prediction-study"})
    conn.getresponse().read(512)  # warm-up
    xs = []
    for _ in range(n):
        t0 = time.perf_counter()
        try:
            conn.request("GET", path, headers={"User-Agent": "runtime-prediction-study"})
            conn.getresponse().read(2048)
        except Exception:  # noqa: BLE001
            conn = http.client.HTTPSConnection(host, timeout=10, context=CTX)
        xs.append((time.perf_counter() - t0) * 1000)
    conn.close()
    return xs


def main() -> None:
    loop_path = RES / "inference_samples.json"
    loop_samples = json.loads(loop_path.read_text(encoding="utf-8")) if loop_path.exists() else []

    wan: dict[str, list[float]] = {}
    for url in WAN_TARGETS:
        host = urllib.parse.urlparse(url).hostname if False else url.split("/")[2]
        samples = [timed(url) for _ in range(N_WAN)]
        wan[host] = samples

    all_wan = [x for v in wan.values() for x in v]
    per_target = {k: stats(v) for k, v in wan.items()}

    warm: dict[str, list[float]] = {}
    for url in WAN_TARGETS:
        host = url.split("/")[2]
        warm[host] = timed_keepalive(url)
    all_warm = [x for v in warm.values() for x in v]

    out = {
        "loopback": stats(loop_samples) if loop_samples else None,
        "wide_area_per_target": per_target,
        "wide_area_pooled": stats(all_wan),
        "wide_area_keepalive_pooled": stats(all_warm),
        "wide_area_keepalive_per_target": {k: stats(v) for k, v in warm.items()},
        "note": "cold numbers include DNS, TCP and TLS setup per request; keep-alive numbers reuse "
                "a warm connection and are the fairer network floor",
    }
    (RES / "network_cost.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    (RES / "network_samples.json").write_text(json.dumps(all_wan), encoding="utf-8")
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
