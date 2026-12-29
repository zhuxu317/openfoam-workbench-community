from __future__ import annotations

import json
import subprocess
import sys
import unittest
from collections import Counter
from dataclasses import FrozenInstanceError
from pathlib import Path
from typing import get_args

from pydantic import TypeAdapter


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from core.actions import (  # noqa: E402
    ACTION_CATALOG,
    ACTION_CATALOG_SCHEMA_VERSION,
    ACTION_GUIDE,
    DESCRIPTION_OF_KIND,
    NODE_OF_KIND,
    SECTION_OF_KIND,
    Action,
    resolve_action_support,
)
from core.solvers import DEFAULT_FIRE_PROFILE, get_solver  # noqa: E402
from api.chat import _validated_actions  # noqa: E402


SNAPSHOT = json.loads(
    (ROOT / "tests/fixtures/contracts/action-contract.characterization.json").read_text()
)
GENERATED = ROOT / "frontend/src/generated/actionCatalog.json"


class ActionCatalogContractTests(unittest.TestCase):
    def test_catalog_preserves_all_characterized_discriminators(self) -> None:
        union_kinds = sorted(
            model.model_fields["kind"].default
            for model in get_args(Action)
        )
        expected_additions = {
            'surface_regions',
            'native_startup',
            'channel_verification',
            "custom_systems",
            'resolve_settings_reference', 'read_settings_request',
            'stage_settings_proposal',
            'stage_plan_change',
            'stage_solver_review', 'accept_solver_review',
            'project_diagrams',
            'stage_status_assessment',
            'post_processing',
            'parameter_study',
            'geometry_draft',
            'apply_settings_proposal',
            'prepare_case',
            'save_case_configuration',
            'edit_case_inputs',
            "add_example_case",
            "cad.rotate",
            "cad.rename",
            "cad.set_visibility",
            "cad.validate",
            "cad.assign_patch",
            "cad.create_primitive",
            "cad.boolean_apply",
            "cad.boolean_preview",
            "cad.diff",
            "cad.extract_fluid_domain",
            "cad.export",
            "cad.edit_parameter",
            "cad.apply_parameter_edit",
            "cad.inspect",
            "cad.measure",
            "cad.select_entities",
            "cad.select_faces",
            "cad.translate",
            "cad.undo",
            "remove_example_case",
            "set_example_case_favorite",
        }
        self.assertEqual(
            set(SNAPSHOT["action_kinds"]) | expected_additions,
            set(union_kinds),
        )
        self.assertEqual(union_kinds, list(ACTION_CATALOG))
        self.assertEqual(len(SNAPSHOT["action_kinds"]) + len(expected_additions), len(ACTION_CATALOG))

    def test_catalog_definitions_are_immutable(self) -> None:
        with self.assertRaises(TypeError):
            ACTION_CATALOG["new_action"] = ACTION_CATALOG["narrate"]
        with self.assertRaises(FrozenInstanceError):
            ACTION_CATALOG["narrate"].description = "changed"
        with self.assertRaises(TypeError):
            ACTION_CATALOG["add_probe"].guide_example["name"] = "changed"

    def test_guide_and_metadata_are_derived_once_per_action(self) -> None:
        counts = Counter(row["example"]["kind"] for row in ACTION_GUIDE)
        self.assertEqual(set(ACTION_CATALOG), set(counts))
        self.assertTrue(all(count == 1 for count in counts.values()))
        self.assertEqual(
            {kind: definition.description for kind, definition in ACTION_CATALOG.items()},
            dict(DESCRIPTION_OF_KIND),
        )
        self.assertEqual(
            {kind: definition.section for kind, definition in ACTION_CATALOG.items()},
            dict(SECTION_OF_KIND),
        )
        self.assertEqual(
            {kind: definition.node_type for kind, definition in ACTION_CATALOG.items()},
            dict(NODE_OF_KIND),
        )
        adapter = TypeAdapter(Action)
        for row in ACTION_GUIDE:
            with self.subTest(action=row["example"]["kind"]):
                adapter.validate_python(row["example"])

    def test_catalog_rules_are_conditional_not_set_equality(self) -> None:
        for definition in ACTION_CATALOG.values():
            with self.subTest(action=definition.type):
                self.assertEqual(
                    definition.requires_section,
                    definition.section is not None,
                )
                if definition.requires_frontend_handler:
                    self.assertTrue(definition.frontend_handler_key)
                else:
                    self.assertIsNone(definition.frontend_handler_key)
                self.assertIn(
                    definition.execution_target,
                    {"backend_case", "frontend_ui", "frontend_navigation", "narration"},
                )
        self.assertIsNone(ACTION_CATALOG["narrate"].section)
        self.assertIsNone(ACTION_CATALOG["navigate"].node_type)
        self.assertIsNone(ACTION_CATALOG["set_viewport_mode"].node_type)
        for kind in (
            "generate_blockmesh",
            "set_blockmesh_dimensions",
            "update_probe",
            "remove_probe",
        ):
            self.assertTrue(ACTION_CATALOG[kind].requires_section)

    def test_capability_resolution_is_structured_and_conservative(self) -> None:
        profile = get_solver(DEFAULT_FIRE_PROFILE)
        self.assertIsNotNone(profile)
        supported = resolve_action_support(
            "prepare_surface_film",
            profile_id=profile.key,
            profile_capabilities=profile.capabilities,
        )
        self.assertTrue(supported.supported)
        self.assertEqual(("thermoSingleLayer",), supported.required_capabilities)

        missing = resolve_action_support(
            "prepare_surface_film",
            profile_id="profile-without-film",
            profile_capabilities=(),
        ).as_dict()
        self.assertEqual("missing_capability", missing["code"])
        self.assertEqual("profile-without-film", missing["profile_id"])
        self.assertEqual(["thermoSingleLayer"], missing["required_capabilities"])
        self.assertEqual(["thermoSingleLayer"], missing["missing_capabilities"])

        unknown = resolve_action_support(
            "not_an_action",
            profile_id=profile.key,
            profile_capabilities=profile.capabilities,
        ).as_dict()
        self.assertEqual("unsupported_action", unknown["code"])
        self.assertFalse(unknown["supported"])

    def test_generated_catalog_is_current_and_machine_independent(self) -> None:
        result = subprocess.run(
            [sys.executable, "scripts/export_action_catalog.py", "--check"],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(0, result.returncode, result.stderr)
        document = json.loads(GENERATED.read_text())
        self.assertEqual(ACTION_CATALOG_SCHEMA_VERSION, document["catalog_version"])
        rendered = GENERATED.read_text()
        self.assertNotIn(str(ROOT), rendered)
        self.assertNotIn("timestamp", rendered.lower())
        self.assertNotIn("core.actions.", rendered)
        self.assertEqual(sorted(item["type"] for item in document["actions"]), [
            item["type"] for item in document["actions"]
        ])

    def test_planner_validation_surfaces_unknown_and_missing_capability(self) -> None:
        actions, errors = _validated_actions([{"kind": "not_an_action"}], {})
        self.assertEqual([], actions)
        self.assertEqual("unsupported_action", errors[0]["code"])

        film = {"kind": "prepare_surface_film", "patches": ["wall"]}
        actions, errors = _validated_actions([film], {})
        self.assertEqual([], actions)
        self.assertEqual("missing_capability", errors[0]["code"])
        self.assertIsNone(errors[0]["profile_id"])

        workflow = {"solverConfig": {"profile": DEFAULT_FIRE_PROFILE}}
        actions, errors = _validated_actions([film], workflow)
        self.assertEqual([], errors)
        self.assertEqual("prepare_surface_film", actions[0]["kind"])

        cad = {"kind": "cad.rotate", "entity_id": "Solid_Box", "axis": [0, 0, 1], "angle_deg": 90}
        actions, errors = _validated_actions([cad], {})
        self.assertEqual([], actions)
        self.assertEqual("missing_capability", errors[0]["code"])
        self.assertIsNone(errors[0]["profile_id"])

        workflow = {"geometry": {"params": {"source": "freecad"}}}
        actions, errors = _validated_actions([cad], workflow)
        self.assertEqual([], errors)
        self.assertEqual("cad.rotate", actions[0]["kind"])
        self.assertEqual("world", actions[0]["coordinate_system"])


if __name__ == "__main__":
    unittest.main()
