"""The PromptPrint pipeline: zero-LLM → cache → route → generate → verify → (escalate) → store → account."""
import time

import cache
import db
import impact
import llm
import quality
import zerollm
from shadow_policy import shadow
from config import BUDGET_MAX_TIER, BUDGET_WARN_AT, ORG_BUDGETS_G_CO2, TIERS
from router import route

NEXT_TIER = {"nano": "mini", "mini": "full", "full": None}


def budget_state(org):
    budget = ORG_BUDGETS_G_CO2.get(org)
    if budget is None:
        return "none"
    spent = db.spent_co2_g(org)
    if spent >= budget:
        return "over"
    return "warn" if spent >= budget * BUDGET_WARN_AT else "ok"


def _last_user(messages):
    for m in reversed(messages):
        if m.get("role") == "user":
            c = m.get("content")
            if isinstance(c, list):  # OpenAI content parts
                return " ".join(p.get("text", "") for p in c if isinstance(p, dict))
            return c or ""
    return ""


def handle(messages: list[dict], org: str = "demo", use_cache: bool = True, log: bool = True) -> dict:
    t0 = time.time()
    prompt = _last_user(messages)
    trace, overhead = [], 0.0
    namespace = org
    budget = budget_state(org)

    # 0. Zero-LLM: can plain code answer this exactly? Then no model runs at all. ------------
    z = zerollm.solve(prompt) if cache.single_user_prompt(messages) else None
    if z:
        trace.append({"step": "Zero-LLM", "detail": f"{z['kind']} detected: {z['detail']}", "ok": True})
        trace.append({"step": "Executed locally", "detail": "deterministic code, no AI model called", "ok": True})
        trace.append({"step": "Verified", "detail": z["check"], "ok": True})
        return _finish_zero(org, budget, z, trace, t0, log, prompt_length=len(prompt))

    # 1. Cache -------------------------------------------------------------------------
    vec = None
    ok_cache, why = cache.cacheable(prompt, messages) if use_cache else (False, "cache disabled")
    trace.append({"step": "Cache safety", "detail": why, "ok": ok_cache})
    if ok_cache:
        hit = cache.lookup_exact(namespace, prompt)
        if hit:
            trace.append({"step": "Exact cache", "detail": "identical question answered before", "ok": True})
            return _finish(org, budget, "cache_exact", hit, None, [], 0.0, trace, t0, log)
        if cache.paraphrase_subject(prompt):
            vec, etoks = llm.embed(prompt)
            overhead += impact.embed_cost(etoks)
            hit, sim, rejected = cache.lookup_semantic(namespace, prompt, vec)
            if hit:
                trace.append({"step": "Semantic cache", "detail": f"Approved paraphrase (similarity {sim:.2f})", "ok": True})
                return _finish(org, budget, "cache_semantic", hit, None, [], overhead, trace, t0, log, similarity=sim)
            trace.append({"step": "Semantic cache", "detail": rejected or f"no close match (best {sim:.2f})", "ok": False})

    # 2. Route ---------------------------------------------------------------------------
    r = route(prompt, messages)
    capped = False
    limit = BUDGET_MAX_TIER if budget == "over" else "full"
    if TIERS.index(r["tier"]) > TIERS.index(limit):
        r["tier"] = limit
        capped = True
    if budget == "over":
        r["reasons"].append(f"! over carbon budget -> capped to {limit.upper()}")
    if r["classifier_usage"]:
        u = r["classifier_usage"]
        overhead += impact.tier_cost("nano", u["prompt_tokens"], u["completion_tokens"])
    recommendation = shadow(prompt, messages, r, limit)
    if recommendation is not None:
        r["shadow_policy"] = recommendation
    trace.append({"step": "Route", "detail": f"{r['tier'].upper()} (score {r['score']})", "ok": True, "reasons": r["reasons"]})

    # 3. Generate + verify + escalate ----------------------------------------------------
    tier, attempts, wasted_cost, wasted_energy = r["tier"], [], 0.0, 0.0
    while True:
        resp = llm.chat(tier, messages)
        passed, issues = quality.check(prompt, r["category"], resp)
        attempts.append({"tier": tier, "model": resp["model"], "passed": passed, "issues": issues,
                         "latency_ms": resp["latency_ms"]})
        trace.append({"step": f"Generate · {tier}", "detail": resp["model"], "ok": True})
        trace.append({"step": "Quality check", "detail": "passed" if passed else "; ".join(issues), "ok": passed})
        if not passed and tier == limit and NEXT_TIER[tier]:
            capped = True
        if passed or tier == limit:
            break
        wasted_cost += impact.tier_cost(tier, resp["prompt_tokens"], resp["completion_tokens"])
        wasted_energy += impact.energy_wh(tier, resp["prompt_tokens"], resp["completion_tokens"])
        tier = NEXT_TIER[tier]
        trace.append({"step": "Escalate", "detail": f"→ {tier.upper()}", "ok": True})

    if ok_cache and passed:
        cache.store(namespace, prompt, resp["text"], tier, resp["prompt_tokens"], resp["completion_tokens"], vec)

    return _finish(org, budget, "model", resp, r, attempts, overhead + wasted_cost, trace, t0, log,
                   extra_energy=wasted_energy, capped=capped)


