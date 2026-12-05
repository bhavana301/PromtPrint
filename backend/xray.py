"""Estimate the footprint of a usage log without replaying any requests."""
import random

import cache
import impact
import router
from config import TIERS


def totals(wh, cost):
    return {"energy_wh": wh, "water_l": impact.water_l(wh),
            "carbon_g": impact.carbon_g(wh), "cost": cost}


def analyse(rows):
    count = len(rows)
    size = min(2000, count)
    sample = set(random.Random(42).sample(range(count), size))
    scale = count / size if size else 1
    seen = set()
    mix = dict.fromkeys(["cache", *TIERS], 0)
    offenders = []
    preview = []
    preview_indices = set(random.Random(43).sample(sorted(sample), min(60, size)))
    actual_wh = optimal_wh = actual_cost = optimal_cost = 0.0
    for i, row in enumerate(rows):
        prompt = row["prompt"]
        # Keep the full history for repeats even when only sampling routes.
        key = (row.get("org") or "", cache.normalize(prompt))
        safe, _ = cache.cacheable(prompt, [{"role": "user", "content": prompt}])
        repeat = safe and key in seen
        if safe:
            seen.add(key)
        if i not in sample:
            continue
        model = (row.get("model") or "").lower()
        sent = "nano" if "nano" in model else "mini" if "mini" in model else "full"
        pt = row.get("input_tokens", len(prompt) // 4)
        ct = row.get("output_tokens", 250)
        route = router.route(prompt, local_only=True)
        needed = "cache" if repeat else route["tier"]
        mix[needed] += 1
        best = "cache" if repeat else min(sent, needed, key=TIERS.index)
        wh = impact.energy_wh(sent, pt, ct)
        saved_route_wh = 0 if repeat else impact.energy_wh(best, pt, ct)
        actual_wh += wh
        optimal_wh += saved_route_wh
        actual_cost += impact.tier_cost(sent, pt, ct)
        optimal_cost += 0 if repeat else impact.tier_cost(best, pt, ct)
        if i in preview_indices:
            preview.append({"prompt": prompt, "sent_to": sent, "better_route": best,
                            "wasted_wh": wh - saved_route_wh})
        if best != sent:
            reasons = route["reasons"]
            if repeat:
                reasons = ["Safe repeat in this organization", *reasons]
            offenders.append({"prompt": prompt, "sent_to": sent, "better_route": best,
                              "reasons": reasons, "wasted_wh": wh - saved_route_wh})

    def pct(n):
        return round(100 * n / size, 2) if size else 0

    return {
        "rows_total": count, "rows_sampled": size, "mix": mix,
        "pct_overkill": pct(len(offenders)), "pct_cache_servable": pct(mix["cache"]),
        "pct_needed_full": pct(mix["full"]),
        "actual": totals(actual_wh * scale, actual_cost * scale),
        "optimal": totals(optimal_wh * scale, optimal_cost * scale),
        "wasted": totals((actual_wh - optimal_wh) * scale, (actual_cost - optimal_cost) * scale),
        "pct_energy_wasted": 100 * (1 - optimal_wh / actual_wh) if actual_wh else 0,
        "rows_preview": preview,
        "top_offenders": sorted(offenders, key=lambda item: -item["wasted_wh"])[:10],
    }


def sample_log(n=300):
    rng = random.Random(42)
    rows = []
    for i in range(n - n // 5):
        name = rng.choice(["Maya", "Andre", "Sam", "Ravi", "Jules", "Nora", "Ari"])
        tone = rng.choice(["friendly", "formal", "brief", "warm"])
        language = rng.choice(["Spanish", "French", "German", "Japanese"])
        ticket = 4100 + i
        prompts = [
            f"Fix the typo: {name}, ticket #{ticket} is resovled.",
            f"Translate to {language}: Your order #{ticket} has shipped.",
            f"Write a {tone} email to {name} confirming refund #{ticket}.",
            f"Convert {i + 12} hours to minutes for the timesheet.",
            f"Summarize ticket #{ticket}: The export stalled at 90%. Retrying after sign-in worked.",
            f"Correct the grammar: The files for case {ticket} was sent to {name}.",
            f"Rewrite in a {tone} tone: Please approve invoice #{ticket} by Friday.",
            f"What is the capital of {rng.choice(['Brazil', 'Japan', 'Kenya', 'France'])} for shipment #{ticket}?",
            f"Write a Python function to group events into {i + 2} minute windows.",
            f"Design a distributed queue for {ticket} jobs per second. Explain retry trade-offs.",
            f"Derive the probability of a collision among {ticket} randomly generated 32-bit IDs.",
        ]
        kind = i % len(prompts)
        prompt = prompts[kind]
        low, high = [(4, 28), (12, 48), (50, 180), (3, 14), (20, 60), (8, 30),
                     (10, 50), (2, 12), (110, 350), (350, 750), (200, 520)][kind]
        rows.append({"prompt": prompt, "model": "gpt-5", "input_tokens": len(prompt) // 4,
                     "output_tokens": rng.randint(low, high),
                     "org": "engineering" if kind >= 8 else rng.choice(["support", "marketing", "hr"])})
    rows.extend(rng.sample(rows, n // 5))
    rng.shuffle(rows)
    return rows
