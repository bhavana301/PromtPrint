"""PromptPrint API and local UI."""
import base64
import binascii
import hmac
import ipaddress
import json
import os
import time
import uuid
from threading import BoundedSemaphore
from contextlib import contextmanager
from functools import partial

import anyio
from typing import Literal
from urllib.parse import urlsplit

from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

import benchmark
import db
import gateway
import impact
import xray
from config import (BUDGET_WARN_AT, ORG_BUDGETS_G_CO2, CARBON_G_PER_KWH, MOCK, MODELS, PRICING, WATER_L_PER_KWH, WH_PER_1K_TOKENS)

app = FastAPI(title="PromptPrint", version="1.1")
ACCESS_TOKEN = os.getenv("PROMPTPRINT_ACCESS_TOKEN", "").strip()
MAX_BODY_BYTES = 2 * 1024 * 1024
MAX_IN_FLIGHT = int(os.getenv("PROMPTPRINT_MAX_IN_FLIGHT", "8"))
if MAX_IN_FLIGHT < 1:
    raise ValueError("PROMPTPRINT_MAX_IN_FLIGHT must be positive")
_IN_FLIGHT = BoundedSemaphore(MAX_IN_FLIGHT)
_INFERENCE_WORKERS = anyio.CapacityLimiter(MAX_IN_FLIGHT)


@contextmanager
def inference_slot():
    if not _IN_FLIGHT.acquire(blocking=False):
        raise HTTPException(503, "Inference capacity reached", headers={"Retry-After": "2"})
    try:
        yield
    finally:
        _IN_FLIGHT.release()


async def run_inference(fn, *args, **kwargs):
    # Admission happens before dispatch, so overload does not queue behind
    # inference in the shared worker pool used by health and stats handlers.
    with inference_slot():
        return await anyio.to_thread.run_sync(partial(fn, *args, **kwargs), limiter=_INFERENCE_WORKERS)


def browser_credentials(value):
    if not value.startswith("Basic "):
        return False
    try:
        decoded = base64.b64decode(value[6:], validate=True)
    except (ValueError, binascii.Error):
        return False
    return hmac.compare_digest(decoded, f"promptprint:{ACCESS_TOKEN}".encode())
ORG_PATTERN = r"^[a-zA-Z0-9][a-zA-Z0-9_.:% -]{0,63}$"


def is_loopback(value: str | None) -> bool:
    try:
        return ipaddress.ip_address(value).is_loopback
    except ValueError:
        return False