def _finish(org, budget, source, resp, r, attempts, overhead, trace, t0, log, similarity=None, extra_energy=0.0, capped=False):
    pt, ct = resp["prompt_tokens"], resp["completion_tokens"]
    tier = resp["tier"]
    if source == "model":
        gen_cost = impact.tier_cost(tier, pt, ct)
        energy = impact.energy_wh(tier, pt, ct) + extra_energy
        generations = len(attempts)
        text, model = resp["text"], resp["model"]
    else:  # cache hit: no generation
        gen_cost, energy, generations = 0.0, 0.0001, 0
        text, model = resp["answer"], "cache"
    # Counterfactual: same tokens through the full model. (Benchmark Lab measures this for real.)
    base_cost = impact.tier_cost("full", pt, ct)
    base_energy = impact.energy_wh("full", pt, ct)
    latency = int((time.time() - t0) * 1000)
    reasons = r["reasons"] if r else [f"served from {source.replace('_', ' ')}"]
    row = {
        "org": org, "source": source, "tier": tier, "model": model,
        "prompt_tokens": pt, "completion_tokens": ct, "cost": gen_cost, "overhead_cost": overhead,
        "baseline_cost": base_cost, "energy_wh": energy, "baseline_energy_wh": base_energy,
        "latency_ms": latency, "escalated": int(len(attempts) > 1), "generations": generations,
        "reasons": reasons, "budget_capped": int(capped), "budget": budget,
    }
    if log:
        db.log_request(row)
    total = gen_cost + overhead
    return {
        **row,
        "answer": text,
        "total_cost": total,
        "saved_pct": (1 - total / base_cost) * 100 if base_cost else 0.0,
        "category": r["category"] if r else None,
        "shadow_policy": r.get("shadow_policy") if r else None,
        "attempts": attempts,
        "quality_passed": attempts[-1]["passed"] if attempts else True,
        "trace": trace,
        "similarity": similarity,
        "water_saved_ml": impact.water_l(max(0, base_energy - energy)) * 1000,
        "carbon_saved_g": impact.carbon_g(max(0, base_energy - energy)),
    }


LOCAL_WH = 0.00001  # a few ms of CPU: negligible next to any model call, but not zero


def _finish_zero(org, budget, z, trace, t0, log, *, prompt_length):
    """Answered by code. Counterfactual = a short full-model answer (estimate; Benchmark Lab measures it)."""
    pt, ct = max(5, prompt_length // 4 + 3), 40
    base_cost = impact.tier_cost("full", pt, ct)
    base_energy = impact.energy_wh("full", pt, ct)
    row = {
        "org": org, "source": "zero_llm", "tier": "local", "model": "deterministic",
        "prompt_tokens": 0, "completion_tokens": 0, "cost": 0.0, "overhead_cost": 0.0,
        "baseline_cost": base_cost, "energy_wh": LOCAL_WH, "baseline_energy_wh": base_energy,
        "latency_ms": int((time.time() - t0) * 1000), "escalated": 0, "generations": 0,
        "reasons": [f"zero-LLM: {z['kind']}"], "budget_capped": 0, "budget": budget,
    }
    if log:
        db.log_request(row)
    return {
        **row, "answer": z["answer"], "total_cost": 0.0, "saved_pct": 100.0, "category": "zero_llm",
        "attempts": [], "quality_passed": True, "trace": trace, "similarity": None, "zero_llm": z,
        "water_saved_ml": impact.water_l(max(0, base_energy - LOCAL_WH)) * 1000,
        "carbon_saved_g": impact.carbon_g(max(0, base_energy - LOCAL_WH)),
    }


def baseline(messages: list[dict]) -> dict:
    """The conventional system: every prompt to the largest model, no cache."""
    t0 = time.time()
    resp = llm.chat("full", messages)
    c = impact.tier_cost("full", resp["prompt_tokens"], resp["completion_tokens"])
    return {**resp, "cost": c, "energy_wh": impact.energy_wh("full", resp["prompt_tokens"], resp["completion_tokens"]),
            "latency_ms": int((time.time() - t0) * 1000)}
