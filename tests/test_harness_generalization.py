import json
import sys
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from fastapi import FastAPI
from fastapi.testclient import TestClient
from api import openscad
from api.chat import _workflow_json_for_prompt
from api.vision import SuggestedSprinklerAdd, _apply_sprinkler_profile, _annotation_geometry_context
from core import device_presets
from core.harness_context import HarnessError, activate_harness, apply_mesh_harness, compile_harness_stage, stage_prompt
from core.scene_parameters import resolve_parameters


class GeneralizationTests(unittest.TestCase):
    def test_annotation_does_not_accept_a_client_supplied_harness_as_authority(self):
        with tempfile.TemporaryDirectory() as directory:
            case = Path(directory)
            supplied = {"harness": {"harness_id": "rack-fire-engineering", "device_profiles": {}}}
            with self.assertRaises(HarnessError) as caught:
                _annotation_geometry_context(case, supplied, None, [], {})
            self.assertEqual("harness_confirmation_required", caught.exception.detail["code"])
            selected = activate_harness(case, stage="geometry", explicit_id="rack-fire-engineering")
            supplied["harness"]["version"] = "99.0.0"
            context, _, _ = _annotation_geometry_context(case, supplied, None, [], {})
            self.assertEqual(selected["version"], context["harness"]["version"])

    def test_three_domains_select_without_transferring_fire_settings(self):
        for text, identifier in [
            ("rack storage corrugated cardboard", "rack-fire-engineering"),
            ("data center server rack cold aisle", "data-center-ventilation"),
            ("urban campus terrain", "urban-microclimate"),
        ]:
            with self.subTest(identifier=identifier), tempfile.TemporaryDirectory() as directory:
                selection = activate_harness(Path(directory), stage="geometry", evidence=text)
                self.assertEqual(identifier, selection["harness_id"])
                result, _ = apply_mesh_harness(Path(directory), {
                    "solver_profile": "user-selected", "region_topology": {"user": True},
                }, [{"name": "Fuel_Example_Test", "bbox_min": [0, 0, 0], "bbox_max": [1, 1, 1]}])
                if identifier != "rack-fire-engineering":
                    self.assertEqual("user-selected", result["solver_profile"])
                    self.assertEqual({"user": True}, result["region_topology"])
                    self.assertEqual([], result["refinement_boxes"])
                    self.assertEqual({}, selection["device_profiles"])
                    self.assertNotIn("30.0", stage_prompt(selection))

    def test_rack_refinement_recipe_preserves_legacy_numbers_and_overrides(self):
        modules = [{"name": "Fuel_Cardboard_Test", "bbox_min": [0, 0, 0], "bbox_max": [2, 4, 3]}]
        with tempfile.TemporaryDirectory() as directory:
            case = Path(directory)
            result, _ = apply_mesh_harness(case, {"cell_size": .2}, modules, explicit_id="rack-fire-engineering")
            near, plume = result["refinement_boxes"]
            self.assertEqual([-0.3, -0.3, 0], near["min_corner"])
            self.assertEqual([2.3, 4.3, 3.5], near["max_corner"])
            self.assertEqual(2, near["level"])
            self.assertEqual([.4, 1.28, 3], plume["min_corner"])
            for expected, actual in zip([1.6, 2.72, 5], plume["max_corner"]):
                self.assertAlmostEqual(expected, actual)
            self.assertEqual(1, plume["level"])
            repeated, _ = apply_mesh_harness(case, result, modules)
            self.assertEqual(result["refinement_boxes"], repeated["refinement_boxes"])
            custom = {"name": "rack_near_field", "level": 1, "min_corner": [0, 0, 0], "max_corner": [1, 1, 1]}
            result, _ = apply_mesh_harness(case, {"refinement_boxes": [custom]}, modules)
            self.assertEqual(custom, result["refinement_boxes"][0])

    def test_common_generation_prompts_do_not_impose_rack_or_room_dimensions(self):
        for prompt in (openscad.SCAD_SYSTEM_PROMPT, openscad.SCAD_FROM_REFERENCES_SYSTEM_PROMPT):
            self.assertNotIn("0.05-15", prompt)
            self.assertNotIn("MICRO_GAP =", prompt)
            self.assertNotIn("Wall thickness ≥", prompt)
            self.assertNotIn("Flue space ≥", prompt)
            self.assertIn("Harness", prompt)
            self.assertIn("import", prompt)

    def test_stage_prompt_omits_other_stages_and_full_workflow_snapshot(self):
        with tempfile.TemporaryDirectory() as directory:
            selection = activate_harness(Path(directory), stage="geometry", explicit_id="urban-microclimate")
            workflow = {"geometry": {"params": {"harness": selection}}}
            original = deepcopy(workflow)
            compiled = json.loads(_workflow_json_for_prompt(workflow, 100000))
            self.assertNotIn("definition", compiled["geometry"]["params"]["harness"])
            self.assertEqual(workflow, original)
            self.assertNotIn("Assess inlet profiles", stage_prompt(selection))
            self.assertIn(selection["definition_hash"], stage_prompt(selection))

    def test_resolution_distinguishes_zero_null_missing_and_input_ownership(self):
        supplied = {"activation_time": 0, "nullable": None, "direction": [0, 0, -1]}
        result = resolve_parameters(supplied, [("canonical", {"activation_time": 1, "duration": 20}),
                                               ("harness_explicit", {"activation_time": 30, "duration": 30})])
        self.assertEqual(0, result.values["activation_time"])
        self.assertEqual(30, result.values["duration"])
        self.assertIsNone(result.values["nullable"])
        self.assertEqual("explicit_input", result.origins["activation_time"])
        self.assertEqual("harness_explicit", result.origins["duration"])
        result.values["direction"][0] = 100
        self.assertEqual(0, supplied["direction"][0])

    def test_generated_and_screenshot_defaults_stay_distinct_with_field_evidence(self):
        scene, errors = openscad._explicit_generated_scene_settings({"sprinklers": [
            {"name": "head", "position": [0, 0, 2], "direction": [0, 0, -1], "provenance": "user placement"},
        ]})
        self.assertEqual([], errors)
        generated = scene.sprinklers[0]
        self.assertEqual(1, generated.activation_time)
        self.assertEqual("generated_scene_default", generated.parameter_origins["activation_time"])
        screenshot = SuggestedSprinklerAdd(name="head", position=[0, 0, 2], activation_time=0)
        selection = compile_harness_stage("rack-fire-engineering", "geometry")
        _apply_sprinkler_profile(screenshot, {"harness": selection})
        self.assertEqual(0, screenshot.activation_time)
        self.assertEqual(30, screenshot.duration)
        self.assertEqual("explicit_input", screenshot.parameter_origins["activation_time"])
        self.assertTrue(screenshot.parameter_origins["duration"].startswith("harness_explicit:"))
        restored = openscad.GeneratedSceneSettings.model_validate(scene.model_dump())
        self.assertEqual(generated.parameter_origins, restored.sprinklers[0].parameter_origins)

    def test_preset_endpoint_validates_data_and_reports_invalid_file(self):
        app = FastAPI()
        app.include_router(openscad.router)
        with TestClient(app) as client:
            response = client.get("/openscad/device-presets")
            self.assertEqual(200, response.status_code)
            presets = response.json()["presets"]
            self.assertEqual(["water_mist", "rack_k160", "generic"], [p["id"] for p in presets])
            self.assertEqual(210, presets[0]["defaults"]["activation_time"])
            self.assertEqual(.418 / 9, presets[0]["defaults"]["mass_flow_rate"])
            with tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / "invalid.json"
                path.write_text('{"schema_version": 99}')
                with patch.object(device_presets, "PRESETS_PATH", path):
                    response = client.get("/openscad/device-presets")
                self.assertEqual(422, response.status_code)
                self.assertEqual("invalid_device_presets", response.json()["detail"]["code"])

    def test_preset_cannot_encode_executable_or_unknown_device_fields(self):
        value = device_presets.load_device_presets()
        value.pop("definition_hash")
        for field in ("__import__", "shell", "python", "temperature_typo"):
            bad = deepcopy(value)
            bad["presets"][0]["defaults"][field] = "untrusted"
            with self.assertRaises(ValueError):
                device_presets.PresetCollection.model_validate(bad)
