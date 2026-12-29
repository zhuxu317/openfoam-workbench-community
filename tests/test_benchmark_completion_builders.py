from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.prepare_battery_illustrative import copy_primary_physics
from scripts.prepare_parallel_panel_benchmark import (
    copy_primary_physics as copy_parallel_panel_primary_physics,
)
from scripts.prepare_rack_freeburn_benchmark import (
    IGNITION_TEMPERATURE_K,
    critical_mesh_findings,
    skin_configs,
    write_local_preheat,
)
from scripts.firefoam_stability import (
    apply_bounded_enthalpy_transport,
    apply_gas_temperature_bounds,
    apply_pimple_outer_correctors,
    audit_bounded_temperature_log,
    install_post_thermo_temperature_guard,
)
from scripts.prepare_benchmark_continuation import create_continuation


class RackFreeburnBuilderTests(unittest.TestCase):
    def test_rejects_empty_and_skewed_region_meshes(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            log = Path(directory) / "checkMesh.log"
            log.write_text("    cells: 0\n ***Max skewness = 4.4, 5 highly skew faces detected\n")
            self.assertEqual(
                critical_mesh_findings(log),
                ["5 highly skew faces", "zero-cell region"],
            )

    def test_v2_uses_only_mesh_quality_gated_wood_faces(self) -> None:
        wood_regions = {
            config.region for config in skin_configs() if config.region.startswith("wood")
        }
        self.assertEqual(wood_regions, {"woodYpRegion", "woodYmRegion"})

    def test_illustrative_preheat_uses_cost_scaled_temperature(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            case = Path(directory)
            (case / "system" / "cardboardXpRegion").mkdir(parents=True)
            write_local_preheat(case, "cardboardXpRegion")
            text = (case / "system" / "cardboardXpRegion" / "setFieldsDict").read_text()
            self.assertEqual(IGNITION_TEMPERATURE_K, 450.0)
            self.assertIn("volScalarFieldValue T 450", text)
            self.assertNotIn("volScalarFieldValue T 700", text)


def synthetic_physics_template(root: Path) -> Path:
    """Independent copy-contract input, deliberately not a runnable CFD case."""
    for section in ("0", "system", "constant"):
        (root / section).mkdir(parents=True)
    (root / "0" / "CH4").write_text("object CH4;\n")
    for name in (
        "additionalControls", "boundaryRadiationProperties", "chemistryProperties",
        "combustionProperties", "fvOptions", "g", "hRef", "pRef",
        "radiationProperties", "reactingCloud1Properties", "reactions",
        "surfaceFilmProperties", "thermo.compressibleGas",
        "thermophysicalProperties", "turbulenceProperties",
    ):
        (root / "constant" / name).write_text(f"// synthetic {name}\n")
    for name in ("controlDict", "decomposeParDict", "fvSchemes", "fvSolution"):
        (root / "system" / name).write_text("// synthetic CH4 copy test\n")
    return root


class BatteryIllustrativeBuilderTests(unittest.TestCase):
    def test_gas_only_firefoam_case_gets_empty_pyrolysis_registry(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            case = Path(directory)
            (case / "constant").mkdir()
            (case / "system").mkdir()
            (case / "0").mkdir()
            template = synthetic_physics_template(case / "input")
            with patch("scripts.prepare_battery_illustrative.PHYSICS_TEMPLATE", template):
                copy_primary_physics(case)
            zones = (case / "constant" / "pyrolysisZones").read_text()
            self.assertIn("object pyrolysisZones;", zones)
            self.assertIn("active          false;", zones)
            self.assertIn("pyrolysisModel  none;", zones)


class ParallelPanelBuilderTests(unittest.TestCase):
    def test_primary_chemistry_uses_propane_carrier(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            case = Path(directory)
            (case / "constant").mkdir()
            (case / "system").mkdir()
            (case / "0").mkdir()
            template = synthetic_physics_template(case / "input")
            chemistry = case / "chemistry" / "constant"
            chemistry.mkdir(parents=True)
            for name, content in {
                "thermophysicalProperties": "fuel        C3H8;\n",
                "reactions": "// synthetic C3H8 + 5O2 copy test\n",
                "thermo.compressibleGas": "// synthetic C3H8 copy test\n",
                "radiationProperties": "// synthetic radiation copy test\n",
            }.items():
                (chemistry / name).write_text(content)
            with patch("scripts.prepare_parallel_panel_benchmark.PHYSICS_TEMPLATE", template), \
                 patch("scripts.prepare_parallel_panel_benchmark.PRIMARY_CHEMISTRY_TEMPLATE", chemistry.parent):
                copy_parallel_panel_primary_physics(case)

            self.assertTrue((case / "0" / "C3H8").is_file())
            self.assertFalse((case / "0" / "CH4").exists())
            thermophysical = (case / "constant" / "thermophysicalProperties").read_text()
            reactions = (case / "constant" / "reactions").read_text()
            gas_thermo = (case / "constant" / "thermo.compressibleGas").read_text()
            schemes = (case / "system" / "fvSchemes").read_text()
            solution = (case / "system" / "fvSolution").read_text()
            self.assertIn("fuel        C3H8;", thermophysical)
            self.assertIn("C3H8 + 5O2", reactions)
            self.assertIn("C3H8", gas_thermo)
            self.assertNotIn("CH4", reactions)
            self.assertIn("C3H8", schemes)
            self.assertNotIn("CH4", schemes)
            self.assertIn("C3H8", solution)
            self.assertNotIn("CH4", solution)


class FireFoamStabilityTests(unittest.TestCase):
    def test_bounded_solver_reconstructs_enthalpy_after_thermo_update(self) -> None:
        root = Path(__file__).resolve().parents[1] / "openfoam" / "boundedFireFoam"
        source = (
            root
            / "YEEqn.H"
        ).read_text()
        application = (root / "boundedFireFoam.C").read_text()
        first_thermo = source.index("thermo.correct();")
        clamp = source.index("boundedT.max(boundedTmin);", first_thermo)
        rebuild = source.index("he = thermo.he(thermo.p(), boundedT);", clamp)
        second_thermo = source.index("thermo.correct();", rebuild)
        self.assertLess(first_thermo, clamp)
        self.assertLess(clamp, rebuild)
        self.assertLess(rebuild, second_thermo)
        self.assertNotIn("he.correctBoundaryConditions();", source[rebuild:second_thermo])
        self.assertIn('subDict("boundedThermo")', application)
        self.assertIn("boundedThermoMax < boundedThermoMin", application)

    def test_temperature_bounds_stay_inside_common_janaf_range(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            case = Path(directory)
            (case / "constant").mkdir()
            (case / "constant" / "thermo.compressibleGas").write_text(
                "Tlow 200; Tcommon 1000; Thigh 5000;\n"
                "Tlow 250; Tcommon 1000; Thigh 4500;\n"
            )
            (case / "constant" / "fvOptions").write_text("FoamFile {}\n")
            result = apply_gas_temperature_bounds(case, 250, 4000)
            self.assertEqual(result["common_janaf_range_K"], [250.0, 4500.0])
            text = (case / "constant" / "fvOptions").read_text()
            self.assertIn("type            limitTemperature;", text)
            self.assertIn("min             250;", text)
            self.assertIn("max             4000;", text)

    def test_rejects_bounds_outside_common_janaf_range(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            case = Path(directory)
            (case / "constant").mkdir()
            (case / "constant" / "thermo.compressibleGas").write_text(
                "Tlow 200; Tcommon 1000; Thigh 5000;\n"
            )
            with self.assertRaisesRegex(ValueError, "exceed the common JANAF range"):
                apply_gas_temperature_bounds(case, 199, 4000)

    def test_bounded_enthalpy_uses_upwind_and_under_relaxation(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            case = Path(directory)
            (case / "system").mkdir()
            (case / "system" / "fvSchemes").write_text(
                "div(phi,Yi_h) Gauss multivariateSelection\n"
                "{\n    h limitedLinear 1;\n}\n"
            )
            (case / "system" / "fvSolution").write_text(
                'equations\n{\n    "(CH4|O2|H2O|CO2|h).*" 1;\n}\n'
            )
            result = apply_bounded_enthalpy_transport(case)
            self.assertEqual(result["enthalpy_convection"], "upwind")
            self.assertIn("h upwind;", (case / "system" / "fvSchemes").read_text())
            self.assertIn('"(CH4|O2|H2O|CO2|h).*" 0.7;', (case / "system" / "fvSolution").read_text())

    def test_pimple_outer_correctors_are_updated_in_the_pimple_block(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            case = Path(directory)
            (case / "system").mkdir()
            (case / "system" / "fvSolution").write_text(
                "solvers { p { tolerance 1e-6; } }\n"
                "PIMPLE\n{\n    nOuterCorrectors 1;\n    nCorrectors 2;\n}\n"
            )
            result = apply_pimple_outer_correctors(case, 2)
            self.assertEqual(result["n_outer_correctors"], 2)
            self.assertIn(
                "nOuterCorrectors 2;",
                (case / "system" / "fvSolution").read_text(),
            )

    def test_post_thermo_guard_is_portable_and_source_hashed(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            case = Path(directory)
            (case / "system").mkdir()
            (case / "system" / "controlDict").write_text(
                "application fireFoam;\nendTime 1;\n"
            )
            source = Path(__file__).resolve().parents[1] / "openfoam" / "boundedFireFoam"

            result = install_post_thermo_temperature_guard(case, source, 200, 4000)

            control = (case / "system" / "controlDict").read_text()
            copied = case / ".prepfoam" / "openfoam" / "boundedFireFoam"
            self.assertIn("application     boundedFireFoam;", control)
            self.assertIn("min         200;", control)
            self.assertIn("max         4000;", control)
            self.assertTrue((copied / "boundedFireFoam.C").is_file())
            self.assertFalse((copied / "Make" / "linux64GccDPInt32Opt").exists())
            self.assertEqual(len(result["source_sha256"]), 64)

    def test_bounded_temperature_log_audit_preserves_raw_and_corrected_evidence(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            log = Path(directory) / "solver.log"
            log.write_text(
                "Time = 1\n"
                "boundedFireFoam corrected thermo T from [180, 900] to [200, 900]\n"
                "min/max(T) = 200, 900\n"
                "Time = 2\n"
                "boundedFireFoam corrected thermo T from [150, 950] to [200, 950]\n"
                "min/max(T) = 200, 950\n"
            )

            result = audit_bounded_temperature_log(log, start_time=1.5, end_time=2.5)

            self.assertEqual(result["observed_time_range_s"], [2.0, 2.0])
            self.assertEqual(result["correction_count"], 1)
            self.assertEqual(result["minimum_raw_temperature_K"], 150.0)
            self.assertEqual(result["minimum_corrected_temperature_K"], 200.0)
            self.assertEqual(result["maximum_reported_temperature_K"], 950.0)

    def test_continuation_copies_only_declared_restart_state(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source"
            for name in ("0", "3.5", "4", "constant", "system", "processor0", "logs"):
                (source / name).mkdir(parents=True)
            (source / "0" / "T").write_text("initial")
            (source / "3.5" / "T").write_text("restart")
            (source / "4" / "T").write_text("failed-later-state")
            (source / "processor0" / "T").write_text("decomposed")
            (source / "logs" / "failed-attempt.log").write_text("negative evidence")
            (source / "constant" / "thermo.compressibleGas").write_text(
                "Tlow 200; Tcommon 1000; Thigh 5000;\n"
            )
            (source / "constant" / "fvOptions").write_text("FoamFile {}\n")
            (source / "run-manifest.json").write_text('{"variant":"parent"}\n')
            output = root / "continuation"
            result = create_continuation(source, output, "3.5", "bounded", 200, 4000)
            self.assertEqual(result["restart_time_s"], 3.5)
            self.assertTrue((output / "0" / "T").is_file())
            self.assertTrue((output / "3.5" / "T").is_file())
            self.assertFalse((output / "4").exists())
            self.assertFalse((output / "processor0").exists())
            self.assertFalse((output / "logs").exists())

    def test_continuation_rejects_missing_region_restart_fields(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source"
            (source / "0").mkdir(parents=True)
            (source / "3.5").mkdir()
            (source / "constant" / "panelRegion" / "polyMesh").mkdir(parents=True)
            (source / "constant" / "panelRegion" / "polyMesh" / "points").write_text("mesh")
            with self.assertRaisesRegex(FileNotFoundError, "panelRegion"):
                create_continuation(source, root / "continuation", "3.5", "bounded", 200, 4000)


if __name__ == "__main__":
    unittest.main()
