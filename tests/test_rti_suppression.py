from __future__ import annotations

import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from api.solver import (  # noqa: E402
    SprinklerHead,
    SuppressionConfig,
    _ensure_root_foam_list_value,
    _render_reacting_cloud,
)


class RTISuppressionTests(unittest.TestCase):
    def runtime_suppression(self, *, surface_film: bool = False) -> SuppressionConfig:
        return SuppressionConfig(
            enabled=True,
            surface_film=surface_film,
            sprinklers=[
                SprinklerHead(
                    name="ceiling_head_1",
                    position=(0.0, 0.0, 3.0),
                    activation_mode="rti_runtime",
                    response_time_index=100.0,
                    activation_temperature=341.15,
                    ambient_temperature=293.15,
                    conduction_factor=0.5,
                )
            ],
        )

    def test_runtime_rti_writes_physical_trigger_not_fixed_soi(self) -> None:
        rendered = _render_reacting_cloud(self.runtime_suppression())

        self.assertIn("type                RTIModel;", rendered)
        self.assertIn("SOI                 0;", rendered)
        self.assertIn("responseTimeIndex   100;", rendered)
        self.assertIn("activationTemperature 341.15;", rendered)
        self.assertIn("ambientTemperature  293.15;", rendered)
        self.assertIn("conductionFactor    0.5;", rendered)
        self.assertNotIn("SOI                 1e+30;", rendered)

    def test_runtime_rti_retains_surface_film_coupling(self) -> None:
        rendered = _render_reacting_cloud(self.runtime_suppression(surface_film=True))

        self.assertIn("surfaceFilmModel thermoSurfaceFilm;", rendered)
        self.assertIn("thermoSurfaceFilmCoeffs", rendered)

    def test_runtime_rti_rejects_nonphysical_temperature_threshold(self) -> None:
        suppression = self.runtime_suppression()
        suppression.sprinklers[0].activation_temperature = 293.15

        with self.assertRaisesRegex(ValueError, "must exceed ambient"):
            _render_reacting_cloud(suppression)

    def test_control_library_is_root_level_and_idempotent(self) -> None:
        control = """FoamFile\n{\n    object controlDict;\n}\nfunctions\n{\n    p\n    {\n        libs (sampling);\n    }\n}\n"""
        once = _ensure_root_foam_list_value(
            control,
            "libs",
            '"libprepFoamRTIModel.so"',
        )
        twice = _ensure_root_foam_list_value(
            once,
            "libs",
            '"libprepFoamRTIModel.so"',
        )

        self.assertEqual(once, twice)
        self.assertEqual(once.count("libprepFoamRTIModel.so"), 1)
        self.assertTrue(once.rstrip().endswith('"libprepFoamRTIModel.so"\n);'))


if __name__ == "__main__":
    unittest.main()
