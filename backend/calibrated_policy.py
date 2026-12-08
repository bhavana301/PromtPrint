"""Request-level cascade prediction and independent empirical calibration.

A model is trained for each starting tier. Calibration estimates reliability
and resource use conditional on its predicted probability interval. No
calibration or test labels are used for fitting.
"""
import math
from collections import defaultdict

import numpy as np

from policy import TIERS, lower_bound, replay, summarize

VERSION = 1
FEATURE_COUNT = 10


def features(prompt, route):
    """Bounded numeric features available before any generation."""
    n = max(1, len(prompt))
    return [
        1.0, min(n, 4096)/4096, min(len(prompt.split()), 1024)/1024,
        sum(c.isdigit() for c in prompt)/n, min(prompt.count("?"), 4)/4,
        max(-4, min(12, route["score"]))/12,
        *[float(route["category"] == c) for c in ("general", "json", "math", "code")],
    ]


def _vector(x):
    a = np.asarray(x, dtype=float)
    if a.shape != (FEATURE_COUNT,) or not np.isfinite(a).all():
        raise ValueError("Invalid feature vector")
    return a


def _sigmoid(x):
    return 1/(1+np.exp(-np.clip(x, -40, 40)))


def _fit(x, y):
    w = np.zeros(FEATURE_COUNT)
    # Fixed, deterministic full-batch regularized logistic regression.
    penalty = np.ones(FEATURE_COUNT)
    penalty[0] = 0
    for _ in range(1000):
        w -= .8*(x.T@(_sigmoid(x@w)-y)/len(y) + .01*penalty*w)
    return w.tolist()


def _prob(weights, x):
    return float(_sigmoid(_vector(weights)@_vector(x)))


def _bin(p):
    return str(min(4, int(p*5)))


def _validate(rows):
    if len({r["id"] for r in rows}) != len(rows):
        raise ValueError("Duplicate observation IDs")
    groups = {}
    for r in rows:
        split = r["split"]
        if split not in ("train", "calibration", "test"):
            raise ValueError("Unknown split")
        if groups.setdefault(r["group"], split) != split:
            raise ValueError("Prompt family crosses splits")
        _vector(r["features"])
        if r["heuristic"] not in TIERS or set(r["candidates"]) != set(TIERS):
            raise ValueError("Invalid tier data")
        for c in r["candidates"].values():
            if c["score"] not in (0, .5, 1) or type(c["validator_passed"]) is not bool:
                raise ValueError("Invalid quality label")
            if any(not math.isfinite(c[k]) or c[k] < 0 for k in ("cost", "latency_ms", "energy_wh")):
                raise ValueError("Invalid resource measurement")


def train(rows, min_quality=.8, min_support=30):
    _validate(rows)
    if not 0 < min_quality <= 1 or min_support < 1:
        raise ValueError("Invalid thresholds")
    training = [r for r in rows if r["split"] == "train"]
    calibration = [r for r in rows if r["split"] == "calibration"]
    if not training or not calibration:
        raise ValueError("Training and calibration observations required")
    x = np.array([r["features"] for r in training])
    models = {}
    for tier in TIERS:
        y = np.array([replay(r, tier)["passed"] for r in training], dtype=float)
        weights = _fit(x, y)
        bins = defaultdict(list)
        for r in calibration:
            bins[_bin(_prob(weights, r["features"]))].append(replay(r, tier))
        models[tier] = {"weights": weights, "bins": {k: summarize(v) for k,v in bins.items()}}
    return {"version": VERSION, "models": models, "min_quality": min_quality,
            "min_support": min_support, "feature_min": x.min(axis=0).tolist(),
            "feature_max": x.max(axis=0).tolist()}


def recommend(policy, x, cap="full", latency_weight=0., energy_weight=0., max_p95_ms=None):
    """Abstain outside training feature ranges or without calibration evidence.

    Weights convert milliseconds and estimated Wh to cost-equivalent units.
    Only full-cap cascades were calibrated; budget-capped requests abstain.
    """
    x = _vector(x)
    if cap != "full":
        return None
    if not math.isfinite(latency_weight) or not math.isfinite(energy_weight) or min(latency_weight, energy_weight) < 0:
        raise ValueError("Invalid objective weights")
    if max_p95_ms is not None and (not math.isfinite(max_p95_ms) or max_p95_ms <= 0):
        raise ValueError("Invalid latency ceiling")
    if np.any(x < _vector(policy["feature_min"])-1e-9) or np.any(x > _vector(policy["feature_max"])+1e-9):
        return None
    eligible = []
    for tier in TIERS:
        model = policy["models"][tier]
        p = _prob(model["weights"], x)
        cell = model["bins"].get(_bin(p))
        if not cell or cell["n"] < policy["min_support"] or cell["quality_lower_bound"] < policy["min_quality"]:
            continue
        if max_p95_ms is not None and cell["p95_replayed_latency_ms"] > max_p95_ms:
            continue
        objective = (cell["mean_cost"] + latency_weight*cell["p95_replayed_latency_ms"]
                     + energy_weight*cell["mean_estimated_energy_wh"])
        eligible.append((objective, -TIERS.index(tier), {"tier": tier, "raw_probability": p,
            "calibrated_pass_rate": cell["pass_rate"], "quality_lower_bound": cell["quality_lower_bound"],
            "calibration_support": cell["n"], "estimated_cost": cell["mean_cost"],
            "estimated_p95_ms": cell["p95_replayed_latency_ms"],
            "estimated_energy_wh": cell["mean_estimated_energy_wh"]}))
    return min(eligible, key=lambda t: t[:2])[2] if eligible else None


def evaluate(policy, rows):
    _validate(rows)
    test = [r for r in rows if r["split"] == "test"]
    if not test:
        raise ValueError("Test observations required")
    methods = {k: [] for k in ("full", "heuristic", "learned")}
    coverage = 0
    brier = {t: [] for t in TIERS}
    for r in test:
        decision = recommend(policy, r["features"])
        coverage += decision is not None
        for tier in TIERS:
            p = _prob(policy["models"][tier]["weights"], r["features"])
            brier[tier].append((p-replay(r,tier)["passed"])**2)
        for name, tier in (("full", "full"), ("heuristic", r["heuristic"]),
                           ("learned", decision["tier"] if decision else r["heuristic"])):
            methods[name].append(replay(r, tier))
    return {**{k: summarize(v) for k,v in methods.items()},
            "coverage": coverage/len(test),
            "raw_probability_brier": {k: float(np.mean(v)) for k,v in brier.items()}}
