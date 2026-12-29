from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
FIXTURE_ROOT = ROOT / "tests/fixtures/cases"
RUN_INSTALLED_TUTORIAL_TESTS = (
    os.environ.get("PREPFOAM_RUN_INSTALLED_TUTORIAL_TESTS") == "1"
)

from core.actions import SetPhysicsMeshPlanAction, SetSolverAction
from core.fire_acceptance import evaluate_source_off_gate, suppression_gate_status
from core.firefoam_v2306 import (
    _is_reference_tutorial,
    audit_fm_v2306_case,
    detect_firefoam_profile,
    surface_film_interface_audit,
    write_mesh_plan,
)
from core.solvers import (
    DEFAULT_FIRE_PROFILE,
    FM_CHARRING_RACK_BUNDLE,
    FM_V2306_TUTORIAL,
    LEGACY_FIRE_PROFILE,
    get_solver,
)
from api import solver as solver_api


class FireFoamV2306ProfileTests(unittest.TestCase):
    @staticmethod
    def _write_boundary(path: Path, patches: list[dict]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        rows = []
        start = 0
        for patch_row in patches:
            mapping = ""
            if patch_row.get("sample_region"):
                mapping = (
                    f"        sampleRegion {patch_row['sample_region']};\n"
                    f"        samplePatch {patch_row['sample_patch']};\n"
                )
            rows.append(
                f"    {patch_row['name']}\n    {{\n"
                f"        type {patch_row.get('type', 'wall')};\n"
                f"        nFaces {patch_row['faces']};\n"
                f"        startFace {start};\n{mapping}    }}"
            )
            start += patch_row["faces"]
        path.write_text(f"{len(rows)}\n(\n{chr(10).join(rows)}\n)\n")

    def test_stock_is_the_default_and_fm_remains_an_unavailable_audit_record(self) -> None:
        profile = get_solver("fireFoam")
        self.assertIsNotNone(profile)
        self.assertEqual(profile.key, LEGACY_FIRE_PROFILE)
        self.assertEqual(profile.openfoam_version, "v2206")
        archived=get_solver(DEFAULT_FIRE_PROFILE)
        self.assertIn(FM_CHARRING_RACK_BUNDLE, archived.atomic_bundles)
        self.assertFalse(archived.available())

    def test_legacy_case_without_fm_tokens_stays_v2206(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            case = Path(directory)
            (case / "constant").mkdir()
            (case / "constant/pyrolysisZones").write_text("pyrolysisModel reactingOneDim;\n")
            self.assertEqual(detect_firefoam_profile(case), LEGACY_FIRE_PROFILE)

    def test_offline_burning_boxes_fixture_parses_profile_regions_and_film(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            case = Path(directory) / "renamed_reference_case"
            shutil.copytree(FIXTURE_ROOT / "burning-boxes", case)

            self.assertEqual(DEFAULT_FIRE_PROFILE, detect_firefoam_profile(case))
            self.assertTrue(_is_reference_tutorial(case))
            result = surface_film_interface_audit(case)

        self.assertTrue(result["carrier_complete"])
        self.assertTrue(result["three_way_complete"])
        self.assertEqual(48, result["film_mapped_faces"])
        self.assertEqual("solidFuelRegion", result["interfaces"][0]["solid_region"])

    def test_reference_tutorial_identity_depends_on_provenance_after_rename(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            case = root / "burningBoxesSuppression"
            shutil.copytree(FIXTURE_ROOT / "burning-boxes", case)
            self.assertTrue(_is_reference_tutorial(case))

            (case / ".prepfoam/tutorial-source.json").unlink()
            self.assertFalse(_is_reference_tutorial(case))
            renamed = root / "renamed_burning_boxes"
            case.rename(renamed)
            self.assertFalse(_is_reference_tutorial(renamed))

    def test_incomplete_case_fails_before_it_can_claim_fm_readiness(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            result = audit_fm_v2306_case(Path(directory))
            self.assertFalse(result["passed"])
            self.assertIn("model:constant/pyrolysisZones", result["failures"])
            self.assertIn("coupling:gas-solid", result["failures"])

    def test_three_way_film_interface_mismatch_is_blocking(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            case = Path(directory)
            self._write_boundary(case / "constant/polyMesh/boundary", [{
                "name": "cardboardXp", "type": "mappedWall", "faces": 18610,
                "sample_region": "cardboardXpRegion", "sample_patch": "cardboardXp",
            }])
            self._write_boundary(case / "constant/filmRegion/polyMesh/boundary", [{
                "name": "filmToXp", "type": "mappedWall", "faces": 18610,
                "sample_region": "region0", "sample_patch": "cardboardXp",
            }])
            self._write_boundary(case / "constant/cardboardXpRegion/polyMesh/boundary", [{
                "name": "cardboardXp", "type": "mappedWall", "faces": 18612,
                "sample_region": "region0", "sample_patch": "cardboardXp",
            }])

            result = surface_film_interface_audit(case)

        self.assertTrue(result["carrier_complete"])
        self.assertFalse(result["three_way_complete"])
        self.assertEqual(result["interfaces"][0]["solid_faces"], 18612)
        self.assertFalse(result["interfaces"][0]["solid_match"])

    def test_case_specific_physics_mesh_plan_is_machine_readable(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            case = Path(directory)
            result = write_mesh_plan(case, [{
                "name": "pilot_zone",
                "zone_type": "ignitor_inlet",
                "target_cell_size_m": 0.025,
                "smallest_feature_m": 0.05,
                "patches": ["Pilot_Inlet"],
                "bounds": [[-0.1, -0.1, 0], [0.1, 0.1, 0.3]],
                "provenance": "case inlet diameter",
            }])
            self.assertTrue(result["complete"])
            payload = json.loads((case / ".prepfoam/physics-mesh-plan.json").read_text())
            self.assertEqual(payload["zones"][0]["target_cell_size_m"], 0.025)
            self.assertIn("tutorial dimensions are not defaults", payload["scope"])

    def test_copilot_actions_carry_profile_bundle_and_mesh_evidence(self) -> None:
        solver = SetSolverAction(
            application="fireFoam",
            solver_profile=DEFAULT_FIRE_PROFILE,
            capability_bundle=FM_CHARRING_RACK_BUNDLE,
        )
        self.assertEqual(solver.solver_profile, DEFAULT_FIRE_PROFILE)
        plan = SetPhysicsMeshPlanAction(zones=[{
            "name": "plume",
            "zone_type": "fire_plume",
            "target_cell_size_m": 0.05,
            "bounds": [[-0.5, -0.5, 0], [0.5, 0.5, 4]],
            "provenance": "rack plume envelope",
        }])
        self.assertEqual(plan.zones[0].zone_type, "fire_plume")

    def test_source_off_gate_uses_measured_hrr_and_declared_cutoff(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            free_burn = root / "free"
            suppression = root / "suppression"
            hrr = free_burn / "postProcessing/HRR/0/volFieldValue.dat"
            hrr.parent.mkdir(parents=True)
            hrr.write_text("# time HRR\n29 100000\n30 100000\n35 80000\n40 70000\n")
            (free_burn / ".prepfoam_sources.json").write_text(json.dumps({
                "sources": [{"name": "pilot", "enabled": True, "start_time": 0, "duration": 30}],
            }))
            result = evaluate_source_off_gate(
                free_burn,
                suppression,
                pilot_off_time_s=30,
                evaluation_end_time_s=40,
                minimum_mean_hrr_w=70000,
                minimum_final_hrr_w=60000,
                minimum_retention_fraction=0.6,
                provenance="test acceptance contract",
            )
            self.assertEqual(result["status"], "passed")
            self.assertAlmostEqual(result["metrics"]["retention_fraction"], 0.7)
            self.assertTrue(suppression_gate_status(suppression)["passed"])

    def test_retired_fm_request_is_rejected_before_job_creation(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            case = Path(directory)
            mesh = case / "constant/polyMesh"
            mesh.mkdir(parents=True)
            (mesh / "points").write_text("0()\n")
            request = solver_api.SolverRequest(
                case_path=str(case),
                solver_profile=DEFAULT_FIRE_PROFILE,
                capability_bundle=FM_CHARRING_RACK_BUNDLE,
                fire_phase="free_burn",
            )
            with (
                patch.object(solver_api, "validate_case_path", return_value=case),
                patch.object(solver_api.jobs, "new") as new_job,
            ):
                with self.assertRaises(HTTPException) as error:
                    solver_api._start_solver_job(request, validation_only=True)
            self.assertEqual(error.exception.status_code, 422)
            self.assertIn('retired',error.exception.detail)
            new_job.assert_not_called()


@unittest.skipUnless(
    RUN_INSTALLED_TUTORIAL_TESTS,
    "set PREPFOAM_RUN_INSTALLED_TUTORIAL_TESTS=1 to audit the installed FM tutorial",
)
class FireFoamV2306InstalledTutorialTests(unittest.TestCase):
    def test_archived_profile_remains_unavailable_even_with_installed_tutorial(self) -> None:
        profile = get_solver(DEFAULT_FIRE_PROFILE)
        self.assertIsNotNone(profile)
        self.assertFalse(profile.available())

    def test_completed_reference_tutorial_satisfies_atomic_bundle(self) -> None:
        result = audit_fm_v2306_case(FM_V2306_TUTORIAL)
        self.assertTrue(result["passed"], result["failures"])
        self.assertEqual(result["mesh"]["gas"]["cells"], 115352)
        self.assertEqual(result["mesh"]["filmRegion"]["cells"], 18800)
        self.assertEqual(result["mesh"]["solidFuelRegion"]["cells"], 376000)
        self.assertEqual(
            result["checks"][-2]["detail"]["cells_per_coupled_face"], 20.0
        )


if __name__ == "__main__":
    unittest.main()
