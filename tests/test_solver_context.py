from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from api import case as case_api
from core.physics_models import resolve_physics_models
from core.solver_context import migrate_workflow_context, resolve_solver_context


class SolverContextTests(unittest.TestCase):
    def _case(self, application: str, *, profile: str | None = None) -> Path:
        root = Path(tempfile.mkdtemp())
        (root / "system").mkdir()
        (root / "system/controlDict").write_text(f"application {application};\n")
        if profile:
            marker = root / ".prepfoam"
            marker.mkdir()
            (marker / "solver-profile.json").write_text(json.dumps({"profile": profile}))
        return root

    def test_simplefoam_loading_uses_control_dict_profile(self):
        case = self._case("simpleFoam")
        workflow = case_api._build_workflow_patch(case, {"workflow": {"solverConfig": {}}})
        self.assertEqual("simpleFoam", workflow["solver"]["application"])
        self.assertEqual("v2206", workflow["solver"]["version"])
        self.assertEqual("simpleFoam-v2206", workflow["solverConfig"]["profile"])
        self.assertNotEqual("fm-firefoam-v2306", workflow["solverConfig"]["profile"])

    def test_firefoam_loading_retains_detected_profile(self):
        case = self._case("fireFoam", profile="openfoam-firefoam-v2206")
        context = resolve_solver_context(case=case, workflow={"solverConfig": {"application": "fireFoam"}})
        self.assertEqual("fireFoam", context["solver"]["application"])
        self.assertEqual("openfoam-firefoam-v2206", context["solver"]["profile"])
        self.assertEqual("openfoam-com", context["solver"]["distribution"])

    def test_profile_only_case_migrates_without_dropping_legacy_alias(self):
        workflow = migrate_workflow_context({"solverConfig": {"profile": "pimpleFoam-v2206"}})
        self.assertEqual("pimpleFoam", workflow["solver"]["application"])
        self.assertEqual("v2206", workflow["solver"]["version"])
        self.assertEqual("pimpleFoam-v2206", workflow["solverConfig"]["profile"])
        self.assertIn("enabledModels", workflow["physics"])

    def test_dependency_conflict_and_unknown_review_resolution(self):
        resolved = resolve_physics_models(["kOmegaSST", "laminar", "new-model"])
        self.assertIn("transport.newtonian", resolved["effectiveModels"])
        self.assertIn("unknown.new-model", resolved["unknownModels"])
        self.assertTrue(resolved["conflicts"])
        self.assertTrue(resolved["needsReview"])
        self.assertIn("unknown_physics_model_requires_review", resolved["runConstraints"])

    def test_digest_is_stable_for_mapping_order(self):
        first = resolve_solver_context(
            workflow={
                "solver": {"application": "pimpleFoam", "version": "v2206", "distribution": "openfoam-com"},
                "physics": {"enabledModels": ["laminar"], "settings": {"z": 2, "a": 1}},
            }
        )
        second = resolve_solver_context(
            workflow={
                "physics": {"settings": {"a": 1, "z": 2}, "enabledModels": ["turbulence.laminar"]},
                "solver": {"distribution": "openfoam-com", "version": "v2206", "application": "pimpleFoam"},
            }
        )
        self.assertEqual(first["resolvedPhysicsContext"]["digest"], second["resolvedPhysicsContext"]["digest"])


if __name__ == "__main__":
    unittest.main()
