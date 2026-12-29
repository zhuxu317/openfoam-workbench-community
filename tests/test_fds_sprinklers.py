from __future__ import annotations

import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from core.fds_sprinklers import extract_fds_sprinklers  # noqa: E402


FDS_SAMPLE = """
&PART ID='Water Drops', SPEC_ID='WATER VAPOR',
      DIAMETER=1200., MINIMUM_DIAMETER=400., MAXIMUM_DIAMETER=3000.,
      DISTRIBUTION='ROSIN-RAMMLER-LOGNORMAL', GAMMA_D=2.4 /
&PROP ID='K14', QUANTITY='SPRINKLER LINK TEMPERATURE',
      RTI=100., ACTIVATION_TEMPERATURE=68., C_FACTOR=0.5,
      FLOW_RATE=120., PARTICLE_VELOCITY=8., SPRAY_ANGLE=15.,55.,
      PART_ID='Water Drops' /
&DEVC ID='Head 1', XYZ=1.,2.,7.5, PROP_ID='K14',
      QUANTITY='SPRINKLER LINK TEMPERATURE' /
&DEVC ID='Head 2', XYZ=3.,4.,7.5, PROP_ID='K14',
      QUANTITY='SPRINKLER LINK TEMPERATURE' /
"""


class FDSSprinklerTests(unittest.TestCase):
    def test_extracts_fds_rti_spray_and_droplet_units(self) -> None:
        imported = extract_fds_sprinklers(FDS_SAMPLE)

        self.assertEqual(len(imported.sprinklers), 2)
        head = imported.sprinklers[0]
        self.assertEqual(head.position, (1.0, 2.0, 7.5))
        self.assertEqual(head.response_time_index, 100.0)
        self.assertAlmostEqual(head.activation_temperature, 341.15)
        self.assertEqual(head.conduction_factor, 0.5)
        self.assertEqual(head.water_mass_flow_rate, 2.0)
        self.assertEqual((head.cone_inner_angle, head.cone_outer_angle), (15.0, 55.0))
        self.assertAlmostEqual(head.volume_median_diameter, 0.0012)
        self.assertAlmostEqual(head.droplet_min_diameter, 0.0004)
        self.assertAlmostEqual(head.droplet_max_diameter, 0.003)
        self.assertEqual(head.distribution_spread, 2.4)

        patch = head.prepfoam_patch()
        self.assertEqual(patch["activation_mode"], "rti_runtime")
        self.assertEqual(patch["name"], "Head_1")
        self.assertEqual(patch["mass_flow_rate"], 2.0)

    def test_missing_droplet_truncation_is_reported_not_fabricated(self) -> None:
        source = FDS_SAMPLE.replace(
            "MINIMUM_DIAMETER=400., MAXIMUM_DIAMETER=3000.,",
            "",
        )
        head = extract_fds_sprinklers(source).sprinklers[0]

        self.assertIsNone(head.droplet_min_diameter)
        self.assertIsNone(head.droplet_max_diameter)
        self.assertTrue(any("truncation" in warning for warning in head.warnings))
        self.assertNotIn("droplet_min_diameter", head.prepfoam_patch())

    def test_non_sprinkler_devices_are_ignored(self) -> None:
        imported = extract_fds_sprinklers("&DEVC ID='TC', XYZ=0,0,1, QUANTITY='TEMPERATURE' /")

        self.assertEqual(imported.sprinklers, [])
        self.assertTrue(imported.warnings)


if __name__ == "__main__":
    unittest.main()
