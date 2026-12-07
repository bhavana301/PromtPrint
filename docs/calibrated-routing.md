# Request-level routing with held-out calibration

The router estimates the probability that a cascade starting at a given model tier will produce a passing response. A candidate with frequent escalation can cost more than a stronger initial model.

## Fit, calibrate, test

Ten bounded pre-inference features capture prompt length, word count, digit density, question count, heuristic complexity and category. One regularized logistic regression is fitted per starting tier. Independent calibration observations populate five predicted-probability intervals. Each interval stores empirical pass rate, Wilson lower bound, mean cascade cost, p95 replay latency and mean modeled energy. The optimizer chooses the lowest weighted resource objective among intervals meeting support and quality thresholds. Feature ranges provide a coarse extrapolation check; unsupported cases abstain. These interval statistics are empirical screening criteria, not per-request guarantees.

The seeded synthetic experiment has 90 families and 1,080 observations, with disjoint 648/216/216 train/calibration/test splits. Simulated outcomes test implementation behavior only. Reporting includes coverage, raw-probability Brier scores, pass rate, cost, latency and energy for heuristic, full-tier and learned starts.

## Provider evaluation

Supply a JSON array of independently labeled prompts with unique id, category, prompt, check, group and split fields. The check format matches prompts.json; group identifies the prompt family and split is train, calibration or test. No family can cross splits.

```sh
python policy_experiment.py collect --workload labeled.json --live --output data/observations.json
python calibrated_experiment.py --input data/observations.json
```

Live collection requires credentials and explicit --live; it incurs provider charges. Use PROMPTPRINT_MOCK=1 and omit --live for integration testing. Unscored cases are excluded rather than counted as passes.

## Shadow deployment

Set PROMPTPRINT_SHADOW_POLICY to the generated artifact path. Eligible model requests receive shadow_policy metadata, without changing routing or making extra model calls. Artifacts are tied to provider mode, endpoint, models, prices and reasoning effort. Synthetic artifacts are permitted only in mock mode. Multi-turn, high-stakes, classifier-assisted and budget-capped requests are excluded. Malformed or incompatible artifacts fall back to the original router. Shadow recommendations do not establish counterfactual quality. For containers, place the artifact in the persistent /data volume and set its container path.

Activating learned decisions requires representative live evaluation and calibration.
