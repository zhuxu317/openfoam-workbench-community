from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests/fixtures/cases"
sys.path.insert(0, str(ROOT / "backend"))

from api import case as case_api
from api.solver import _registered_tutorial_fuel_inlet_errors
from core.blockmesh_import import parse_blockmesh_summary
from core.firefoam_v2306 import detect_firefoam_profile
from core.harness_context import activate_harness


def copy_fixture(root: Path, fixture: str, case_name: str | None = None) -> Path:
    source = FIXTURES / fixture
    identity = json.loads((source / ".fixture.json").read_text())
    target = root / (case_name or identity["source_basename"])
    shutil.copytree(source, target)
    return target


class CaseCharacterizationTests(unittest.TestCase):
    def test_fixture_identities_preserve_real_tutorial_names(self) -> None:
        expected = {
            "pitzdaily": "pitzDaily",
            "small-pool-fire-2d": "smallPoolFire2D",
            "burning-boxes": "burningBoxesSuppression",
            "rack-case": "rack_case",
        }
        actual = {
            fixture: json.loads((FIXTURES / fixture / ".fixture.json").read_text())[
                "source_basename"
            ]
            for fixture in expected
        }
        self.assertEqual(expected, actual)

    def test_small_pool_fire_2d_registered_inlet_contract(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            case = copy_fixture(Path(directory), "small-pool-fire-2d", "renamed_case")
            self.assertEqual([], _registered_tutorial_fuel_inlet_errors(case))

            (case / "0/CH4").write_text(
                (case / "0/CH4").read_text().replace("uniform 1.0", "uniform 0")
            )
            self.assertEqual(
                ["0/CH4: inlet value must remain non-zero"],
                _registered_tutorial_fuel_inlet_errors(case),
            )

    def test_small_pool_fire_2d_check_depends_on_source_basename_not_case_name(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            case = copy_fixture(Path(directory), "small-pool-fire-2d", "smallPoolFire2D")
            (case / "0/U").write_text(
                (case / "0/U").read_text().replace("uniform (0 0.05 0)", "uniform (0 0 0)")
            )
            before = _registered_tutorial_fuel_inlet_errors(case)
            renamed = case.with_name("renamed_pool_case")
            case.rename(renamed)
            after = _registered_tutorial_fuel_inlet_errors(renamed)
            self.assertEqual(before, after)
            self.assertEqual(["0/U: inlet value must remain non-zero"], after)

    def test_burning_boxes_profile_and_regression_phase_survive_case_rename(self) -> None:
        metadata = {
            "workflow": {
                "geometry": {},
                "solverConfig": {"application": "fireFoam"},
            }
        }
        with tempfile.TemporaryDirectory() as directory:
            case = copy_fixture(Path(directory), "burning-boxes", "renamed_burning_boxes")
            self.assertEqual("fm-firefoam-v2306", detect_firefoam_profile(case))
            workflow = case_api._build_workflow_patch(case, metadata)
            self.assertEqual("regression", workflow["solverConfig"]["fire_phase"])

    def test_burning_boxes_basename_fallback_changes_after_rename(self) -> None:
        metadata = {
            "workflow": {
                "geometry": {},
                "solverConfig": {"application": "fireFoam"},
            }
        }
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            case = copy_fixture(root, "burning-boxes")
            (case / ".prepfoam/tutorial-source.json").unlink()
            exact = case_api._build_workflow_patch(case, metadata)
            renamed = root / "renamed_burning_boxes"
            case.rename(renamed)
            changed = case_api._build_workflow_patch(renamed, metadata)
            self.assertEqual("regression", exact["solverConfig"]["fire_phase"])
            self.assertEqual("free_burn", changed["solverConfig"]["fire_phase"])

    def test_pitzdaily_topology_and_rack_detection_do_not_depend_on_case_name(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pitz = copy_fixture(root, "pitzdaily", "renamed_pitz")
            summary = parse_blockmesh_summary(pitz / "system/blockMeshDict")
            self.assertEqual((22, 5), (summary["vertex_count"], summary["block_count"]))
            self.assertEqual(
                ["inlet", "outlet", "upperWall", "lowerWall", "frontAndBack"],
                [patch["name"] for patch in summary["patches"]],
            )

            rack = copy_fixture(root, "rack-case", "renamed_rack")
            selected = activate_harness(
                rack,
                stage="geometry",
                evidence=(rack / "freeform.scad").read_text() + " rack storage fire",
            )
            self.assertEqual("rack-fire-engineering", selected["harness_id"])


if __name__ == "__main__":
    unittest.main()
