"""Cost is computed from real token usage. Energy / water / carbon are labelled ESTIMATES."""
from config import (CARBON_G_PER_KWH, EMBED_MODEL, INPUT_TOKEN_WEIGHT, MODELS, PRICING,
                    WATER_L_PER_KWH, WH_PER_1K_TOKENS)


def cost(model: str, prompt_tokens: int, completion_tokens: int) -> float:
    pin, pout = PRICING.get(model, (0.0, 0.0))
    return (prompt_tokens * pin + completion_tokens * pout) / 1_000_000


def tier_cost(tier: str, pt: int, ct: int) -> float:
    return cost(MODELS[tier], pt, ct)


def embed_cost(tokens: int) -> float:
    return cost(EMBED_MODEL, tokens, 0)


def energy_wh(tier: str, prompt_tokens: int, completion_tokens: int) -> float:
    eff = completion_tokens + INPUT_TOKEN_WEIGHT * prompt_tokens
    return eff / 1000 * WH_PER_1K_TOKENS[tier]


def water_l(wh: float) -> float:
    return wh / 1000 * WATER_L_PER_KWH


def carbon_g(wh: float) -> float:
    return wh / 1000 * CARBON_G_PER_KWH


def summarize(rows: list[dict]) -> dict:
    n = len(rows)
    cost_pp = sum(r["cost"] + r["overhead_cost"] for r in rows)
    cost_base = sum(r["baseline_cost"] for r in rows)
    e_pp = sum(r["energy_wh"] for r in rows)
    e_base = sum(r["baseline_energy_wh"] for r in rows)
    saved_wh = max(0.0, e_base - e_pp)
    mix = {"local": 0, "cache": 0, "nano": 0, "mini": 0, "full": 0}
    energy_by_route = dict.fromkeys(mix, 0.0)
    for r in rows:
        # Charge retries to the final route, consistent with the request log.
        route = "cache" if r["source"].startswith("cache") else r["tier"]
        mix[route] = mix.get(route, 0) + 1
        energy_by_route[route] = energy_by_route.get(route, 0.0) + r["energy_wh"]
    cache_hits = mix["cache"]
    return {
        "requests": n,
        "cost_promptprint": cost_pp,
        "cost_baseline": cost_base,
        "cost_saved": cost_base - cost_pp,
        "cost_saved_pct": (1 - cost_pp / cost_base) * 100 if cost_base else 0.0,
        "energy_wh_promptprint": e_pp,
        "energy_wh_baseline": e_base,
        "energy_saved_wh": saved_wh,
        "energy_saved_pct": (saved_wh / e_base * 100) if e_base else 0.0,
        "water_saved_l": water_l(saved_wh),
        "carbon_saved_g": carbon_g(saved_wh),
        "cache_hits": cache_hits,
        "cache_hit_pct": cache_hits / n * 100 if n else 0.0,
        "generations_avoided": sum(1 - r["generations"] for r in rows),
        "escalations": sum(r["escalated"] for r in rows),
        "mix": mix,
        "energy_wh_by_route": energy_by_route,
    }
