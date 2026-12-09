import copy
import unittest
import test_environment

from calibrated_experiment import synthetic
from calibrated_policy import recommend
from pareto_experiment import dominates, frontier, optimize, partition


class ParetoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data=synthetic()
        cls.policy,cls.report=optimize(cls.data)

    def test_four_way_family_isolation(self):
        fit,selection,test=partition(self.data["rows"])
        groups=[{r["group"] for r in rs} for rs in (fit,selection,test)]
        self.assertFalse(groups[0]&groups[1] or groups[0]&groups[2] or groups[1]&groups[2])
        self.assertEqual(self.report["split_counts"],{"train":432,"calibration":216,"selection":216,"test":216})

    def test_dominance(self):
        a={"quality_lower_bound":.9,"mean_cost":1,"p95_replayed_latency_ms":10}
        b={**a,"mean_cost":2}
        c={**a,"p95_replayed_latency_ms":5,"quality_lower_bound":.8}
        self.assertTrue(dominates(a,b))
        self.assertFalse(dominates(a,c))
        self.assertEqual(frontier([{"metrics":a},{"metrics":b},{"metrics":c}]),[{"metrics":a},{"metrics":c}])

    def test_selection_independent_of_test_outcomes(self):
        data=copy.deepcopy(self.data)
        for r in data["rows"]:
            if r["split"]=="test":
                for c in r["candidates"].values():
                    c["score"]=0
        p,report=optimize(data)
        self.assertEqual(p,self.policy)
        self.assertEqual(report["selected"],self.report["selected"])
        self.assertEqual(report["selection_frontier"],self.report["selection_frontier"])

    def test_impossible_latency_abstains(self):
        p,r=optimize(self.data,latency_target=1)
        self.assertIsNone(p)
        self.assertFalse(r["held_out_constraints_met"])

    def test_selected_policy_respects_calibration_ceiling(self):
        if self.policy is None:
            self.assertIsNone(self.report["selected"])
            return
        x=self.data["rows"][0]["features"]
        self.assertIsNone(recommend(self.policy,x,max_p95_ms=1))
        self.assertTrue(self.report["selected"]["feasible"])

    def test_report_has_all_candidates_and_baselines(self):
        self.assertEqual(len(self.report["candidates"]),24)
        self.assertEqual(self.report["held_out"]["heuristic"]["n"],216)
        self.assertEqual(self.report["held_out"]["full"]["n"],216)
