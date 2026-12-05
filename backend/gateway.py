"""The PromptPrint pipeline: cache → route → generate → verify → (escalate) → store → account."""
import time

import cache
import db
import impact
import llm
import quality
from config import TIERS
from router import route

NEXT_TIER = {"nano": "mini", "mini": "full", "full": None}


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

    # 1. Cache -------------------------------------------------------------------------
    vec = None
    ok_cache, why = cache.cacheable(prompt, messages) if use_cache else (False, "cache disabled")
    trace.append({"step": "Cache safety", "detail": why, "ok": ok_cache})
    if ok_cache:
        hit = cache.lookup_exact(namespace, prompt)
        if hit:
            trace.append({"step": "Exact cache", "detail": "identical question answered before", "ok": True})
            return _finish(org, prompt, "cache_exact", hit, None, [], 0.0, trace, t0, log)
        vec, etoks = llm.embed(prompt)
        overhead += impact.embed_cost(etoks)
        hit, sim, rejected = cache.lookup_semantic(namespace, prompt, vec)
        if hit:
            trace.append({"step": "Semantic cache", "detail": f"matches “{hit['prompt']}” (similarity {sim:.2f}), same entities", "ok": True})
            return _finish(org, prompt, "cache_semantic", hit, None, [], overhead, trace, t0, log, similarity=sim)
        trace.append({"step": "Semantic cache", "detail": rejected or f"no close match (best {sim:.2f})", "ok": False})

    # 2. Route ---------------------------------------------------------------------------
    r = route(prompt, messages)
    if r["classifier_usage"]:
        u = r["classifier_usage"]
        overhead += impact.tier_cost("nano", u["prompt_tokens"], u["completion_tokens"])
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
        if passed or NEXT_TIER[tier] is None:
            break
        wasted_cost += impact.tier_cost(tier, resp["prompt_tokens"], resp["completion_tokens"])
        wasted_energy += impact.energy_wh(tier, resp["prompt_tokens"], resp["completion_tokens"])
        tier = NEXT_TIER[tier]
        trace.append({"step": "Escalate", "detail": f"→ {tier.upper()}", "ok": True})

    if ok_cache and passed:
        if vec is None:
            vec, etoks = llm.embed(prompt)
            overhead += impact.embed_cost(etoks)
        cache.store(namespace, prompt, resp["text"], tier, resp["prompt_tokens"], resp["completion_tokens"], vec)

    return _finish(org, prompt, "model", resp, r, attempts, overhead + wasted_cost, trace, t0, log,
                   extra_energy=wasted_energy)


def _finish(org, prompt, source, resp, r, attempts, overhead, trace, t0, log, similarity=None, extra_energy=0.0):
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
        "org": org, "prompt": prompt[:500], "source": source, "tier": tier, "model": model,
        "prompt_tokens": pt, "completion_tokens": ct, "cost": gen_cost, "overhead_cost": overhead,
        "baseline_cost": base_cost, "energy_wh": energy, "baseline_energy_wh": base_energy,
        "latency_ms": latency, "escalated": int(len(attempts) > 1), "generations": generations,
        "reasons": reasons,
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
        "attempts": attempts,
        "trace": trace,
        "similarity": similarity,
        "water_saved_ml": impact.water_l(max(0, base_energy - energy)) * 1000,
        "carbon_saved_g": impact.carbon_g(max(0, base_energy - energy)),
    }


def baseline(messages: list[dict]) -> dict:
    """The conventional system: every prompt to the largest model, no cache."""
    t0 = time.time()
    resp = llm.chat("full", messages)
    c = impact.tier_cost("full", resp["prompt_tokens"], resp["completion_tokens"])
    return {**resp, "cost": c, "energy_wh": impact.energy_wh("full", resp["prompt_tokens"], resp["completion_tokens"]),
            "latency_ms": int((time.time() - t0) * 1000)}
