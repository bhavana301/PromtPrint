# PromptPrint: the carbon meter for AI. Same answers, a fraction of the footprint.

PromptPrint reduces estimated energy use, cooling water and CO₂ by routing requests to the smallest capable model and reusing safe answers. It measures inference cost from token usage in live mode. Change one client setting to use the OpenAI-compatible gateway.

> **The greenest inference is the one you never run.** PromptPrint finds the minimum computation that still gives a correct answer, and proves it with a benchmark.

## How a request flows

```
prompt ─▶ 0. Zero-LLM ──── math, %, unit conversion, text transforms → answered by verified code (0 AI calls, $0)
        ─▶ 1. Safe cache ── exact + semantic reuse; entity guard ("France" ≠ "Germany"); never personal / time-sensitive / PII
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
| **Honest benchmark** | 46 prompts, "always the largest model" vs PromptPrint, all overhead counted (embeddings, retries, escalations). Results are split into **routine** requests and **hard** design problems (fixed up front), because hard problems should use the large model. |
| **One-line adoption** | OpenAI-compatible `/v1/chat/completions`, so you only change `base_url`. |
| **Team carbon budgets, X-Ray, live judge page** | Cap teams that exceed their CO₂ budget, audit an existing prompt log, and let judges try it from their phone. |

Cost is measured from real token usage × published prices. Energy, water and CO₂ are **estimates** (per-tier Wh/1k tokens anchored to Google's published ~0.24 Wh median text prompt, 2025). All assumptions are in `backend/config.py`.

Works with OpenAI (default: `gpt-5.4-nano / gpt-5.4-mini / gpt-5.4`) or any OpenAI-compatible endpoint (e.g. Gemini via `OPENAI_BASE_URL`; see `.env.example`).

## Run locally

Use Python 3.10+ from the PromptPrint project root.

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
PROMPTPRINT_MOCK=1 uvicorn main:app --port 8000
```

Open [the dashboard](http://localhost:8000). **MOCK MODE** runs without a key. Answers and token counts are simulated. Chart.js, QRCode.js and fonts load from CDNs.

For live mode, copy `.env.example` to `.env` in `backend/`, set `OPENAI_API_KEY`, and start with `uvicorn main:app --port 8000` with the mock override unset. Check the **LIVE** badge and the model names and prices in `config.py`. Use a fresh database when switching modes, for example `DB_PATH=./data/live.db uvicorn main:app --port 8000`, so mock answers and budgets stay out of live traffic.

## Hackathon demo

1. **X-Ray** → **X-Ray a sample company log**. Show which prompts needed Full, which could use smaller models and which were safe repeats. Upload a CSV to analyse your own log. The browser parses the file and sends rows to the gateway for local analysis. X-Ray neither generates answers nor writes to the request log.
2. **Integrate** → change the OpenAI client's `base_url` to `http://localhost:8000/v1`. Try `python demo_client.py` from the project root using the activated environment. In Playground, compare spelling and system design, then ask about France twice with different wording and switch to Germany.
3. **Impact** → start with an empty demo log for the full green → amber → red progression. **Reset demo data** clears the entire request log and cache. In a second terminal, from the project root, run `backend/.venv/bin/python backend/demo_traffic.py` or from `backend/` run `.venv/bin/python demo_traffic.py`. Watch the 40 requests arrive. At 80% a team gets a warning. At 100% subsequent requests can use at most Mini, including retries. Look for red **budget cap** pills on affected requests.
4. **Judges** → use the tunnel instructions below. Scan the QR code and send a prompt. Look for the judge's name in Recent requests, refreshed every 1.2 seconds.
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
| `benchmark.py` + `prompts.json` | Conventional (always-largest, no cache) vs PromptPrint. Quality via exact checks, unit tests (code), and a judge model (open-ended). |
| `main.py` | UI, `/api/*`, and `/v1/chat/completions` (OpenAI-compatible, supports `stream`). |

## Reading the numbers

- **Energy, water and CO₂ are estimates**: per-tier Wh/1k tokens anchored to Google's published ~0.24 Wh median text prompt (2025), 1.1 L/kWh water, 370 gCO₂/kWh. Real values depend on hardware, region and cooling. **Live cost is measured** from token usage × configured pricing.
- The live dashboard compares against “the same tokens on the largest model”. The Benchmark Lab runs both systems for real.
- The judge model scores open-ended answers relative to the large model's answer. Its cost is reported, not hidden.
- Code-test scoring runs model-written code locally in a subprocess with a 10s timeout. Fine for a hackathon, not for production.

## Judges on phones

A phone's localhost points to the phone. Start the server, then run
`cloudflared tunnel --url http://localhost:8000` or `ngrok http 8000`.
Open `http://localhost:8000/?public=https://<tunnel-url>` with the actual public hostname.
Select **Impact**. The QR code opens the public `/live` page. Names and prompts appear in Recent requests.
The tunnel exposes the demo server, including its log and reset endpoint. Use demo data and close the tunnel after judging.
