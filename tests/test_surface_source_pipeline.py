from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from api.solver import _ensure_source_chemistry, _write_burner_sources
from core.source_boundaries import BurnerSourceConfig
from tests.test_surface_source_boundaries import BOUNDARY, field_text


class SurfaceSourcePipelineTests(unittest.TestCase):
    def test_solver_installs_requested_primary_fuel_before_bc_generation(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            case = Path(directory)
            (case / "constant").mkdir()
            (case / "0").mkdir()
            (case / "constant" / "thermophysicalProperties").write_text("fuel CH4;\n")
            (case / "0" / "CH4").write_text("FoamFile { object CH4; }\n")
            source = BurnerSourceConfig(
                name="propylene_source",
                delivery_mode="surface_patch",
                patch_name="Burner_Inlet",
                fuel_mass_flow_rate=0.001,
                fuel_species="C3H6",
                pilot_power=0,
            )
            installed = {"fuel": "C3H6"}
            with patch(
                "api.solver.install_single_step_gas_chemistry",
                return_value=installed,
            ) as install:
                result = _ensure_source_chemistry(case, [source])
            self.assertEqual(result, installed)
            install.assert_called_once_with(case, "C3H6")

    def test_solver_rejects_multiple_primary_fuels(self) -> None:
        methane = BurnerSourceConfig(
            name="methane",
            delivery_mode="volume",
            fuel_mass_flow_rate=0.001,
            fuel_species="CH4",
        )
        propane = BurnerSourceConfig(
            name="propane",
            delivery_mode="volume",
            fuel_mass_flow_rate=0.001,
            fuel_species="C3H8",
        )
        with self.assertRaisesRegex(ValueError, "supports one primary fuel"):
            _ensure_source_chemistry(Path("/unused"), [methane, propane])

    def test_surface_only_source_does_not_generate_volume_options(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            case = Path(directory)
            (case / "constant" / "polyMesh").mkdir(parents=True)
            (case / "system").mkdir()
            (case / "0").mkdir()
            (case / "constant" / "polyMesh" / "boundary").write_text(BOUNDARY)
            for field, value in {
                "U": "(0 0 0)",
                "T": "293.15",
                "CH4": "0",
                "O2": "0.233",
                "N2": "0.767",
                "Ydefault": "0",
            }.items():
                field_class = "volVectorField" if field == "U" else "volScalarField"
                (case / "0" / field).write_text(
                    field_text(field_class, "[0 0 0 0 0 0 0]", value)
                )
            source = BurnerSourceConfig(
                name="porous_burner",
                delivery_mode="surface_patch",
                patch_name="Burner_Inlet",
                target_hrr=50_000,
                heat_of_combustion=50_000_000,
                pilot_power=0,
            )

            _write_burner_sources(case, [source])

            topo_set = (case / "system" / "topoSetDict").read_text()
            fv_options = (case / "constant" / "fvOptions").read_text()
            self.assertNotIn("cellSet", topo_set)
            self.assertNotIn("scalarSemiImplicitSource", fv_options)
            self.assertIn("PREPFOAM-BURNER-SOURCES-BEGIN", fv_options)


if __name__ == "__main__":
    unittest.main()
