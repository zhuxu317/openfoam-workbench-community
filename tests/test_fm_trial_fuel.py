import unittest
from pathlib import Path
from unittest.mock import patch

from backend.core.fm_trial_fuel import _low_coefficients, _molar_enthalpy, c2h4_sensible_enthalpy, pilot_mass_rate


class FMTrialFuelTests(unittest.TestCase):
    def test_nasa_coefficients_and_enthalpy(self):
        coefficients = _low_coefficients("( 3.9592 -0.00757051 5.7099e-05 -6.91588e-08 2.69884e-11 5089.78 4.0973 )")
        self.assertAlmostEqual(_molar_enthalpy(coefficients, 298.15), 52499.73459, places=3)

    def test_pilot_rate_and_invalid_inputs(self):
        self.assertAlmostEqual(pilot_mass_rate(22500, 47168920.216), 0.000477009011, places=10)
        with self.assertRaises(ValueError):
            pilot_mass_rate(22500, 0)

    def test_fuel_sensible_enthalpy_uses_installed_janaf_basis(self):
        values = {
            "C2H4.thermodynamics.Tcommon": "1000",
            "C2H4.specie.molWeight": "28.0542",
            "C2H4.thermodynamics.lowCpCoeffs": "(3.9592 -0.00757051 5.7099e-05 -6.91588e-08 2.69884e-11 5089.78 4.0973)",
            "C2H4.thermodynamics.highCpCoeffs": "(3.99183 0.0104834 -3.71721e-06 5.94628e-10 -3.5363e-14 4268.66 -0.269082)",
        }
        with patch("backend.core.fm_trial_fuel._entry", side_effect=lambda path, key, tool: values[key]):
            self.assertAlmostEqual(c2h4_sensible_enthalpy(Path("unused"), 1000, "foamDictionary"), 1805031.56156, places=3)
            self.assertAlmostEqual(c2h4_sensible_enthalpy(Path("unused"), 298.15, "foamDictionary"), 0, places=6)


if __name__ == "__main__":
    unittest.main()
