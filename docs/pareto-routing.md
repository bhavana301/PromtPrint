# Quality–cost–latency policy selection

Optimizing for mean inference cost alone can increase tail latency: rejected early generations accumulate before the final response. This experiment compares policies under explicit constraints instead of treating cheaper requests as automatic improvements.

The existing family-disjoint training split is partitioned again: one third of its families become a policy-selection set. The original calibration and test splits remain untouched. Logistic models fit on training only; calibration estimates per-bin quality and cascade resource use; the selection set ranks a fixed grid of quality thresholds, latency penalties and optional per-bin replay-latency ceilings. The test set does not influence selection.

The frontier maximizes the Wilson lower bound on proxy pass rate while minimizing mean cost and p95 replay latency. Among candidates meeting all configured selection constraints, the lowest mean cost wins. Reports include every candidate, the nondominated frontier, coverage, route counts, baselines and the chosen policy's independent test results. If no candidate is feasible, the artifact is null and shadow mode abstains via its existing invalid-artifact fallback. Fallback to heuristic routing is included in all end-to-end replay metrics, rather than dropped from the denominator.

```sh
cd backend
python pareto_experiment.py --synthetic --quality .9 --p95-ms 650
```

For paired provider observations collected with a custom labeled workload, use --input data/observations.json instead of --synthetic. Selection is not a service-level guarantee; repeated policy comparisons can overfit the selection set, replay latency excludes gateway overhead and real provider failures, and synthetic outcomes are not measured provider behavior. A selected artifact may be inspected in shadow mode using PROMPTPRINT_SHADOW_POLICY. The experiment never activates live learned routing.
