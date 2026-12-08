"""Select a routing policy on a dedicated selection split, then test once.

The candidate grid is fixed before evaluating outcomes. All costs and latency
refer to cascade replay; this is not a serving-latency SLA.
"""
import argparse
import hashlib
import itertools
import json
import math
from pathlib import Path

from calibrated_experiment import synthetic
from calibrated_policy import _validate, train, recommend
from policy import replay, summarize
from policy_experiment import save


def partition(rows):
    """Reserve one third of training families for policy selection."""
    _validate(rows)
    families = {r["group"] for r in rows if r["split"] == "train"}
    order = sorted(families, key=lambda g: hashlib.sha256(("pareto-v1:"+str(g)).encode()).hexdigest())
    if len(order)<3:
        raise ValueError("At least three training families are required")
    selected = set(order[:len(order)//3])
    return ([r for r in rows if r["split"]!="test" and not
             (r["split"]=="train" and r["group"] in selected)],
            [r for r in rows if r["split"]=="train" and r["group"] in selected],
            [r for r in rows if r["split"]=="test"])


def measure(policy, rows, baseline=None):
    results, covered, mix = [], 0, {}
    for r in rows:
        decision = None if baseline else recommend(policy, r["features"], **policy.get("routing_objective", {}))
        covered += decision is not None
        tier = baseline if baseline=="full" else decision["tier"] if decision else r["heuristic"]
        mix[tier] = mix.get(tier,0)+1
        results.append(replay(r,tier))
    return {**summarize(results), "coverage": covered/len(rows), "start_tiers": mix}


def dominates(a,b):
    """Strict Pareto dominance: higher quality, lower cost, lower p95."""
    x=(a["quality_lower_bound"],-a["mean_cost"],-a["p95_replayed_latency_ms"])
    y=(b["quality_lower_bound"],-b["mean_cost"],-b["p95_replayed_latency_ms"])
    return all(i>=j for i,j in zip(x,y)) and any(i>j for i,j in zip(x,y))


def frontier(candidates):
    return [c for c in candidates if not any(dominates(other["metrics"],c["metrics"]) for other in candidates)]


def optimize(data, quality_target=.9, latency_target=650., min_coverage=.1, min_support=30):
    if not (0<quality_target<=1 and math.isfinite(latency_target) and latency_target>0 and 0<=min_coverage<=1):
        raise ValueError("Invalid selection constraints")
    if data["source"] not in ("synthetic","provider_mock","provider_live"):
        raise ValueError("Unknown observation source")
    fit, selection, test = partition(data["rows"])
    if not selection or not test:
        raise ValueError("Selection and test observations required")
    candidates, artifacts = [], {}
    for quality in sorted({.8,.85,.9,.95,quality_target}):
        base=train(fit,quality,min_support)
        for weight, ceiling in itertools.product((0.,1e-6,3e-6),(None,latency_target)):
            objective={"latency_weight":weight,"energy_weight":0.,"max_p95_ms":ceiling}
            p={**base,"routing_objective":objective,"source":data["source"],"fingerprint":data["fingerprint"]}
            key=f"q{quality:.4f}-w{weight:g}-cap{ceiling}"
            metrics=measure(p,selection)
            feasible=(metrics["quality_lower_bound"]>=quality_target and
                      metrics["p95_replayed_latency_ms"]<=latency_target and metrics["coverage"]>=min_coverage)
            candidates.append({"id":key,"min_quality":quality,"objective":objective,"metrics":metrics,"feasible":feasible})
            artifacts[key]=p
    feasible=[c for c in candidates if c["feasible"]]
    chosen=min(feasible,key=lambda c:(c["metrics"]["mean_cost"],c["metrics"]["p95_replayed_latency_ms"],c["id"])) if feasible else None
    policy=artifacts[chosen["id"]] if chosen else None
    report={"source":data["source"],"constraints":{"quality_lower_bound":quality_target,"p95_ms":latency_target,"min_coverage":min_coverage},
            "split_counts":{"train":sum(r["split"]=="train" for r in fit),"calibration":sum(r["split"]=="calibration" for r in fit),"selection":len(selection),"test":len(test)},
            "candidates":candidates,"selection_frontier":[c["id"] for c in frontier(candidates)],
            "selected":chosen,"held_out":{"full":measure(None,test,"full"),"heuristic":measure(None,test,"heuristic")}}
    if policy:
        metrics=measure(policy,test)
        report["held_out"]["selected"]=metrics
        report["held_out_constraints_met"]=(metrics["quality_lower_bound"]>=quality_target and metrics["p95_replayed_latency_ms"]<=latency_target and metrics["coverage"]>=min_coverage)
    else:
        report["held_out_constraints_met"]=False
    return policy,report


def main():
    p=argparse.ArgumentParser(description=__doc__)
    s=p.add_mutually_exclusive_group(required=True)
    s.add_argument("--synthetic",action="store_true")
    s.add_argument("--input",type=Path)
    p.add_argument("--quality",type=float,default=.9)
    p.add_argument("--p95-ms",type=float,default=650.)
    p.add_argument("--min-coverage",type=float,default=.1)
    p.add_argument("--min-support",type=int,default=30)
    p.add_argument("--policy",default="data/pareto-policy.json")
    p.add_argument("--report",default="data/pareto-report.json")
    a=p.parse_args()
    data=synthetic() if a.synthetic else json.loads(a.input.read_text())
    policy,report=optimize(data,a.quality,a.p95_ms,a.min_coverage,a.min_support)
    save(a.report,report)
    # Write null on abstention rather than leaving an old policy at this path.
    save(a.policy,policy)
    print(json.dumps({k:v for k,v in report.items() if k!="candidates"},indent=2))


if __name__=="__main__":
    main()
