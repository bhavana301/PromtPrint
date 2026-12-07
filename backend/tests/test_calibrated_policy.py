import os
import tempfile
import unittest
from unittest.mock import patch

import test_environment  # Initialize shared isolation before application imports.

from calibrated_policy import train, evaluate, recommend
from calibrated_experiment import synthetic, run
from shadow_policy import shadow


class CalibratedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data=synthetic()
        cls.policy, cls.report=run(cls.data)

    def test_disjoint_split(self):
        bad=[dict(r) for r in self.data["rows"]]
        bad[0]["split"]="test"
        with self.assertRaisesRegex(ValueError,"family crosses"):
            train(bad)

    def test_repeatable_training(self):
        self.assertEqual(self.policy,run(synthetic())[0])
        self.assertEqual(sum(self.report["split_counts"].values()),1080)

    def test_test_labels_do_not_affect_fit(self):
        import copy
        rows=copy.deepcopy(self.data["rows"])
        for r in rows:
            if r["split"]=="test":
                r["candidates"]["nano"]["score"]=0
        self.assertEqual(train(rows),train(self.data["rows"]))

    def test_held_out_metrics(self):
        self.assertEqual(self.report["test"]["learned"]["n"],216)
        self.assertTrue(0 <= self.report["test"]["coverage"] <= 1)
        self.assertTrue(all(0 <= x <= 1 for x in self.report["test"]["raw_probability_brier"].values()))

    def test_abstain_outside_range_and_under_budget_cap(self):
        x=self.data["rows"][0]["features"]
        self.assertIsNone(recommend(self.policy,[10.]*10))
        self.assertIsNone(recommend(self.policy,x,cap="mini"))

    def test_corrupt_policy_never_breaks_serving(self):
        with tempfile.NamedTemporaryFile(mode="w") as f:
            f.write("not json"); f.flush()
            with patch.dict(os.environ,{"PROMPTPRINT_SHADOW_POLICY":f.name}):
                r=shadow("Explain a task",[{"role":"user"}],{"classifier_used":False},"full")
                self.assertEqual(r,{"status":"unavailable"})

    def test_shadow_off_by_default(self):
        with patch.dict(os.environ,{"PROMPTPRINT_SHADOW_POLICY":""}):
            self.assertIsNone(shadow("hi",[],{},"full"))
