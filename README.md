# PromptPrint — intelligence without the unnecessary footprint

A drop-in, OpenAI-compatible gateway that gives every prompt the smallest model that can answer it well,
reuses safe answers, checks quality, escalates when needed, and measures what it saved.
(SDG 12 Responsible Consumption · SDG 13 Climate Action)

## Run it (5 minutes)

```bash
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # paste your OPENAI_API_KEY (no key = mock mode, UI still works)
uvicorn main:app --reload --port 8000
```
Open **http://localhost:8000**. The badge top-left says LIVE or MOCK MODE.

**First thing with a real key:** go to Benchmark Lab → *Run benchmark* (43 prompts, ~2–4 min, well under $1).
That gives you real numbers for the pitch. Run it again before judging if you change the router.

If a model name isn't available to your key, change `MODEL_*` in `.env` and add its price in `config.py → PRICING`.

## How it works

```
request → cache safety → exact cache → semantic cache (embeddings + entity check)
        → router (local rules, explainable) → generate on nano/mini/full
        → quality check (JSON valid? code present? cut off? unsure?) → escalate one tier if failed
        → store safe answers → log cost (real tokens) + energy/water/CO₂ (labelled estimates)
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

## 3-hour plan

| Time | Do this |
|---|---|
| 0:00–0:20 | Run locally with your key. Click every demo chip. Run the benchmark once. |
| 0:20–1:30 | Make it yours: tune router rules on prompts that route badly (Benchmark Lab → “Every prompt” table shows them). Add 5–10 prompts to `prompts.json` from your own domain. |
| 1:30–2:15 | One stretch feature max: `USE_LLM_CLASSIFIER=true`, or a per-org view, or deploy (Render: build `pip install -r backend/requirements.txt`, start `cd backend && uvicorn main:app --host 0.0.0.0 --port $PORT`). |
| 2:15–2:35 | Final benchmark run. Screenshot results. Put the real headline sentence in your slide. |
| 2:35–3:00 | Rehearse the demo twice. Record a backup screen video. Submit. |

Team split (if 2–4 people): router + benchmark · UI polish · pitch + slides + backup video · deploy/testing.

## Demo script (≈2 min, use the chips in order)

1. **“Correct the spelling: accomodation”** → NANO, reasons shown, ~95% cheaper.
2. **Rate-limiter design prompt** → FULL. “We don't starve hard problems.”
3. **“What is the capital of France?”**, then **“Tell me France's capital city.”** → CACHE, 0 generations.
4. **“What is the capital of Germany?”** → *not* served from cache. “Similar wording, different entity, so we refuse to reuse. A wrong cached answer is worse than no savings.”
5. Tick **Compare with always-largest model** on any prompt → same answer, side by side, fraction of the cost.
6. **Benchmark Lab** → the measured headline. **Impact** → slide the scale bar to 10M requests/month.
7. **Integrate** → “Adopting it is one line: change `base_url`.” Optionally run `python demo_client.py`.

## 30-second pitch

> Most AI apps send every request, even “fix this typo”, to their biggest model. That burns money, energy and water for nothing.
> PromptPrint is a drop-in gateway: it reuses safe answers, routes each prompt to the smallest model that can do it,
> verifies the answer and escalates when it can't. On our 43-prompt benchmark it cut cost by **X%** and avoided **Y** generations
> while keeping **Z%** of answer quality, with all routing overhead counted. Adopting it is one line of code.

Fill X/Y/Z from your own benchmark run. Never present mock-mode numbers as results.

## Honesty notes (say these before judges ask)

- **Cost is measured** from real token usage × published prices. **Energy, water and CO₂ are estimates**: per-tier Wh/1k tokens anchored to Google's published ~0.24 Wh median text prompt (2025), 1.1 L/kWh water, 370 gCO₂/kWh. Real values depend on hardware, region and cooling.
- The live dashboard compares against “the same tokens on the largest model”. The Benchmark Lab runs both systems for real.
- The judge model scores open-ended answers relative to the large model's answer. Its cost is reported, not hidden.
- Code-test scoring runs model-written code locally in a subprocess with a 10s timeout. Fine for a hackathon, not for production.

## Judges on phones

A phone's localhost points to the phone. Start the server, then run
`cloudflared tunnel --url http://localhost:8000` or `ngrok http 8000`.
Open `http://localhost:8000/?public=https://<tunnel-url>` with the actual public hostname.
Select **Impact**. The QR code opens the public `/live` page. Names and prompts appear in Recent requests.
The tunnel exposes the demo server, including its log and reset endpoint. Use demo data and close the tunnel after judging.
