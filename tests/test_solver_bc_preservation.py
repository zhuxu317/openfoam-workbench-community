from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from api.solver import (
    _boundary_radiation_errors,
    _preserve_solver_boundary_fields,
    _registered_tutorial_fuel_inlet_errors,
    _requested_patch_type_changes,
    residuals_by_case,
)
from core.solver_log import downsample_residuals


BOUNDARY = """FoamFile
{
    class polyBoundaryMesh;
}
3
(
    base
    {
        type patch;
        nFaces 10;
        startFace 20;
    }
    inlet
    {
        type patch;
        nFaces 2;
        startFace 30;
    }
    frontAndBack
    {
        type empty;
        nFaces 20;
        startFace 32;
    }
)
"""

FIELD = """FoamFile
{
    class volScalarField;
}
internalField uniform 0;
boundaryField
{
    base
    {
        type zeroGradient;
    }
    inlet
    {
        type fixedValue;
        value uniform 1;
    }
    frontAndBack
    {
        type empty;
    }
}
"""


class SolverBoundaryPreservationTests(unittest.TestCase):
    def case(self, root: Path) -> Path:
        (root / "constant/polyMesh").mkdir(parents=True)
        (root / "0").mkdir()
        (root / "constant/polyMesh/boundary").write_text(BOUNDARY)
        (root / "constant/polyMesh/owner").write_text(
            "FoamFile\n{\n    note \"nPoints: 1 nCells: 1 nFaces: 1 nInternalFaces: 0\";\n}\n"
        )
        for field in ("U", "T", "p", "p_rgh"):
            (root / "0" / field).write_text(FIELD)
        return root

    def test_redundant_catalog_types_preserve_tutorial_boundary_fields(self) -> None:
        with tempfile.TemporaryDirectory(prefix="prepfoam-preserve-bcs-") as raw:
            case = self.case(Path(raw))
            catalog = {"base": "patch", "inlet": "patch", "frontAndBack": "empty"}

            changes = _requested_patch_type_changes(case, catalog)
            self.assertEqual({}, changes)
            self.assertTrue(_preserve_solver_boundary_fields(case, changes))

    def test_real_mesh_type_override_requires_boundary_field_rewrite(self) -> None:
        with tempfile.TemporaryDirectory(prefix="prepfoam-change-bcs-") as raw:
            case = self.case(Path(raw))
            overrides = {"base": "wall", "inlet": "patch", "frontAndBack": "empty"}

            changes = _requested_patch_type_changes(case, overrides)
            self.assertEqual({"base": "wall"}, changes)
            self.assertFalse(_preserve_solver_boundary_fields(case, changes))

    def test_registered_small_pool_rejects_a_zeroed_fuel_inlet(self) -> None:
        with tempfile.TemporaryDirectory(prefix="prepfoam-small-pool-contract-") as raw:
            case = Path(raw)
            (case / ".prepfoam").mkdir()
            (case / "0").mkdir()
            (case / ".prepfoam/tutorial-source.json").write_text(
                '{"source_path":"/tutorials/combustion/fireFoam/LES/smallPoolFire2D"}'
            )
            (case / "0/U").write_text(
                "boundaryField\n{\n    inlet\n    {\n"
                "        type pressureInletOutletVelocity;\n"
                "        value uniform (0 0 0);\n    }\n}\n"
            )
            (case / "0/CH4").write_text(
                "boundaryField\n{\n    inlet\n    {\n"
                "        type inletOutlet;\n"
                "        value uniform 0;\n    }\n}\n"
            )

            errors = _registered_tutorial_fuel_inlet_errors(case)

            self.assertIn("0/U: inlet must remain fixedValue", errors)
            self.assertIn("0/CH4: inlet must remain fixedValue", errors)

    def test_registered_small_pool_accepts_the_authored_fuel_inlet(self) -> None:
        with tempfile.TemporaryDirectory(prefix="prepfoam-small-pool-contract-ok-") as raw:
            case = Path(raw)
            (case / ".prepfoam").mkdir()
            (case / "0").mkdir()
            (case / ".prepfoam/tutorial-source.json").write_text(
                '{"source_path":"/tutorials/combustion/fireFoam/LES/smallPoolFire2D"}'
            )
            (case / "0/U").write_text(
                "boundaryField\n{\n    inlet\n    {\n"
                "        type fixedValue;\n"
                "        value uniform (0 0.05 0);\n    }\n}\n"
            )
            (case / "0/CH4").write_text(
                "boundaryField\n{\n    inlet\n    {\n"
                "        type fixedValue;\n"
                "        value uniform 1;\n    }\n}\n"
            )

            self.assertEqual([], _registered_tutorial_fuel_inlet_errors(case))

    def test_radiation_contract_reports_a_new_unconfigured_wall(self) -> None:
        with tempfile.TemporaryDirectory(prefix="prepfoam-radiation-contract-") as raw:
            case = self.case(Path(raw))
            boundary = case / "constant/polyMesh/boundary"
            boundary.write_text(BOUNDARY.replace(
                "frontAndBack\n    {",
                "CeilingBlockWall\n    {\n"
                "        type wall;\n"
                "        nFaces 4;\n"
                "        startFace 32;\n"
                "    }\n"
                "    frontAndBack\n    {",
            ).replace("\n3\n(", "\n4\n("))
            (case / "constant/radiationProperties").write_text(
                "radiationModel fvDOM;\n"
            )
            (case / "constant/boundaryRadiationProperties").write_text(
                "base\n{\n    type lookup;\n}\n"
                "inlet\n{\n    type lookup;\n}\n"
            )

            errors = _boundary_radiation_errors(case)

            self.assertEqual(1, len(errors))
            self.assertIn("CeilingBlockWall", errors[0])

    def test_radiation_contract_accepts_all_physical_patches(self) -> None:
        with tempfile.TemporaryDirectory(prefix="prepfoam-radiation-contract-ok-") as raw:
            case = self.case(Path(raw))
            (case / "constant/radiationProperties").write_text(
                "radiationModel fvDOM;\n"
            )
            (case / "constant/boundaryRadiationProperties").write_text(
                "base\n{\n    type lookup;\n}\n"
                "inlet\n{\n    type lookup;\n}\n"
            )

            self.assertEqual([], _boundary_radiation_errors(case))

    def test_case_reattach_returns_persistent_job_before_first_timestep(self) -> None:
        with tempfile.TemporaryDirectory(prefix="prepfoam-case-reattach-") as raw:
            case = Path(raw)
            log = case / "log.solver.txt"
            log.write_text("[stage] preparing solver\n")
            record = SimpleNamespace(
                id="solver-job-1",
                status="running",
                return_code=None,
                error=None,
                started_at=123.0,
                recovered_at=124.0,
                log_path=str(log),
                extra={"application": "fireFoam", "n_procs": 4},
            )
            with (
                patch("api.solver._case_under_root", return_value=case),
                patch("api.solver.jobs.latest_for_case", return_value=record),
            ):
                payload = residuals_by_case(str(case))

            self.assertEqual("solver-job-1", payload["job_id"])
            self.assertEqual("running", payload["status"])
            self.assertEqual(0, payload["n_steps"])
            self.assertEqual(4, payload["n_procs"])

    def test_residual_downsampling_keeps_history_endpoints(self) -> None:
        steps = [{"time": float(index)} for index in range(100)]

        sampled = downsample_residuals(steps, 2)

        self.assertEqual(3, len(sampled))
        self.assertEqual(0.0, sampled[0]["time"])
        self.assertEqual(99.0, sampled[-1]["time"])
