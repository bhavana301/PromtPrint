# PromptPrint · an inference-routing and footprint demo

PromptPrint reduces estimated energy use, cooling water and CO₂ by routing requests to the smallest capable model and reusing eligible answers. It measures inference cost from token usage in live mode. Change one client setting to use the OpenAI-compatible gateway.

> **The greenest inference is the one you never run.** PromptPrint finds the minimum computation that still gives a correct answer, and compares strategies on a checked-in benchmark.

## How a request flows

```
prompt ─▶ 0. Zero-LLM ──── math, %, unit conversion, text transforms → answered by verified code (0 AI calls, $0)
        ─▶ 1. Safe cache ── exact + semantic reuse; entity guard ("France" ≠ "Germany"); heuristic filters for personal or time-sensitive requests
        ─▶ 2. Router ────── explainable local rules → nano / mini / full (never a big model to decide)
        ─▶ 3. Generate ──── smallest capable model
        ─▶ 4. Verify ────── JSON valid? requested function present? code parses? cut off? unsure? → escalate one tier
        ─▶ 5. Account ───── real token cost + labelled energy / water / CO₂ estimates, per team carbon budget
```

## What makes it different

| | |
|---|---|
| **Zero-LLM execution** | Many "AI" requests don't need AI. Arithmetic, percentages, conversions and text transforms are solved by deterministic code and checked, e.g. `18% of 2,450 → 18 / 100 × 2,450 = 441`. |
| **Energy per Validated Answer (EVA)** | Energy only counts as saved if the answer is still right: total energy ÷ answers that pass quality checks. |
| **Quality-aware escalation** | Small models are checked, not trusted. Failures move up a tier, and the failed attempt's cost is counted. |
| **Honest benchmark** | 46 prompts, "always the largest model" vs PromptPrint, reports observed token charges and estimates, including recorded embedding and escalation overhead. Results are split into **routine** requests and **hard** design problems (fixed up front), because hard problems should use the large model. |
| **One-line adoption** | OpenAI-compatible `/v1/chat/completions`, so you only change `base_url`. |
| **Team carbon budgets, X-Ray, local chat** | Cap the model tier after an estimated CO₂ threshold, audit an existing prompt log, and try the local chat interface. |

