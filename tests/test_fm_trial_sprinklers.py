import unittest

from backend.core.fm_trial_sprinklers import render_fm_v2306_rti_injections


class RTITrialTests(unittest.TestCase):
    def test_independent_heads_and_rate_conversion(self):
        def p(value, unit=None, status="paper"):
            return {"value": value, "unit": unit, "status": status}

        params = {
            "activation_mode": p("rti"), "activation_time": p(None, "s", "unknown"),
            "position": p([0, 0, 3], "m"), "direction": p([0, 0, -1], "1"),
            "response_time_index": p(112, "(m s)^0.5"),
            "activation_temperature": p(342, "K"), "ambient_temperature": p(293.15, "K"),
            "conduction_factor": p(.57, "(m/s)^0.5"), "duration": p(2, "s"),
            "mass_flow_rate": p(3, "kg/s"), "parcels_per_second": p(30000, "1/s"),
            "velocity_distribution": p({"type": "uniform", "speed": 10}),
            "spray_angles": p({"inner_half_angle_deg": 0, "outer_half_angle_deg": 60}),
            "droplet_size_distribution": p({"type": "RosinRammler", "min": .0002, "scale": .001, "max": .002, "shape": 3}),
        }
        config = {"sprinklers": [{"name": "A", "parameters": params}, {"name": "B", "parameters": params}]}
        result = render_fm_v2306_rti_injections(config)
        self.assertEqual(result.head_names, ("A", "B"))
        self.assertEqual(result.parcel_total, 120000)
        self.assertEqual(result.text.count("type RTIModel;"), 2)
        self.assertEqual(result.text.count("parcelsPerInjector 60000;"), 2)
        self.assertNotIn("minimumInjectionTime", result.text)

    def test_missing_position_is_not_origin(self):
        with self.assertRaisesRegex(ValueError, "position"):
            render_fm_v2306_rti_injections({"sprinklers": [{"name": "A", "parameters": {"activation_mode": {"value": "rti"}}}]})


if __name__ == "__main__":
    unittest.main()
