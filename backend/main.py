"""PromptPrint API + UI.  Run:  uvicorn main:app --reload --port 8000  → http://localhost:8000"""
import json
import os
import threading
import time
import uuid

from fastapi import FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

import benchmark
import db
import gateway
import impact
import xray
from config import (BUDGET_WARN_AT, ORG_BUDGETS_G_CO2, CARBON_G_PER_KWH, MOCK, MODELS, PRICING, WATER_L_PER_KWH, WH_PER_1K_TOKENS)

app = FastAPI(title="PromptPrint", version="1.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
STATIC = os.path.join(os.path.dirname(__file__), "static")
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/")
def index():
    return FileResponse(os.path.join(STATIC, "index.html"))


@app.get("/live")
def live():
    return FileResponse(os.path.join(STATIC, "live.html"))


@app.get("/api/config")
def config():
    return {"mock": MOCK, "models": MODELS,
            "pricing": {t: PRICING.get(m) for t, m in MODELS.items()},
            "assumptions": {"wh_per_1k_tokens": WH_PER_1K_TOKENS, "water_l_per_kwh": WATER_L_PER_KWH,
                            "carbon_g_per_kwh": CARBON_G_PER_KWH}}


# ------------------------------------------------------------------ playground
class LogRow(BaseModel):
    prompt: str = Field(min_length=1)
    model: str | None = None
    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)
    org: str | None = None


class UsageLog(BaseModel):
    rows: list[LogRow]


@app.post("/api/xray")
def analyse_log(body: UsageLog):
    return xray.analyse([row.model_dump(exclude_none=True) for row in body.rows])


@app.get("/api/xray/sample")
def sample_report():
    return xray.analyse(xray.sample_log())


class Ask(BaseModel):
    prompt: str
    compare: bool = False
    use_cache: bool = True
    org: str = "demo"


@app.post("/api/ask")
def ask(body: Ask):
    msgs = [{"role": "user", "content": body.prompt}]
    if not body.compare:
        return {"promptprint": gateway.handle(msgs, org=body.org, use_cache=body.use_cache)}
    out = {}
    def run_base():
        out["baseline"] = gateway.baseline(msgs)
    th = threading.Thread(target=run_base)
    th.start()
    out["promptprint"] = gateway.handle(msgs, org=body.org, use_cache=body.use_cache)
    th.join()
    return out


@app.get("/api/stats")
def stats(org: str | None = None):
    rows = db.fetch_requests(org)
    s = impact.summarize(rows)
    cum, cb, cp = [], 0.0, 0.0
    for i, r in enumerate(rows):
        cb += r["baseline_cost"]; cp += r["cost"] + r["overhead_cost"]
        cum.append({"i": i + 1, "baseline": cb, "promptprint": cp})
    recent = [{k: r[k] for k in ("id", "org", "prompt", "source", "tier", "model", "cost", "overhead_cost",
                                 "baseline_cost", "latency_ms", "escalated", "budget_capped")} | {"reasons": json.loads(r["reasons"])}
              for r in rows[-25:]][::-1]
    teams = {name: [] for name in ORG_BUDGETS_G_CO2 if org is None or name == org}
    for row in rows:
        teams.setdefault(row["org"], []).append(row)
    orgs = [{"org": name, "requests": len(log),
             "spent_co2_g": impact.carbon_g(sum(r["energy_wh"] for r in log)),
             "budget_g": ORG_BUDGETS_G_CO2.get(name),
             "capped_count": sum(r["budget_capped"] for r in log)}
            for name, log in teams.items()]
    return {"summary": s, "cumulative": cum[-400:], "recent": recent, "orgs": orgs,
            "budget_warn_at": BUDGET_WARN_AT}


@app.post("/api/reset")
def reset():
    db.reset()
    return {"ok": True}


# ------------------------------------------------------------------ benchmark
@app.post("/api/benchmark/run")
def bench_run():
    if benchmark.STATE["running"]:
        return {"started": False, "state": benchmark.STATE}
    threading.Thread(target=benchmark.run, daemon=True).start()
    time.sleep(0.2)
    return {"started": True, "state": benchmark.STATE}


@app.get("/api/benchmark/status")
def bench_status():
    return {"state": benchmark.STATE, "latest": benchmark.latest() if not benchmark.STATE["running"] else None}


# ------------------------------------------------------------------ OpenAI-compatible drop-in
@app.get("/v1/models")
def models():
    return {"object": "list", "data": [{"id": "promptprint-auto", "object": "model", "owned_by": "promptprint"}]}


@app.post("/v1/chat/completions")
def chat_completions(body: dict, x_promptprint_org: str | None = Header(default=None)):
    msgs = body.get("messages")
    if not msgs:
        raise HTTPException(400, "messages required")
    org = x_promptprint_org or body.get("user") or "api"
    r = gateway.handle(msgs, org=org)
    cid = f"chatcmpl-pp-{uuid.uuid4().hex[:12]}"
    meta = {"route": "cache" if r["source"].startswith("cache") else r["tier"], "model": r["model"],
            "budget": r["budget"], "budget_capped": r["budget_capped"],
            "energy_wh": r["energy_wh"], "cost_usd": r["total_cost"], "baseline_cost_usd": r["baseline_cost"],
            "saved_pct": round(r["saved_pct"], 1), "reasons": r["reasons"]}
    headers = {"X-PromptPrint-Route": meta["route"], "X-PromptPrint-Saved-Pct": str(meta["saved_pct"]),
               "X-PromptPrint-Budget": meta["budget"]}
    if body.get("stream"):
        def gen():
            base = {"id": cid, "object": "chat.completion.chunk", "created": int(time.time()), "model": r["model"]}
            yield "data: " + json.dumps({**base, "choices": [{"index": 0, "delta": {"role": "assistant", "content": r["answer"]}, "finish_reason": None}]}) + "\n\n"
            yield "data: " + json.dumps({**base, "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}], "promptprint": meta}) + "\n\n"
            yield "data: [DONE]\n\n"
        return StreamingResponse(gen(), media_type="text/event-stream", headers=headers)
    return JSONResponse({
        "id": cid, "object": "chat.completion", "created": int(time.time()), "model": r["model"],
        "choices": [{"index": 0, "message": {"role": "assistant", "content": r["answer"]}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": r["prompt_tokens"], "completion_tokens": r["completion_tokens"],
                  "total_tokens": r["prompt_tokens"] + r["completion_tokens"]},
        "promptprint": meta,
    }, headers=headers)


@app.exception_handler(Exception)
async def show_error(request, exc):
    return JSONResponse({"error": f"{type(exc).__name__}: {exc}"}, status_code=500)
