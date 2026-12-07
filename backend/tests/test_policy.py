import unittest
from policy import fit, replay, evaluate, lower_bound, bucket, choose


def row(i, nano_score=1, nano_validator=True):
    return {"id": str(i), "bucket": "general:mini", "heuristic": "mini",
            "candidates": {
                "nano": {"score": nano_score, "validator_passed": nano_validator,
                         "cost": 1, "latency_ms": 2, "energy_wh": 1},
                "mini": {"score": 1, "validator_passed": True,
                         "cost": 4, "latency_ms": 5, "energy_wh": 2},
                "full": {"score": 1, "validator_passed": True,
                         "cost": 10, "latency_ms": 9, "energy_wh": 3}}}


class PolicyTests(unittest.TestCase):
    def test_replay_counts_failed_attempts(self):
        result = replay(row(1, 0, False), "nano")
        self.assertEqual(result["cost"], 5)
        self.assertEqual(result["attempts"], 2)
        self.assertEqual(result["latency_ms"], 7)
        self.assertTrue(result["passed"])

    def test_validator_pass_does_not_prove_correctness(self):
        self.assertFalse(replay(row(1, 0, True), "nano")["passed"])

    def test_select_cheap_supported_route(self):
        policy = fit([row(i) for i in range(30)])
        self.assertEqual(choose(policy, "general:mini", "mini"), "nano")
        result = evaluate(policy, [row(100), row(101)])
        self.assertEqual(result["learned"]["mean_cost"], 1)
        self.assertEqual(result["heuristic"]["mean_cost"], 4)

    def test_refuse_under_supported_route(self):
        policy = fit([row(1)])
        self.assertEqual(choose(policy, "general:mini", "mini"), "mini")
        self.assertLess(lower_bound(1, 1), .8)

    def test_reject_low_quality_route(self):
        policy = fit([row(i, 0, True) for i in range(30)])
        self.assertEqual(choose(policy, "general:mini", "full"), "mini")

    def test_unseen_bucket_fallback(self):
        self.assertEqual(choose(fit([]), "math:full", "full"), "full")

    def test_no_test_labels_in_features(self):
        self.assertEqual(bucket({"category": "general", "tier": "mini", "score": 9}), "general:mini")
