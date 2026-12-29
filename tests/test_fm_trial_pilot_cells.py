import unittest

from backend.core.fm_trial_pilot_cells import render_trial_pilot_cell_sources


def pilot(name, x, y):
    def parameter(value, unit):
        return {"value": value, "unit": unit, "status": "user"}

    return {
        "name": name,
        "parameters": {
            "fuel_species": parameter("C2H4", "1"),
            "position": parameter([x, y, 0], "m"),
            "normal": parameter([0, 0, 1], "1"),
            "mass_flow_rate": parameter(0.000477009011365, "kg/s"),
            "chemical_hrr": parameter(22500, "W"),
            "heat_of_combustion": parameter(47168920.21725727, "J/kg"),
            "duration": parameter(1, "s"),
        },
    }


class PilotCellSourceTests(unittest.TestCase):
    def setUp(self):
        self.configuration = {"parameters": {"initial_temperature": {"value": 293.15, "unit": "K"}}, "ignitors": [
            pilot("pilot_sw", -0.1, -0.1),
            pilot("pilot_se", 0.1, -0.1),
            pilot("pilot_ne", 0.1, 0.1),
            pilot("pilot_nw", -0.1, 0.1),
        ]}

    def test_four_sources_have_one_second_fuel_and_separate_sensible_heat(self):
        rendered = render_trial_pilot_cell_sources(self.configuration, fuel_sensible_enthalpy_j_kg=1805031.5615637556)
        self.assertEqual(rendered.count("type scalarSemiImplicitSource;"), 4)
        self.assertEqual(rendered.count("duration 1;"), 4)
        self.assertEqual(rendered.count("C2H4 (0.000477009011365 0);"), 4)
        self.assertEqual(rendered.count("h (861.016320664 0);"), 4)
        self.assertEqual(rendered.count("rho (0.000477009011365 0);"), 4)
        self.assertEqual(rendered.count("points (("), 4)
        self.assertIn("not chemical heat", rendered)
        self.assertIn("initial gas 293.15 K", rendered)

    def test_duplicate_position_and_bad_heat_assumption_are_rejected(self):
        self.configuration["ignitors"][1]["parameters"]["position"]["value"] = [-0.1, -0.1, 0]
        with self.assertRaisesRegex(ValueError, "distinct"):
            render_trial_pilot_cell_sources(self.configuration, fuel_sensible_enthalpy_j_kg=1805031.5615637556)
        with self.assertRaisesRegex(ValueError, "temperature"):
            render_trial_pilot_cell_sources(
                self.configuration,
                inlet_temperature_k=293.15,
                fuel_sensible_enthalpy_j_kg=1805031.5615637556,
            )


if __name__ == "__main__":
    unittest.main()