Cost is measured from real token usage × published prices. Energy, water and CO₂ are **estimates** (per-tier Wh/1k tokens anchored to Google's published ~0.24 Wh median text prompt, 2025). All assumptions are in `backend/config.py`.

Works with OpenAI (default: `gpt-5-nano / gpt-5-mini / gpt-5`) or any OpenAI-compatible endpoint (e.g. Gemini via `OPENAI_BASE_URL`; see `.env.example`).

## Run locally

Use Python 3.10+ from the PromptPrint project root.

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
PROMPTPRINT_MOCK=1 uvicorn main:app --host 127.0.0.1 --port 8000 --no-proxy-headers
```

Open [the dashboard](http://localhost:8000). **MOCK MODE** runs without a key. Answers and token counts are simulated. Chart.js and fonts load from CDNs.

For live mode, copy `.env.example` to `.env` in `backend/`, set `OPENAI_API_KEY`, and start with `uvicorn main:app --host 127.0.0.1 --port 8000 --no-proxy-headers` with the mock override unset. Check the **LIVE** badge and the model names and prices in `config.py`. Use a fresh database when switching modes, for example `DB_PATH=./data/live.db uvicorn main:app --host 127.0.0.1 --port 8000 --no-proxy-headers`, so mock answers and budgets stay out of live traffic.

## Hackathon demo

1. **X-Ray** → **X-Ray a sample company log**. Show which prompts needed Full, which could use smaller models and which were safe repeats. Upload a CSV to analyse your own log. The browser parses the file and sends rows to the gateway for local analysis. X-Ray neither generates answers nor writes to the request log.
2. **Integrate** → change the OpenAI client's `base_url` to `http://localhost:8000/v1`. Try `python demo_client.py` from the project root using the activated environment. In Playground, compare spelling and system design, then ask about France twice with different wording and switch to Germany.
3. **Impact** → start with an empty demo log for the full green → amber → red progression. **Reset demo data** clears the entire request log and cache. In a second terminal, from the project root, run `backend/.venv/bin/python backend/demo_traffic.py` or from `backend/` run `.venv/bin/python demo_traffic.py`. Watch the 40 requests arrive. At 80% a team gets a warning. At 100% subsequent requests can use at most Mini, including retries. Look for red **budget cap** pills on affected requests.
4. **Local chat** → open `/live` on the same computer. Recent requests shows route and cost metrics.
5. **Benchmark Lab** → run both paths and read the estimated energy reduction, measured live cost reduction, generations avoided and quality retained. Use a completed live run for the pitch. Mock results are rehearsal data.

## Log and budget details

`GET /api/xray/sample` analyses a deterministic 300-row log. `POST /api/xray` accepts `{"rows":[{"prompt":"Correct the spelling: accomodation","model":"gpt-5"}]}`. CSV headers use the same fields. Only `prompt` is required. Missing `model` defaults to Full, `input_tokens` to character count divided by four rounded down, and `output_tokens` to 250. Repeats must pass cache safety checks within the same `org`. For logs above 2,000 rows, X-Ray samples 2,000 routes and scales footprint totals. The mix and top offenders reflect the sample. Projected savings assume the same tokens on the smaller route and zero generation for a safe repeat.

The gateway reads `X-PromptPrint-Org`. Engineering has 0.10 g estimated CO₂, marketing and support each have 0.05 g. Budgets accumulate over the request log. Other names, including `demo` and `live:` guests, have no cap. The response header `X-PromptPrint-Budget` and `promptprint.budget` show the pre-request state (`none`, `ok`, `warn`, `over`). Streaming includes metadata in the final JSON chunk. `/api/stats` includes request counts, estimated emissions and capped counts per org.

## How it works

```
request → cache safety → exact cache → semantic cache (embeddings + entity check)
        → router (local rules, explainable) → generate on nano/mini/full
        → quality check (JSON valid? code present? cut off? unsure?) → escalate one tier if failed
        → store safe answers → log energy/water/CO₂ estimates + token cost
```

| File | What it does |
|---|---|
| `router.py` | Scores prompts with local rules → nano / mini / full, with human-readable reasons. Never calls a big model to decide. |
| `cache.py` | Exact + semantic cache. Refuses personal, time-sensitive, PII, multi-turn prompts. Semantic hits must share entities/numbers (France ≠ Germany). Namespaced per org. |
| `quality.py` | Deterministic answer checks that trigger escalation. |
| `gateway.py` | The pipeline. Counts routing, embedding and failed-attempt cost as overhead. |
| `impact.py` / `config.py` | Pricing, energy/water/carbon assumptions (all editable). |
| `benchmark.py` + `prompts.json` | Conventional (always-largest, no cache) vs PromptPrint. Quality via exact checks, JSON checks and a comparative judge in live mode. |
| `main.py` | UI, `/api/*`, and `/v1/chat/completions` (OpenAI-compatible, supports `stream`). |

## Reading the numbers

- **Energy, water and CO₂ are estimates**: per-tier Wh/1k tokens anchored to Google's published ~0.24 Wh median text prompt (2025), 1.1 L/kWh water, 370 gCO₂/kWh. Real values depend on hardware, region and cooling. **Live cost is measured** from token usage × configured pricing.
- The live dashboard compares against “the same tokens on the largest model”. The Benchmark Lab runs both systems for real.
- The judge model scores open-ended answers relative to the large model's answer. Its cost is reported, not hidden.
- Generated code is unscored. Mock runs also leave open-ended prompts unscored. Quality and energy per validated answer use paired scored cases and show an unavailable value when the relevant denominator is zero. A mock run validates plumbing; and reports simulated usage and cost.

## API access and local data

The default API accepts requests from a direct loopback connection addressed to localhost or a loopback IP. Browser requests with an Origin must come from the same origin. Run Uvicorn without proxy-header trust as shown above and keep the demo off public tunnels and reverse proxies.

Setting `PROMPTPRINT_ACCESS_TOKEN` requires the same `Authorization: Bearer <token>` header on every API request, including reset, stats, benchmark, and inference. Set a strong token separate from any provider credential. This mode is for trusted API clients and requires TLS if used remotely. The bundled browser UI is for the direct local demo. Org labels group demo data and budgets. Token holders share operator privileges. This service has no tenant isolation, rate limits, or multi-worker administration guarantees.

New request log entries retain organization labels and aggregate metrics. Use nonpersonal labels. Raw prompt text and routing explanations are excluded from logs and stats. Eligible response cache entries are held in bounded process memory and cleared on restart or reset. Semantic reuse is limited to supported capital-question paraphrases. X-Ray uploads are analyzed in the request, and benchmark reports can contain model responses to checked-in prompts. Treat legacy databases, backups, and benchmark files as sensitive, and start this version with a fresh database. Reset clears request logs and both current and legacy database caches. Old backups and separate benchmark files require separate handling.

The completion endpoint supports bounded text messages. Its SSE option delivers the completed answer in SSE format. The token budget cap changes eligible model tiers and does not prevent all subsequent usage.

### Regression tests

From `backend/`, run `python -m unittest discover -s tests -v`. The tests use a temporary mock database and exercise the HTTP API via FastAPI's test client.

### Contributions

Bhavana Peruri started the gateway, routing, cache, and benchmark. Praneeth Kadem contributed the dashboard, X-Ray, budget and judge workflows. See the commit history for individual changes.