class ApiBoundary:
    """Allow a direct local demo or explicit bearer access to the single-user API."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request = Request(scope)
        host = request.headers.get("host", "")
        origin = request.headers.get("origin")
        try:
            hostname = urlsplit(f"//{host}").hostname
        except ValueError:
            hostname = None
        local = (request.client and is_loopback(request.client.host)
                 and (hostname == "localhost" or is_loopback(hostname))
                 and not any(name in request.headers for name in ("forwarded", "x-forwarded-for", "x-forwarded-host", "x-forwarded-proto")))
        same_origin = (origin is None or origin == f"{request.url.scheme}://{host}")
        browser_safe = same_origin and request.headers.get("sec-fetch-site") != "cross-site"
        if ACCESS_TOKEN:
            supplied = request.headers.get("authorization", "")
            bearer = hmac.compare_digest(supplied.encode(), f"Bearer {ACCESS_TOKEN}".encode())
            allowed = bearer or (browser_safe and browser_credentials(supplied))
        else:
            allowed = local and browser_safe

        async def private_send(message):
            if message["type"] == "http.response.start":
                message.setdefault("headers", []).append((b"cache-control", b"no-store"))
            await send(message)

        if not allowed:
            challenge = {"WWW-Authenticate": 'Basic realm="PromptPrint"'} if ACCESS_TOKEN else {}
            response = JSONResponse({"detail": "API access denied"}, status_code=401 if ACCESS_TOKEN else 403, headers=challenge)
            await response(scope, receive, private_send)
            return

        if request.method == "POST":
            body = bytearray()
            while True:
                message = await receive()
                if message["type"] == "http.disconnect":
                    return
                chunk = message.get("body", b"")
                if len(body) + len(chunk) > MAX_BODY_BYTES:
                    await JSONResponse({"detail": "Request body too large"}, status_code=413)(scope, receive, private_send)
                    return
                body.extend(chunk)
                if not message.get("more_body"):
                    break

            buffered = bytes(body)
            del body

            async def downstream_receive():
                nonlocal buffered
                if buffered is None:
                    return await receive()
                chunk, buffered = buffered, None
                return {"type": "http.request", "body": chunk, "more_body": False}
        else:
            downstream_receive = receive

        started = False

        async def tracked_send(message):
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await private_send(message)

        try:
            await self.app(scope, downstream_receive, tracked_send)
        except Exception:
            # The ASGI server logs exceptions that escape the app, including
            # provider exception details. Keep those out of request logs.
            if started:
                raise RuntimeError("Response failed") from None
            await JSONResponse({"detail": "Request failed"}, status_code=500)(scope, receive, private_send)


app.add_middleware(ApiBoundary)
STATIC = os.path.join(os.path.dirname(__file__), "static")


@app.get("/")
def index():
    return FileResponse(os.path.join(STATIC, "index.html"))


@app.get("/live")
def live():
    return FileResponse(os.path.join(STATIC, "live.html"))


@app.get("/healthz")
def health():
    return {"status": "ok", "mode": "mock" if MOCK else "live"}


@app.get("/readyz")
def ready():
    if not db.ready():
        return JSONResponse({"status": "unavailable"}, status_code=503)
    return {"status": "ready", "mode": "mock" if MOCK else "live"}


@app.get("/api/config")
def config():
    return {"mock": MOCK, "models": MODELS,
            "pricing": {t: PRICING.get(m) for t, m in MODELS.items()},
            "assumptions": {"wh_per_1k_tokens": WH_PER_1K_TOKENS, "water_l_per_kwh": WATER_L_PER_KWH,
                            "carbon_g_per_kwh": CARBON_G_PER_KWH}}


# ------------------------------------------------------------------ playground
class LogRow(BaseModel):
    prompt: str = Field(min_length=1, max_length=4096)
    model: str | None = Field(default=None, max_length=128)
    input_tokens: int | None = Field(default=None, ge=0, le=1_000_000)
    output_tokens: int | None = Field(default=None, ge=0, le=1_000_000)
    org: str | None = Field(default=None, max_length=64)


class UsageLog(BaseModel):
    rows: list[LogRow] = Field(max_length=5_000)


@app.post("/api/xray")
def analyse_log(body: UsageLog):
    return xray.analyse([row.model_dump(exclude_none=True) for row in body.rows])


@app.get("/api/xray/sample")
def sample_report():
    return xray.analyse(xray.sample_log())


class Ask(BaseModel):
    prompt: str = Field(min_length=1, max_length=4096)
    compare: bool = False
    use_cache: bool = True
    org: str = Field(default="demo", pattern=ORG_PATTERN)


@app.post("/api/ask")
async def ask(body: Ask):
    return await run_inference(_ask, body)


def _ask(body):
    msgs = [{"role": "user", "content": body.prompt}]
    if not body.compare:
        return {"promptprint": gateway.handle(msgs, org=body.org, use_cache=body.use_cache)}
    return {"baseline": gateway.baseline(msgs),
            "promptprint": gateway.handle(msgs, org=body.org, use_cache=body.use_cache)}


@app.get("/api/stats")
def stats(org: str | None = Query(default=None, pattern=ORG_PATTERN)):
    rows = db.fetch_requests(org)
    s = impact.summarize(rows)
    cum, cb, cp = [], 0.0, 0.0
    for i, r in enumerate(rows):
        cb += r["baseline_cost"]; cp += r["cost"] + r["overhead_cost"]
        cum.append({"i": i + 1, "baseline": cb, "promptprint": cp})
    recent_fields = ("id", "org", "source", "tier", "model", "cost", "overhead_cost",
                     "baseline_cost", "latency_ms", "escalated", "budget_capped")
    recent = [{k: r[k] for k in recent_fields} for r in reversed(rows[-25:])]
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
    return {"started": benchmark.start(), "state": benchmark.status()}


@app.get("/api/benchmark/status")
def bench_status():
    state = benchmark.status()
    return {"state": state, "latest": benchmark.latest() if not state["running"] else None}


# ------------------------------------------------------------------ OpenAI-compatible drop-in
@app.get("/v1/models")
def models():
    return {"object": "list", "data": [{"id": "promptprint-auto", "object": "model", "owned_by": "promptprint"}]}


class Message(BaseModel):
    role: Literal["system", "developer", "user", "assistant"]
    content: str = Field(min_length=1, max_length=4096)


class Completion(BaseModel):
    model: Literal["promptprint-auto"] = "promptprint-auto"
    messages: list[Message] = Field(min_length=1, max_length=32)
    user: str | None = Field(default=None, pattern=ORG_PATTERN)
    stream: bool = False


@app.post("/v1/chat/completions")
async def chat_completions(body: Completion, x_promptprint_org: str | None = Header(default=None, pattern=ORG_PATTERN)):
    msgs = [message.model_dump() for message in body.messages]
    if not any(message["role"] == "user" for message in msgs):
        raise HTTPException(422, "At least one user message is required")
    org = x_promptprint_org or body.user or "api"
    r = await run_inference(gateway.handle, msgs, org=org)
    cid = f"chatcmpl-pp-{uuid.uuid4().hex[:12]}"
    meta = {"route": "cache" if r["source"].startswith("cache") else r["tier"], "model": r["model"],
            "budget": r["budget"], "budget_capped": r["budget_capped"], "quality_passed": r["quality_passed"],
            "energy_wh": r["energy_wh"], "cost_usd": r["total_cost"], "baseline_cost_usd": r["baseline_cost"],
            "saved_pct": round(r["saved_pct"], 1), "reasons": r["reasons"]}
    meta["mock"] = MOCK
    if r.get("shadow_policy") is not None:
        meta["shadow_policy"] = r["shadow_policy"]
    pt = r["prompt_tokens"] if r["source"] == "model" else 0
    ct = r["completion_tokens"] if r["source"] == "model" else 0
    headers = {"X-PromptPrint-Route": meta["route"], "X-PromptPrint-Saved-Pct": str(meta["saved_pct"]),
               "X-PromptPrint-Budget": meta["budget"]}
    if body.stream:
        def gen():
            base = {"id": cid, "object": "chat.completion.chunk", "created": int(time.time()), "model": r["model"]}
            yield "data: " + json.dumps({**base, "choices": [{"index": 0, "delta": {"role": "assistant", "content": r["answer"]}, "finish_reason": None}]}) + "\n\n"
            yield "data: " + json.dumps({**base, "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}], "promptprint": meta}) + "\n\n"
            yield "data: [DONE]\n\n"
        return StreamingResponse(gen(), media_type="text/event-stream", headers=headers)
    return JSONResponse({
        "id": cid, "object": "chat.completion", "created": int(time.time()), "model": r["model"],
        "choices": [{"index": 0, "message": {"role": "assistant", "content": r["answer"]}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": pt, "completion_tokens": ct, "total_tokens": pt + ct},
        "promptprint": meta,
    }, headers=headers)


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    return JSONResponse({"detail": "Invalid request"}, status_code=422)
