# PromptPrint — Quality-Aware LLM Inference Gateway

A request to calculate 18% of 2,450 should not consume an inference budget. A distributed-systems design question should not be treated like a spelling correction. PromptPrint implements a self-hosted inference gateway that makes decisions between these extremes: when to execute locally, when to reuse a response, which model to invoke, and when a failed quality check warrants a more expensive attempt.

Built during the OpenAI Collective at NYU hackathon, December 2026.

**My part:** two-person team. I built the gateway, routing, cache and benchmark during the hackathon, and afterwards the calibrated and Pareto routing policies and the concurrent-serving work. Praneeth Kadem built the dashboard, X-Ray, budget and judge views. Details in [Contributions](#contributions).

**Try it:** [run locally without an API key](#run-without-a-provider-key) or [deploy with Docker](#deploy-the-gateway).

**Deterministic execution · Safety-gated caching · Adaptive model routing · Quality-aware escalation · Inference observability**

| Capability | Implementation |
| --- | --- |
| Zero-provider execution | Decimal arithmetic and supported deterministic text operations |
| Response reuse | Bounded in-memory exact cache and restricted semantic paraphrase matching |
| Model selection | Three-tier heuristic router, optional lightweight classifier |
| Quality control | Task-specific output checks and bounded escalation |
| API integration | OpenAI-shaped chat completions endpoint |
| Evaluation | Paired 46-prompt benchmark against an always-largest-model baseline |

## Architecture

```mermaid
flowchart TD
    A[Client request] --> B[Gateway access checks]
    B --> C{Supported deterministic operation?}
    C -->|Yes| D[Local execution]
    C -->|No| E{Eligible cache hit?}
    E -->|Yes| F[Reuse cached response]
    E -->|No| G[Select model tier]
    G --> H[Provider inference]
    H --> I{Task-specific quality check}
    I -->|Fail and higher tier allowed| J[Escalate]
    J --> H
    I -->|Pass or tier limit reached| K[Return response and quality status]
    D --> L[Usage and route accounting]
    F --> L
    K --> L
    L --> M[Dashboard and benchmark reports]
```

## Engineering decisions

- **Avoid unnecessary inference:** A supported single-purpose operation can bypass the provider entirely. Decimal arithmetic preserves small nonzero results and avoids binary floating-point artifacts.
- **Constrain semantic reuse:** Embedding similarity is not proof of equivalent meaning. Semantic reuse is restricted to approved capital-question paraphrases with identical subjects; other eligible requests use exact matching.
- **Account for unsuccessful work:** Failed generations and classifier or embedding costs are included in the applicable cost accounting. A final failed quality check remains visible instead of silently becoming a successful result.
- **Separate quality checks from proof of correctness:** JSON validity and other task-specific checks can identify some failures; they cannot establish semantic correctness for arbitrary answers.
- **Separate measurement from modeling:** Live provider token usage supports API-cost estimates. Energy, water and emissions are modeled using configurable assumptions, not direct physical measurements.

## Learning routing policies from outcomes

The [offline routing optimizer](docs/routing-policy.md) minimizes empirical cascade cost subject to a proxy-quality confidence threshold and minimum sample support. Paired per-tier observations enable held-out comparisons with heuristic routing and an always-full baseline. Under-supported routes abstain rather than forcing a downgrade.

### Request-level learned routing

The [calibrated routing experiment](docs/calibrated-routing.md) fits a regularized logistic model for each possible cascade start, estimates empirical reliability on separate calibration families, and chooses a cost/latency/energy-weighted recommendation only when confidence and support thresholds are met. Optional shadow mode exposes recommendations without changing execution or incurring extra provider calls.

```sh
cd backend
python calibrated_experiment.py --synthetic
PROMPTPRINT_MOCK=1 PROMPTPRINT_SHADOW_POLICY=data/calibrated-policy.json uvicorn main:app --host 127.0.0.1 --no-proxy-headers --no-access-log
```

The seeded 1,080-observation synthetic workload validates the policy mechanism; it does not measure provider quality or savings.

### Quality, cost and latency frontier

The [Pareto evaluation](docs/pareto-routing.md) compares candidate policies on a dedicated selection split, then evaluates the chosen policy on an untouched test split. A candidate must satisfy minimum quality confidence, a replay p95 ceiling and minimum learned coverage before it is eligible. If none qualifies, no learned policy is selected.

```sh
cd backend
python pareto_experiment.py --synthetic --quality .9 --p95-ms 650
```

## Concurrent serving benchmark

Admission is checked before dispatch to a dedicated inference worker limiter. Excess requests receive HTTP 503 with Retry-After rather than waiting behind model calls. The local mock load harness measures HTTP throughput, successful-response and rejection latency separately, checks accounting, and verifies recovery.

```sh
cd backend
python load_benchmark.py --capacity 4 --requests 48 --concurrency 1 4 16
```

See [benchmark methodology](docs/load-testing.md). The harness launches an isolated mock process and never calls a live provider.

## Deploy the gateway

Run the containerized service with persistent storage, authenticated browser and API access, readiness checks and bounded interactive inference concurrency.

```sh
export PROMPTPRINT_ACCESS_TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
export PROMPTPRINT_MOCK=1
docker compose up --build -d
```

Open http://localhost:8000 and sign in with username `promptprint` and your access token. For real inference, configure `OPENAI_API_KEY` and set `PROMPTPRINT_MOCK=0`. See the [deployment guide](docs/deployment.md).

## Run without a provider key

Use Python 3.10 or newer. From a clean checkout:

```sh
cd backend
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
PROMPTPRINT_MOCK=1 PROMPTPRINT_ACCESS_TOKEN= DB_PATH=./data/mock.db \
  uvicorn main:app --host 127.0.0.1 --port 8000 --no-proxy-headers --no-access-log
```

Open [the local dashboard](http://127.0.0.1:8000). Try `18% of 2,450` to see the deterministic route return `441` with zero provider calls. Try the same spelling prompt twice to exercise exact reuse. The local chat is at `/live`. The Impact tab shows request metrics, and X-Ray can analyze a built-in 300-row synthetic log. Charts and fonts use CDN assets.

For an HTTP smoke check:

```sh
curl --fail --silent http://127.0.0.1:8000/api/config
curl --fail --silent http://127.0.0.1:8000/api/ask \
  -H 'Content-Type: application/json' -d '{"prompt":"18% of 2,450"}'
```

Run the tests from `backend/` with `python -m unittest discover -s tests -v`. They force mock mode and use a temporary SQLite database.

## Request path

1. [Deterministic handlers](backend/zerollm.py) recognize supported single-purpose calculations and text transforms. Unsupported requests continue to the rest of the pipeline.
2. The [cache](backend/cache.py) checks eligible, context-free prompts for exact reuse. The embedding lookup is limited to supported capital-question paraphrases. Cache entries are bounded and held in process memory.
3. The [router](backend/router.py) selects nano, mini or full using heuristics, with an optional model classifier. The [gateway](backend/gateway.py) checks answer properties such as JSON validity and can escalate a failed check to a higher tier. These checks cover specific properties of the answer.
4. The [FastAPI service](backend/main.py) returns an answer and route metadata. SQLite stores request metrics. The OpenAI-shaped `/v1/chat/completions` endpoint supports bounded text messages. Its SSE option sends the completed response in SSE format.

## Evaluation and verified results

Run the Benchmark Lab in the UI or use the CLI from `backend/`:

```sh
PROMPTPRINT_MOCK=1 DB_PATH=./data/mock.db python benchmark.py
```

Both paths receive the same checked-in workload. Repeat cases follow the first pass to exercise cache reuse. Reports give completion and scoring counts and separate routine and hard cases. Text and JSON checks are task-specific proxies. Generated code is unscored and never executed. Open-ended prompts are unscored in mock mode. In live mode, valid judge responses rate a candidate relative to the baseline answer, which serves as the reference. The judge cost is separate. Estimated energy per validated answer uses paired scored cases and is undefined when no scored answer passes on that side.

**Verified in mock mode:** The full workload completed 46 prompts, with 30 scored, 16 unscored, and zero skipped. Mock answers, usage, and cost are simulated. This is a check of the workload and reporting paths. Live performance has yet to be verified.

In live mode the app estimates API cost from provider-reported token usage and configured prices. The result is an estimate of observable charges, with incomplete visibility into retries and provider billing. Energy, water, and CO₂ come from configurable per-tier assumptions in [config.py](backend/config.py). They are model outputs with no direct hardware or environmental measurements. The Impact tab uses a same-token full-tier counterfactual. The benchmark runs both paths for the fixture workload. The demo's estimated CO₂ threshold caps the allowed model tier for a group once reached.

For optional live use, set `OPENAI_API_KEY` locally. Review the model names, embedding support and prices in `backend/.env.example` and `backend/config.py`. Start the same server with `PROMPTPRINT_MOCK` unset and a fresh `DB_PATH`, such as `./data/live.db`. Provider compatibility and billing depend on the endpoint and models selected.

## Access and data

The default service accepts a direct loopback connection and requires a same-origin browser request when an Origin is present. Use the launch flags above to disable forwarding-header trust and request URL logging. Keep the default local demo off tunnels and reverse proxies.

Setting `PROMPTPRINT_ACCESS_TOKEN` protects all HTTP routes with bearer authentication for API clients or same-origin Basic authentication for the browser. All token holders share operator privileges. Interactive inference has bounded concurrency. The service is designed for single-operator deployments, not public multi-tenant hosting.

New SQLite log entries contain request metrics and caller-supplied group labels. Use nonpersonal labels. Prompt text and routing explanations are omitted from log rows and stats. Eligible responses and prompts can be retained temporarily in the in-memory cache. X-Ray uploads are processed within the request. In live mode the configured provider receives the prompts needed for inference. Benchmark files can contain responses to the checked-in workload. Use a fresh database for this release and handle legacy databases and backups as sensitive files. Reset deletes request and cache rows from the active database. It does not erase backups or benchmark reports.

## Contributions

Bhavana Peruri started the gateway, routing, cache, and benchmark. Praneeth Kadem contributed the dashboard, X-Ray, budget and judge workflows. See the commit history for individual changes.
