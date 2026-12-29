from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import HTTPException


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from api import openscad
from api.openscad import (
    GenerateRequest,
    GeneratedIgnitor,
    GeneratedInitialRegion,
    GeneratedProbe,
    GeneratedSprinkler,
    _generated_scene_settings,
)
from api.vision import (
    SuggestedInitialRegion,
    SuggestedProbeAdd,
    SuggestedSprinklerAdd,
    _apply_sprinkler_profile,
)
from core.actions import AddIcRegionAction, AddProbeAction, AddSprinklerAction
from core.harness_context import compile_harness_stage


SNAPSHOT = json.loads(
    (ROOT / "tests/fixtures/contracts/scene-defaults.characterization.json").read_text()
)["classification"]


class SceneDefaultsCharacterizationTests(unittest.TestCase):
    def test_canonical_action_defaults_and_explicit_zero_are_distinct(self) -> None:
        missing = AddSprinklerAction(name="head", position=[0, 0, 3])
        explicit_zero = AddSprinklerAction(
            name="head", position=[0, 0, 3], activation_time=0
        )
        self.assertEqual(
            SNAPSHOT["canonical_system"]["sprinkler_activation_time_s"],
            missing.activation_time,
        )
        self.assertEqual(0, explicit_zero.activation_time)
        self.assertIn("activation_time", explicit_zero.model_fields_set)
        self.assertNotIn("activation_time", missing.model_fields_set)
        self.assertEqual(
            SNAPSHOT["canonical_system"]["probe_fields"],
            AddProbeAction(name="probe", position=[0, 0, 0]).fields,
        )
        self.assertEqual(
            SNAPSHOT["canonical_system"]["initial_region_field_values"],
            AddIcRegionAction(name="region").field_values,
        )

    def test_ai_freeform_and_generated_scene_parser_share_model_defaults(self) -> None:
        sprinkler = GeneratedSprinkler(name="head", position=(0, 0, 3))
        zero = GeneratedSprinkler(name="zero", position=(0, 0, 3), activation_time=0)
        ignitor = GeneratedIgnitor(
            name="pilot",
            position=(0, 0, 0.2),
            parent_patch="Fuel_Cardboard",
        )
        probe = GeneratedProbe(name="probe", position=(0, 0, 1))
        region = GeneratedInitialRegion(sphere_center=(0, 0, 0.2))
        self.assertEqual(
            SNAPSHOT["ai_freeform"]["sprinkler_activation_time_s"],
            sprinkler.activation_time,
        )
        self.assertEqual(0, zero.activation_time)
        self.assertEqual(
            SNAPSHOT["ai_freeform"]["ignitor_duration_s"], ignitor.duration
        )
        self.assertEqual(SNAPSHOT["ai_freeform"]["probe_fields"], probe.fields)
        self.assertEqual(
            SNAPSHOT["ai_freeform"]["initial_region_radius_m"],
            region.sphere_radius,
        )
        self.assertEqual(
            SNAPSHOT["ai_freeform"]["initial_region_field_values"],
            region.field_values,
        )

        imported = _generated_scene_settings({
            "sprinklers": [{"name": "head", "position": [0, 0, 3]}],
            "probes": [{"name": "probe", "position": [0, 0, 1]}],
            "initial_regions": [{"sphere_center": [0, 0, 0.2]}],
        })
        self.assertEqual(
            SNAPSHOT["generated_scene_parser"]["sprinkler_activation_time_s"],
            imported.sprinklers[0].activation_time,
        )
        self.assertEqual(
            SNAPSHOT["generated_scene_parser"]["probe_fields"],
            imported.probes[0].fields,
        )
        self.assertEqual(
            SNAPSHOT["generated_scene_parser"]["initial_region_radius_m"],
            imported.initial_regions[0].sphere_radius,
        )

    def test_screenshot_models_keep_their_separate_defaults(self) -> None:
        sprinkler = SuggestedSprinklerAdd(name="head", position=[0, 0, 3])
        probe = SuggestedProbeAdd(name="probe", position=[0, 0, 1])
        region = SuggestedInitialRegion(sphere_center=[0, 0, 0.2])
        self.assertEqual(
            SNAPSHOT["screenshot_ai"]["sprinkler_activation_time_s"],
            sprinkler.activation_time,
        )
        self.assertEqual(SNAPSHOT["screenshot_ai"]["probe_fields"], probe.fields)
        self.assertEqual(
            SNAPSHOT["screenshot_ai"]["initial_region_radius_m"],
            region.sphere_radius,
        )
        self.assertEqual(
            SNAPSHOT["screenshot_ai"]["initial_region_field_values"],
            region.field_values,
        )

    def test_rack_values_are_explicit_harness_scenario_values(self) -> None:
        harness = compile_harness_stage("rack-fire-engineering", "geometry")
        profiles = harness["device_profiles"]
        self.assertEqual(
            SNAPSHOT["rack_harness_explicit"]["sprinkler_activation_time_s"],
            profiles["sprinkler"]["defaults"]["activation_time"],
        )
        self.assertEqual(
            SNAPSHOT["rack_harness_explicit"]["sprinkler_duration_s"],
            profiles["sprinkler"]["defaults"]["duration"],
        )
        self.assertEqual(
            SNAPSHOT["rack_harness_explicit"]["ignitor_duration_s"],
            profiles["ignitor"]["defaults"]["duration"],
        )
        self.assertNotEqual(
            SNAPSHOT["canonical_system"]["sprinkler_activation_time_s"],
            profiles["sprinkler"]["defaults"]["activation_time"],
        )
        self.assertIn("user omits", profiles["policy"]["rule"])

    def test_screenshot_harness_fills_missing_but_preserves_explicit_zero(self) -> None:
        context = {
            "harness": compile_harness_stage("rack-fire-engineering", "geometry")
        }
        missing = SuggestedSprinklerAdd(name="missing", position=[0, 0, 3])
        explicit_zero = SuggestedSprinklerAdd(
            name="zero",
            position=[0, 0, 3],
            activation_time=0,
        )
        _apply_sprinkler_profile(missing, context)
        _apply_sprinkler_profile(explicit_zero, context)

        self.assertEqual(
            SNAPSHOT["rack_harness_explicit"]["sprinkler_activation_time_s"],
            missing.activation_time,
        )
        self.assertEqual(0, explicit_zero.activation_time)
        self.assertEqual("illustrative_default", missing.parameter_status)
        self.assertEqual("illustrative_default", explicit_zero.parameter_status)

    def test_invalid_devices_reject_the_scene_without_partial_success(self) -> None:
        raw = {
            "sprinklers": [
                {
                    "name": "bad_head",
                    "position": ["not-a-coordinate", 0, 3],
                    "direction": [0, 0, -1],
                    "provenance": "user placement",
                },
                {
                    "name": "good_head",
                    "position": [0, 0, 3],
                    "direction": [0, 0, -1],
                    "provenance": "user placement",
                },
            ],
            "ignitors": [
                {
                    "name": "bad_pilot",
                    "position": [0, 0, 0.2],
                    "direction": [0, 0, 1],
                    "parent_patch": "invalid-parent",
                    "provenance": "user placement",
                },
                {
                    "name": "good_pilot",
                    "position": [0, 0, 0.2],
                    "direction": [0, 0, 1],
                    "parent_patch": "Fuel_Cardboard",
                    "provenance": "user placement",
                },
            ],
            "probes": [
                {
                    "name": "bad_probe",
                    "position": [0, "not-a-coordinate", 1],
                    "fields": ["T"],
                    "provenance": "user placement",
                },
                {
                    "name": "good_probe",
                    "position": [0, 0, 1],
                    "fields": ["T"],
                    "provenance": "user placement",
                },
            ],
        }
        settings, rejections = openscad._explicit_generated_scene_settings(raw)
        self.assertEqual(["bad_head", "bad_pilot", "bad_probe"], [item["name"] for item in rejections])
        self.assertTrue(all(item["code"] == "invalid_device" for item in rejections))
        self.assertEqual([], settings.sprinklers)
        self.assertEqual([], settings.ignitors)
        self.assertEqual([], settings.probes)

    def test_generate_rejects_invalid_batch_without_geometry_or_device_success(self) -> None:
        scene = {
            "sprinklers": [
                {
                    "name": "bad_head",
                    "position": ["not-a-coordinate", 0, 3],
                    "direction": [0, 0, -1],
                    "provenance": "user placement",
                },
                {
                    "name": "good_head",
                    "position": [0, 0, 3],
                    "direction": [0, 0, -1],
                    "provenance": "user placement",
                },
            ],
            "ignitors": [
                {
                    "name": "bad_pilot",
                    "position": [0, 0, 0.2],
                    "direction": [0, 0, 1],
                    "parent_patch": "invalid-parent",
                    "provenance": "user placement",
                },
                {
                    "name": "good_pilot",
                    "position": [0, 0, 0.2],
                    "direction": [0, 0, 1],
                    "parent_patch": "Fuel_Cardboard",
                    "provenance": "user placement",
                },
            ],
            "probes": [
                {
                    "name": "bad_probe",
                    "position": [0, "not-a-coordinate", 1],
                    "fields": ["T"],
                    "provenance": "user placement",
                },
                {
                    "name": "good_probe",
                    "position": [0, 0, 1],
                    "fields": ["T"],
                    "provenance": "user placement",
                },
            ],
        }
        raw = json.dumps(
            {
                "narration": "Applied the requested scene devices.",
                "scad_code": "module Box() { cube([1, 1, 1]); }\nBox();",
                "scene_settings": scene,
            }
        )
        provider = SimpleNamespace(
            name="test",
            default_model="test",
            complete=lambda *args, **kwargs: raw,
        )
        with tempfile.TemporaryDirectory() as directory:
            case = Path(directory)
            before = sorted(path.relative_to(case).as_posix() for path in case.rglob("*"))
            request = GenerateRequest(prompt="add devices", case_path=str(case))
            with (
                patch.object(openscad, "get_provider", return_value=provider),
                patch.object(openscad, "_case_dir", return_value=case),
                patch.object(openscad, "_case_reference_images", return_value=[]),
                patch.object(openscad, "_case_reference_context", return_value=""),
                patch.object(openscad, "_case_reference_count", return_value=0),
                patch.object(openscad, "activate_harness", return_value=None),
                patch.object(
                    openscad,
                    "_parameterize_scad_code",
                    side_effect=lambda code, *args, **kwargs: (code, "", False),
                ),
            ):
                with self.assertRaises(HTTPException) as caught:
                    openscad.generate_code(request)
            after = sorted(path.relative_to(case).as_posix() for path in case.rglob("*"))

        self.assertEqual(422, caught.exception.status_code)
        detail = caught.exception.detail
        self.assertEqual("scene_validation", detail["stage"])
        self.assertEqual("rejected", detail["status"])
        self.assertEqual(3, len(detail["scene_rejections"]))
        self.assertNotIn("Applied", json.dumps(detail))
        self.assertEqual(before, after)

    def test_invalid_only_scene_reports_validation_not_unchanged_geometry(self) -> None:
        raw = json.dumps({
            "narration": "Applied.",
            "scad_code": "Box();",
            "scene_settings": {
                "probes": [{
                    "name": "bad_probe",
                    "position": [0, "not-a-coordinate", 1],
                    "fields": ["T"],
                    "provenance": "user placement",
                }],
            },
        })
        provider = SimpleNamespace(
            name="test",
            default_model="test",
            complete=lambda *args, **kwargs: raw,
        )
        with tempfile.TemporaryDirectory() as directory:
            case = Path(directory)
            request = GenerateRequest(
                prompt="move probe",
                prior_scad="Box();",
                case_path=str(case),
            )
            with (
                patch.object(openscad, "get_provider", return_value=provider),
                patch.object(openscad, "_case_dir", return_value=case),
                patch.object(openscad, "_case_reference_images", return_value=[]),
                patch.object(openscad, "_case_reference_context", return_value=""),
                patch.object(openscad, "_case_reference_count", return_value=0),
                patch.object(openscad, "activate_harness", return_value=None),
                patch.object(
                    openscad,
                    "_parameterize_scad_code",
                    side_effect=lambda code, *args, **kwargs: (code, "", False),
                ),
            ):
                with self.assertRaises(HTTPException) as caught:
                    openscad.generate_code(request)

        self.assertEqual(422, caught.exception.status_code)
        self.assertEqual("scene_validation", caught.exception.detail["stage"])
        self.assertEqual("bad_probe", caught.exception.detail["scene_rejections"][0]["name"])


if __name__ == "__main__":
    unittest.main()
