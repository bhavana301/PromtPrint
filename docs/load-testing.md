# Concurrent serving and backpressure

Both interactive inference endpoints acquire a nonblocking admission slot before dispatch to a dedicated AnyIO worker limiter. Over-capacity requests receive HTTP 503 and Retry-After: 2; the worker pool used for ordinary health and stats endpoints is separate. Slots are released on success or worker failure. This is a single-process interactive admission limit, not a distributed quota; background benchmark work is not governed by it.

Run from backend after installing requirements:

    python load_benchmark.py --capacity 4 --requests 48 --concurrency 1 4 16

The harness launches a fresh loopback Uvicorn process with explicit mock mode, random authentication and a temporary SQLite database. Each closed-loop profile uses a bounded client thread pool with an initial synchronized burst. It runs deterministic arithmetic, warmed exact-cache requests and unique model prompts; successful results are validated for content or route/usage as appropriate. The mock provider has tier-dependent artificial delays.

Reports separate successful-response p50/p95/p99 from valid overload-rejection latency. Requests/sec counts all attempts; successful requests/sec excludes rejections. No retries are performed. The harness checks no overload at or below the configured capacity, observes overload for saturated model profiles, checks recovery after the load, and reconciles persisted request counts including warm-up and recovery. CI runs a smaller profile and saves the JSON report. Regression tests exercise rejection and health while inference is occupied, and release after failure.

These are client-observed HTTP measurements for one mock process on the host running the experiment. They include network stack, routing, artificial provider delay and SQLite work, but not live model service performance or production traffic patterns. Closed-loop load does not model an independent arrival process; quick rejection can inflate attempts/sec, so compare successful throughput and latency separately. The benchmark does not establish a production SLA or assess multi-process or tenant isolation.
