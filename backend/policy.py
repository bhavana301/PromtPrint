"""Offline constrained routing: replay candidate cascades, then choose a start tier.

Labels are task-specific checks, not a general correctness oracle. No live
request text is required in a policy artifact.
"""
import math
from collections import defaultdict

TIERS = ("nano", "mini", "full")
SCHEMA = 1


def lower_bound(successes, n, z=1.96):
    """Wilson lower confidence bound for a binary pass rate."""
    if not n:
        return 0.0
    p = successes / n
    return (p + z*z/(2*n) - z*math.sqrt(p*(1-p)/n + z*z/(4*n*n))) / (1+z*z/n)


def replay(row, start, cap="full"):
    """Replay the same escalation rule as the gateway, without cache or routing overhead."""
    if start not in TIERS or cap not in TIERS or TIERS.index(start) > TIERS.index(cap):
        raise ValueError("Invalid tier range")
    cost = latency = energy = 0.0
    attempts = 0
    for tier in TIERS[TIERS.index(start):TIERS.index(cap)+1]:
        r = row["candidates"][tier]
        cost += r["cost"]
        latency += r["latency_ms"]
        energy += r["energy_wh"]
        attempts += 1
        if r["validator_passed"]:
            break
    return {"passed": r["score"] == 1.0 and r["validator_passed"], "cost": cost,
            "latency_ms": latency, "energy_wh": energy, "attempts": attempts, "final_tier": tier}


def bucket(route):
    """Only features available before generation; never benchmark labels."""
    return f'{route["category"]}:{route["tier"]}'


def summarize(results):
    n = len(results)
    if not n:
        return {"n": 0, "pass_rate": None, "quality_lower_bound": 0.0, "mean_cost": None}
    passed = sum(r["passed"] for r in results)
    latency = sorted(r["latency_ms"] for r in results)
    return {"n": n, "passed": passed, "pass_rate": passed/n,
            "quality_lower_bound": lower_bound(passed, n),
            "mean_cost": sum(r["cost"] for r in results)/n,
            "mean_estimated_energy_wh": sum(r["energy_wh"] for r in results)/n,
            "mean_attempts": sum(r["attempts"] for r in results)/n,
            "p95_replayed_latency_ms": latency[math.ceil(.95*n)-1]}


def fit(rows, min_quality=.8, min_support=10):
    if not 0 < min_quality <= 1 or min_support < 1:
        raise ValueError("Invalid quality threshold or support")
    groups = defaultdict(list)
    for row in rows:
        groups[row["bucket"]].append(row)
    decisions = {}
    for key, group in sorted(groups.items()):
        candidates = {tier: summarize([replay(r, tier) for r in group]) for tier in TIERS}
        eligible = [t for t in TIERS if len(group) >= min_support
                    and candidates[t]["quality_lower_bound"] >= min_quality]
        selected = min(eligible, key=lambda t: (candidates[t]["mean_cost"], -TIERS.index(t))) if eligible else None
        decisions[key] = {"tier": selected, "support": len(group), "candidates": candidates}
    return {"schema": SCHEMA, "min_quality": min_quality, "min_support": min_support, "buckets": decisions}


def choose(policy, key, fallback):
    chosen = policy.get("buckets", {}).get(key, {}).get("tier")
    return chosen if chosen in TIERS else fallback


def evaluate(policy, rows):
    methods = {"full": [], "heuristic": [], "learned": []}
    coverage = 0
    for row in rows:
        base = row["heuristic"]
        chosen = choose(policy, row["bucket"], base)
        coverage += policy.get("buckets", {}).get(row["bucket"], {}).get("tier") in TIERS
        for name, start in (("full", "full"), ("heuristic", base), ("learned", chosen)):
            methods[name].append(replay(row, start))
    return {**{name: summarize(results) for name, results in methods.items()},
            "learned_coverage": coverage/len(rows) if rows else 0.0}
