"""Collect paired tier outcomes from the bundled workload and fit offline.

Mock is the default unless the operator explicitly opts into paid provider calls.
The split is fixed before collection; phase-two repeats are excluded.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path

import benchmark
import cache
import impact
import llm
import quality
import zerollm
from config import MOCK, MODELS, PRICING, REASONING_EFFORT, TIERS
from policy import bucket, evaluate, fit
from calibrated_policy import features
from shadow_policy import fingerprint
from router import HIGH_STAKES, route
import re


def split_group(group):
    # Entire dataset categories stay together, including related prompt templates.
    return "test" if int(hashlib.sha256(("promptprint-v1:"+group).encode()).hexdigest(), 16) % 3 == 0 else "train"


def collect(items, *, grouped=False):
    rows, exclusions = [], {}
    def skip(reason):
        exclusions[reason] = exclusions.get(reason, 0) + 1
    for item in items:
        prompt = item["prompt"]
        if item.get("phase", 1) != 1:
            skip("repeat"); continue
        if item["check"]["type"] not in {"contains", "json"}:
            skip("unscored"); continue
        if zerollm.solve(prompt):
            skip("deterministic"); continue
        if re.search(HIGH_STAKES, prompt.lower()):
            skip("high_stakes"); continue
        messages = [{"role": "user", "content": prompt}]
        r = route(prompt, messages, local_only=True)
        candidates = {}
        try:
            for tier in TIERS:
                response = llm.chat(tier, messages)
                passed, _ = quality.check(prompt, r["category"], response)
                pt, ct = response["prompt_tokens"], response["completion_tokens"]
                candidates[tier] = {
                    "score": benchmark.score(item, response["text"]),
                    "validator_passed": passed, "cost": impact.tier_cost(tier, pt, ct),
                    "latency_ms": response["latency_ms"], "energy_wh": impact.energy_wh(tier, pt, ct),
                }
        except Exception:
            skip("provider_failure"); continue
        if any(c["score"] is None for c in candidates.values()):
            skip("unscored"); continue
        group = item["group"] if grouped else item["category"]
        split = item["split"] if grouped else split_group(group)
        rows.append({"id": item["id"], "group": group, "split": split,
                     "bucket": bucket(r), "heuristic": r["tier"], "features": features(prompt, r), "candidates": candidates})
    return {"schema": 1, "fingerprint": fingerprint(), "exclusions": exclusions, "rows": rows}


def train(data, min_quality=.8, min_support=10):
    rows = data["rows"]
    if len({r["id"] for r in rows}) != len(rows):
        raise ValueError("Duplicate prompt ID")
    if any(r["split"] != split_group(r["group"]) for r in rows):
        raise ValueError("Invalid grouped split")
    training = [r for r in rows if r["split"] == "train"]
    test = [r for r in rows if r["split"] == "test"]
    if not training or not test:
        raise ValueError("Both train and held-out groups are required")
    policy = fit(training, min_quality, min_support)
    policy["fingerprint"] = data["fingerprint"]
    report = evaluate(policy, test)
    return policy, {"training_prompts": len(training), "test_prompts": len(test),
                    "exclusions": data["exclusions"], "fingerprint": data["fingerprint"],
                    "held_out": report, "label_scope": "contains/JSON proxy; single-turn cascade replay"}


def save(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix+".tmp")
    tmp.write_text(json.dumps(value, indent=2, allow_nan=False)+"\n")
    os.replace(tmp, path)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)
    c = sub.add_parser("collect")
    c.add_argument("--output", default="data/policy-observations.json")
    c.add_argument("--live", action="store_true", help="Explicitly allow paid provider calls")
    c.add_argument("--workload", type=Path, help="Custom labeled workload with group and split fields")
    t = sub.add_parser("train")
    t.add_argument("--input", default="data/policy-observations.json")
    t.add_argument("--output", default="data/routing-policy.json")
    t.add_argument("--report", default="data/policy-report.json")
    t.add_argument("--min-quality", type=float, default=.8)
    t.add_argument("--min-support", type=int, default=10)
    args = p.parse_args()
    if args.command == "collect":
        if not MOCK and not args.live:
            p.error("Set PROMPTPRINT_MOCK=1 or explicitly pass --live")
        if args.live and MOCK:
            p.error("Live collection requested but mock mode is enabled")
        items = json.loads((args.workload or Path(__file__).with_name("prompts.json")).read_text())
        if args.workload:
            groups = {}
            ids = set()
            for item in items:
                if item["id"] in ids or item["split"] not in ("train", "calibration", "test") or groups.setdefault(item["group"], item["split"]) != item["split"]:
                    p.error("Duplicate IDs or invalid/overlapping workload splits")
                ids.add(item["id"])
        data = collect(items, grouped=bool(args.workload))
        if args.workload:
            data["source"] = "provider_mock" if MOCK else "provider_live"
        save(args.output, data)
        print(json.dumps({"paired_prompts": len(data["rows"]), "exclusions": data["exclusions"]}, indent=2))
    else:
        policy, report = train(json.loads(Path(args.input).read_text()), args.min_quality, args.min_support)
        save(args.output, policy)
        save(args.report, report)
        print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
