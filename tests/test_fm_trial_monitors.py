import copy
import unittest

from backend.core.fm_trial_monitors import render_fm_v2306_monitors


class FMTrialMonitorTests(unittest.TestCase):
    def test_supported_and_blocked_intents(self):
        def p(value):
            return {"value": value, "status": "example"}

        config = {"monitors": [
            {"name": "TotalChemicalHRR", "parameters": {"operation": p("volIntegrate"), "fields": p(["Qdot"]), "write_interval_s": p(0.1)}},
            {"name": "ProbePoints", "parameters": {"operation": p("probes"), "fields": p(["T"]), "positions_m": p([[0, 0, 0.5]]), "write_interval_s": p(0.1)}},
            {"name": "SprinklerActivation", "parameters": {"operation": p("thermal_link_history")}},
        ]}
        result = render_fm_v2306_monitors(config)
        self.assertEqual(result.generated, ("TotalChemicalHRR", "ProbePoints"))
        self.assertIn("probeLocations ((0 0 0.5));", result.text)
        self.assertEqual(result.blockers[0].name, "SprinklerActivation")
        self.assertEqual(result.text, render_fm_v2306_monitors(config).text)
        bad = copy.deepcopy(config)
        bad["monitors"][1]["parameters"]["positions_m"]["value"] = [[float("nan"), 0, 0]]
        self.assertEqual(render_fm_v2306_monitors(bad).generated, ("TotalChemicalHRR",))


if __name__ == "__main__":
    unittest.main()
