import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from api.solver import FirePhysicalModelOverrides, _apply_fire_physical_model


def foam_gravity() -> str:
    return """FoamFile
{
    object g;
}
dimensions [0 1 -2 0 0 0 0];
value (0 -9.8 0);
"""


def radiation_properties() -> str:
    return """greyMeanAbsorptionEmissionCoeffs
{
    EhrrCoeff 0.2;
}
"""


class FirePhysicalModelOverridesTest(unittest.TestCase):
    def test_fire_physical_overrides_require_provenance(self):
        with self.assertRaisesRegex(ValueError, "require provenance"):
            FirePhysicalModelOverrides(gravity=(0, 0, -9.81))

    def test_apply_maps_gravity_and_radiative_fraction(self):
        with tempfile.TemporaryDirectory() as directory:
            case = Path(directory)
            constant = case / "constant"
            constant.mkdir()
            (constant / "g").write_text(foam_gravity())
            (constant / "radiationProperties").write_text(radiation_properties())
            model = FirePhysicalModelOverrides(
                gravity=(0, 0, -9.81),
                radiative_fraction=0.21,
                provenance="source input and z-up coordinate audit",
            )

            _apply_fire_physical_model(case, model)

            self.assertIn("value (0 0 -9.81);", (constant / "g").read_text())
            self.assertIn("EhrrCoeff 0.21;", (constant / "radiationProperties").read_text())
            metadata = json.loads((case / ".prepfoam_physics.json").read_text())
            self.assertEqual(metadata["gas_phase_overrides"]["gravity"], [0.0, 0.0, -9.81])
            self.assertEqual(metadata["gas_phase_overrides"]["radiative_fraction"], 0.21)


if __name__ == "__main__":
    unittest.main()
