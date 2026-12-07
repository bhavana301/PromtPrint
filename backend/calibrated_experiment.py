"""Reproducible synthetic experiment and training from paired observations.

Synthetic observations validate the algorithm, not real provider performance.
"""
import argparse
import json
import random
from pathlib import Path

from calibrated_policy import features, train, evaluate
from policy import TIERS
from router import route
from policy_experiment import save


def synthetic(seed=42):
    rng = random.Random(seed)
    rows = []
    # Distinct families are assigned to splits before outcomes are sampled.
    for family in range(90):
        split = ("calibration" if family % 5 == 3 else "test" if family % 5 == 4 else "train")
        for i in range(12):
            complexity = rng.random()
            prompt = ("Explain " if complexity < .5 else "Design and optimize ") + ("a data workflow " * (1+int(complexity*20))) + f"case {family}-{i}"
            r = route(prompt, local_only=True)
            candidates = {}
            for j,tier in enumerate(TIERS):
                success = rng.random() < max(.05, min(.995, .99-.8*complexity+.28*j))
                validator = success or rng.random() < .2
                candidates[tier] = {"score": int(success), "validator_passed": validator,
                    "cost": (j+1)**2*(.0001+.0002*complexity),
                    "latency_ms": (j+1)*100*(1+complexity), "energy_wh": (j+1)*.02*(1+complexity)}
            rows.append({"id": f"{family}-{i}", "group": str(family), "split": split,
                         "heuristic": r["tier"], "features": features(prompt,r), "candidates": candidates})
    return {"source": "synthetic", "fingerprint": None, "rows": rows}


def run(data, min_quality=.8, min_support=30):
    if data["source"] not in ("synthetic", "provider_mock", "provider_live"):
        raise ValueError("Unknown observation source")
    policy = train(data["rows"], min_quality, min_support)
    policy.update(source=data["source"], fingerprint=data["fingerprint"])
    report = evaluate(policy,data["rows"])
    return policy, {"source": data["source"], "split_counts": {
        s: sum(r["split"]==s for r in data["rows"]) for s in ("train","calibration","test")},
        "test": report}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument("--synthetic", action="store_true")
    source.add_argument("--input", type=Path)
    p.add_argument("--policy", default="data/calibrated-policy.json")
    p.add_argument("--report", default="data/calibrated-report.json")
    p.add_argument("--min-quality", type=float, default=.8)
    p.add_argument("--min-support", type=int, default=30)
    a = p.parse_args()
    data = synthetic() if a.synthetic else json.loads(a.input.read_text())
    policy, report = run(data,a.min_quality,a.min_support)
    save(a.policy,policy)
    save(a.report,report)
    print(json.dumps(report,indent=2))


if __name__ == "__main__":
    main()
