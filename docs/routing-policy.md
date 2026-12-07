# Quality-constrained routing research

Choosing the cheapest model is not equivalent to minimizing the cost of a successful request. A cheap generation that fails validation may trigger a costly cascade; a generation that passes a weak validator can still be wrong.

The offline optimizer treats the starting tier as a decision. It replays the existing escalation rule from paired observations across all three tiers. Within each pre-generation feature bucket, it minimizes empirical mean cascade cost among routes whose Wilson lower confidence bound on binary proxy-quality pass rate meets the threshold. Insufficient evidence causes abstention and fallback to the heuristic router.

## Reproduce

From backend/ with dependencies installed:

```sh
PROMPTPRINT_MOCK=1 python policy_experiment.py collect
python policy_experiment.py train
```

The collector excludes deterministic requests, phase-two repeats, high-stakes prompts and unscored tasks. It records candidate costs, validation flags and task-specific scores without retaining prompt or response text in its observation file. Actual provider collection requires configured credentials, mock mode disabled and explicit `collect --live` consent; it incurs charges for three tiers per eligible prompt.

The category-level split is deterministic and specified before collection. On this small fixture it deliberately tests transfer to unseen categories; support may be too small for any learned decision. Features are the local router category and heuristic tier, not dataset labels. The report compares learned, heuristic and full-tier starts on identical held-out observations, including coverage and exclusions. Costs include attempted generations but omit cache, classifier, embedding and unobserved retry charges. Replay latency sums generation times, not end-to-end serving latency. Energy figures are modeled.

## Interpretation and deployment

This is an offline experiment; the gateway remains unchanged. The confidence bound is a per-bucket screening heuristic, not a distribution-free or simultaneous guarantee. Contains and JSON checks are limited proxy labels, and mock responses are simulated. To establish generalization, expand the independently labeled workload, include prompt-family-separated train/calibration/test splits, repeated generations, provider-version tracking and shadow evaluation. Do not deploy a learned policy based solely on this fixture.
