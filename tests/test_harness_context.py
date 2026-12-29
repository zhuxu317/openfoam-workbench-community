from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
FIXTURE_ROOT = ROOT / "tests/fixtures/cases"

from api.openscad import (
    GenerateRequest,
    GeneratedSceneSettings,
    _explicit_generated_scene_settings,
    _mesh_module_stls,
    _module_meta,
    _prepare_harness_region_topology,
)
from api.vision import (
    SuggestedProbeRemove,
    SuggestedSprinklerAdd,
    _annotation_device_profiles,
    _annotated_ignitors,
    _apply_sprinkler_profile,
    _ignitor_marks,
    _probe_mark_operation,
    _probe_marks,
    _sprinkler_mark_operation,
)
from api.chat import _workflow_json_for_prompt
from core.harness_context import (
    activate_harness,
    apply_mesh_harness,
    compile_harness_stage,
    detect_harness,
    load_selection,
    stage_prompt,
    surface_film_plan,
)


class HarnessContextTests(unittest.TestCase):
    def test_rack_fixture_preserves_explicit_device_profile_values(self) -> None:
        identity = json.loads((FIXTURE_ROOT / "rack-case/.fixture.json").read_text())
        selection = compile_harness_stage(identity["harness_id"], "geometry")
        sprinkler = selection["device_profiles"]["sprinkler"]
        ignitor = selection["device_profiles"]["ignitor"]

        self.assertEqual(30.0, sprinkler["defaults"]["activation_time"])
        self.assertEqual(30.0, sprinkler["defaults"]["duration"])
        self.assertEqual(30.0, ignitor["defaults"]["duration"])
        self.assertEqual("illustrative_default", selection["device_profiles"]["policy"]["default_status"])
        self.assertIn("user omits", selection["device_profiles"]["policy"]["rule"])

    def test_openscad_edit_accepts_workflow_shaped_ignitors(self) -> None:
        request = GenerateRequest.model_validate({
            "prompt": "separate the cardboard boxes along y",
            "prior_scad": "module Fuel_Cardboard_BoxArray() {}",
            "prior_scene_settings": {
                "ignitors": [{
                    "name": "ignitor_southwest",
                    "patch_name": "ignitor_southwest_Inlet",
                    "patch_creation": {
                        "parent_patch": "Fuel_Cardboard_BoxArray",
                        "center": [-0.075, -0.105, 0.1407],
                        "normal": [1, 0, 0],
                        "radius": 0.0127,
                        "half_thickness": 0.01,
                    },
                    "position": [-0.075, -0.105, 0.1407],
                    "radius": 0.0127,
                    "duration": 30,
                    "target_hrr": 22500,
                    "fuel_species": "CH4",
                    "heat_of_combustion": 50000000,
                    "inlet_temperature": 300,
                }],
            },
        })

        source = request.prior_scene_settings.ignitors[0]
        self.assertEqual(source.parent_patch, "Fuel_Cardboard_BoxArray")
        self.assertEqual(source.position, (-0.075, -0.105, 0.1407))
        self.assertEqual(source.direction, (1.0, 0.0, 0.0))
        self.assertEqual(source.half_thickness, 0.01)

    def test_rack_reference_selects_stage_scoped_harness(self) -> None:
        evidence = "Rack-storage test with corrugated cardboard boxes on each pallet load."
        detected = detect_harness(evidence)

        self.assertIsNotNone(detected)
        self.assertEqual(detected["harness_id"], "rack-fire-engineering")
        self.assertGreaterEqual(detected["detection_score"], 2)

        with tempfile.TemporaryDirectory() as directory:
            case = Path(directory)
            selected = activate_harness(case, stage="geometry", evidence=evidence)
            self.assertEqual(selected["active_stage"], "geometry")
            self.assertEqual(load_selection(case)["solver_profile"], "fm-firefoam-v2306")
            self.assertIn("ACTIVE_PREPFOAM_HARNESS", stage_prompt(selected))

    def test_compiler_loads_only_the_requested_stage(self) -> None:
        mesh = compile_harness_stage("rack-fire-engineering", "mesh")
        physics = compile_harness_stage("rack-fire-engineering", "physics")

        self.assertIn("engineering_review_defaults", mesh["stage"])
        self.assertNotIn("required_parameters", mesh["stage"])
        self.assertIn("atomic package", " ".join(physics["stage"]["rules"]))
        self.assertEqual(
            physics["device_profiles"]["ignitor"]["profile_id"],
            "rack-illustrative-methane-pilot-v1",
        )

    def test_screenshot_hit_uses_harness_ignitor_profile(self) -> None:
        selection = compile_harness_stage("rack-fire-engineering", "geometry")
        context = {
            "harness": selection,
            "patches": ["Fuel_Cardboard_BoxArray", "Visual_Steel_RackSystem"],
            "existing_ignitors": [],
        }
        marks = [{
            "tool": "arrow",
            "world_points": [[0.0, 0.0, 0.2], [0.0, 0.1, 0.2]],
            "world_hits": [{
                "point": [0.0, 0.0, 0.2],
                "patch_name": "Fuel_Cardboard_BoxArray",
            }],
        }]

        ignitors, rejections = _annotated_ignitors({}, marks, context)

        self.assertEqual(rejections, [])
        self.assertEqual(len(ignitors), 1)
        self.assertEqual(ignitors[0].patch_creation["parent_patch"], "Fuel_Cardboard_BoxArray")
        self.assertEqual(ignitors[0].patch_creation["normal"], [0.0, 1.0, 0.0])
        self.assertEqual(ignitors[0].target_hrr, 10_000)
        self.assertEqual(ignitors[0].parameter_status, "illustrative_default")

    def test_overall_ignitor_intent_applies_to_unlabelled_marks(self) -> None:
        marks = [
            {"tool": "circle", "annotation": "", "world_hits": []}
            for _ in range(3)
        ]

        selected = _ignitor_marks(
            marks,
            "再创建3个点火源，位于同一高度，从而点燃这三个箱子",
        )

        self.assertEqual(len(selected), 3)
        self.assertTrue(all("点火源" in mark["annotation"] for mark in selected))

    def test_additional_ignitors_use_unique_names_and_existing_height(self) -> None:
        selection = compile_harness_stage("rack-fire-engineering", "geometry")
        context = {
            "harness": selection,
            "patches": ["Fuel_Cardboard_BoxArray", "Fuel_Wood_PalletArray"],
            "existing_ignitors": [{
                "name": "annotated_ignitor_1",
                "patch_creation": {
                    "parent_patch": "Fuel_Cardboard_BoxArray",
                    "center": [0.075, 0.15462, 0.21142],
                },
            }],
        }
        marks = [{
            "tool": "arrow",
            "world_points": [[float(index), 0.0, 0.4], [float(index), 0.1, 0.4]],
            "world_hits": [{
                "point": [float(index), 0.0, 0.4],
                "patch_name": "Fuel_Cardboard_BoxArray",
            }],
        } for index in range(3)]

        ignitors, rejections = _annotated_ignitors(
            {}, marks, context, "再创建3个点火源，位于同一高度，从而点燃这三个箱子",
        )

        self.assertEqual(rejections, [])
        self.assertEqual(len(ignitors), 3)
        self.assertEqual(len({item.name for item in ignitors}), 3)
        self.assertNotIn("annotated_ignitor_1", {item.name for item in ignitors})
        self.assertTrue(all(item.patch_creation["center"][2] == 0.21142 for item in ignitors))

    def test_cardboard_intent_rejects_pallet_hit(self) -> None:
        selection = compile_harness_stage("rack-fire-engineering", "geometry")
        context = {
            "harness": selection,
            "patches": ["Fuel_Cardboard_BoxArray", "Fuel_Wood_PalletArray"],
            "existing_ignitors": [],
        }
        marks = [{
            "tool": "circle",
            "world_hits": [{
                "point": [0.0, 0.0, 0.126],
                "patch_name": "Fuel_Wood_PalletArray",
            }],
        }]

        ignitors, rejections = _annotated_ignitors(
            {}, marks, context, "添加点火源来点燃这个纸箱",
        )

        self.assertEqual(ignitors, [])
        self.assertIn("not a cardboard surface", rejections[0])

    def test_symmetric_rack_completion_uses_existing_cardboard_parent(self) -> None:
        selection = compile_harness_stage("rack-fire-engineering", "geometry")
        context = {
            "harness": selection,
            "bounds": {"min": [-5.0, -2.5, -0.5], "max": [5.0, 2.5, 6.0]},
            "patches": ["Fuel_Cardboard_BoxArray", "Fuel_Wood_PalletArray"],
            "existing_ignitors": [{
                "name": "annotated_ignitor_1",
                "patch_name": "AnnotatedIgnitor1_Inlet",
                "enabled": True,
                "source_mode": "fuel",
                "delivery_mode": "surface_patch",
                "patch_creation": {
                    "parent_patch": "Fuel_Cardboard_BoxArray",
                    "center": [0.075, 0.15462, 0.21142],
                    "normal": [1.0, 0.0, 0.0],
                    "radius": 0.0127,
                    "half_thickness": 0.01,
                },
                "position": [0.075, 0.15462, 0.21142],
                "radius": 0.0127,
                "start_time": 0.0,
                "duration": 30.0,
                "target_hrr": 10_000.0,
                "fuel_species": "CH4",
                "heat_of_combustion": 50_000_000.0,
                "inlet_temperature": 300.0,
                "pilot_power": 0.0,
                "parameter_status": "illustrative_default",
                "profile_id": "rack-illustrative-methane-pilot-v1",
                "profile_provenance": "test profile",
            }],
        }
        pallet_marks = [{
            "tool": "circle",
            "world_hits": [{
                "point": [float(index), 0.0, 0.126],
                "patch_name": "Fuel_Wood_PalletArray",
            }],
        } for index in range(3)]
        parsed = {
            "rationale": "三者分别位于现有点火源关于y轴、x轴及原点对称的位置",
        }

        ignitors, rejections = _annotated_ignitors(
            parsed,
            pallet_marks,
            context,
            "现在已经有一个点火位置，希望再创建3个点火源点燃三个箱子",
        )

        self.assertEqual(rejections, [])
        self.assertEqual(len(ignitors), 3)
        self.assertEqual(
            [item.patch_creation["center"] for item in ignitors],
            [
                [-0.075, 0.15462, 0.21142],
                [0.075, -0.15462, 0.21142],
                [-0.075, -0.15462, 0.21142],
            ],
        )
        self.assertEqual(
            [item.patch_creation["normal"] for item in ignitors],
            [[-1.0, 0.0, 0.0], [1.0, -0.0, 0.0], [-1.0, -0.0, 0.0]],
        )
        self.assertTrue(all(
            item.patch_creation["parent_patch"] == "Fuel_Cardboard_BoxArray"
            for item in ignitors
        ))
        self.assertEqual(len({item.patch_name for item in ignitors}), 3)

    def test_screenshot_sprinkler_uses_harness_defaults(self) -> None:
        selection = compile_harness_stage("rack-fire-engineering", "geometry")
        head = SuggestedSprinklerAdd(
            name="annotated_sprinkler_1",
            position=[0.0, 0.0, 4.0],
        )

        _apply_sprinkler_profile(head, {"harness": selection})

        self.assertEqual(head.activation_time, 30)
        self.assertEqual(head.mass_flow_rate, 0.1)
        self.assertEqual(head.parameter_status, "illustrative_default")
        self.assertEqual(head.profile_id, "rack-illustrative-water-spray-v1")

    def test_new_sprinkler_height_is_an_add_operation(self) -> None:
        mark = {
            "tool": "circle",
            "annotation": (
                "add a sprinkler on top of this position, and the height is "
                "as high as the ceiling"
            ),
        }

        self.assertEqual(
            _sprinkler_mark_operation(mark, has_existing=False),
            "add",
        )
        self.assertEqual(
            _sprinkler_mark_operation(mark, has_existing=True),
            "add",
        )

    def test_sprinkler_parameter_only_mark_adds_when_scene_is_empty(self) -> None:
        mark = {
            "tool": "circle",
            "annotation": "sprinkler height is the same as the ceiling",
        }

        self.assertEqual(
            _sprinkler_mark_operation(mark, has_existing=False),
            "add",
        )
        self.assertEqual(
            _sprinkler_mark_operation(mark, has_existing=True),
            "update",
        )

    def test_device_profiles_are_empty_without_an_active_harness(self) -> None:
        self.assertEqual(_annotation_device_profiles({"harness": {}}), {})
        self.assertEqual(_annotation_device_profiles({"harness": {"device_profiles": None}}), {})

    def test_overall_probe_removal_intent_classifies_unlabelled_marks(self) -> None:
        marks = [{"tool": "circle", "annotation": "", "world_points": [[1, 2, 3]]}]

        selected = _probe_marks(marks, "remove these probes around the sprinkler")

        self.assertEqual(len(selected), 1)
        self.assertEqual(_probe_mark_operation(selected[0]), "remove")
        self.assertEqual(SuggestedProbeRemove(target_name="oxygen_1").operation, "remove")

    def test_compact_planner_context_keeps_all_device_names_before_large_geometry(self) -> None:
        workflow = {
            "geometry": {
                "params": {
                    "source_text": "x" * 40_000,
                    "modules": [{
                        "name": "Concrete_Ceiling",
                        "bbox_min": [0, 0, 7.62],
                        "bbox_max": [10, 10, 7.68],
                    }],
                },
            },
            "suppression": {
                "sprinklers": [
                    {"name": f"head_{index}", "position": [index, 1, 7.57]}
                    for index in range(9)
                ],
            },
            "monitors": {
                "probes": [{"name": "probe_1", "position": [1, 1, 1], "fields": ["T"]}],
            },
        }

        prompt = _workflow_json_for_prompt(workflow, 16_000)

        self.assertIn('"head_8"', prompt)
        self.assertIn('"probe_1"', prompt)
        self.assertIn('"Concrete_Ceiling"', prompt)

    def test_surface_film_plan_resolves_current_receiver_patches(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            case = Path(directory)
            activate_harness(
                case,
                stage="physics",
                explicit_id="rack-fire-engineering",
            )
            plan = surface_film_plan(case, [
                "Fuel_Cardboard_BoxArray",
                "Fuel_Wood_PalletArray",
                "Visual_Steel_RackSystem",
                "walls",
            ])
            directional = surface_film_plan(case, [
                "solidFuel",
                "region0_to_solidFuelRegion_solidFuel",
            ])

        self.assertEqual(plan["profile_id"], "fm-v2306-rack-surface-film-v1")
        self.assertEqual(plan["patches"], ["Fuel_Cardboard_BoxArray"])
        self.assertEqual(plan["meshing_strategy"], "single_zone")
        self.assertEqual(plan["thickness"], 0.001)
        self.assertTrue(plan["include_in_mesh_job"])
        self.assertIsNone(plan["conformal_meshing_strategy"])

        self.assertEqual(directional["meshing_strategy"], "single_zone")
        self.assertEqual(len(directional["patches"]), 2)

    def test_mesh_policy_excludes_visual_modules_and_adds_physics_zones(self) -> None:
        modules = [
            {
                "name": "Fuel_Cardboard_BoxArray",
                "bbox_min": [-3.5, -1.1, 0.13],
                "bbox_max": [3.5, 1.1, 4.2],
            },
            {
                "name": "Fuel_Wood_PalletArray",
                "bbox_min": [-3.55, -1.15, 0.0],
                "bbox_max": [3.55, 1.15, 3.2],
            },
            {
                "name": "Visual_Steel_RackSystem",
                "bbox_min": [-3.7, -1.3, 0.0],
                "bbox_max": [3.7, 1.3, 4.4],
            },
        ]
        params = {
            "cell_size": 0.2,
            "mesh_strategy": "fine",
            "check_mesh_mode": "full",
            "min_refinement_cells": 42,
            "surface_levels": {"Visual_Steel_RackSystem": [3, 4]},
            "refinement_boxes": [],
            "pad_z_top": 2.0,
        }
        with tempfile.TemporaryDirectory() as directory:
            updated, selection = apply_mesh_harness(
                Path(directory), params, modules,
                explicit_id="rack-fire-engineering",
            )

        self.assertEqual(selection["active_stage"], "mesh")
        self.assertEqual(updated["solver_profile"], "fm-firefoam-v2306")
        self.assertEqual(updated["mesh_strategy"], "fine")
        self.assertEqual(updated["check_mesh_mode"], "full")
        self.assertEqual(updated["min_refinement_cells"], 42)
        self.assertTrue(updated["surface_snap"])
        self.assertEqual(updated["mesh_backend"], "snappy")
        self.assertEqual(updated["mesh_backend_source"], "harness_required")
        self.assertEqual(
            updated["region_topology"]["solid_region"],
            "solidFuelRegion",
        )
        self.assertEqual(updated["conformal_contact_tolerance"], 0.005)
        self.assertTrue(selection["mesh_defaults"]["surface_snap"])
        self.assertNotIn("Visual_Steel_RackSystem", updated["surface_levels"])
        self.assertEqual(
            {row["name"] for row in updated["refinement_boxes"]},
            {"rack_near_field", "rack_plume"},
        )

    def test_required_rack_backend_overrides_stale_conformal_selection(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            updated, _ = apply_mesh_harness(
                Path(directory),
                {"cell_size": 0.2, "mesh_backend": "rack_conformal"},
                [{
                    "name": "Fuel_Cardboard_BoxArray",
                    "bbox_min": [0.0, 0.0, 0.0],
                    "bbox_max": [1.0, 1.0, 1.0],
                }],
                explicit_id="rack-fire-engineering",
            )

        self.assertEqual(updated["mesh_backend"], "snappy")
        self.assertEqual(updated["mesh_backend_override"]["requested"], "rack_conformal")

    def test_tutorial_native_topology_merges_cardboard_and_builds_shared_zone(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            case = Path(directory)
            mesh = case / "constant/polyMesh"
            mesh.mkdir(parents=True)
            boundary = mesh / "boundary"
            boundary.write_text("""FoamFile\n{\n}\n2\n(\n    Fuel_Cardboard_A\n    {\n        type wall;\n        nFaces 4;\n        startFace 0;\n    }\n    Fuel_Cardboard_B\n    {\n        type wall;\n        nFaces 6;\n        startFace 4;\n    }\n)\n""")
            commands = []

            def run(command, **_kwargs):
                shell = command[-1]
                commands.append(shell)
                if "createPatch" in shell:
                    boundary.write_text("""FoamFile\n{\n}\n1\n(\n    solidFuel\n    {\n        type wall;\n        nFaces 10;\n        startFace 0;\n    }\n)\n""")
                elif "topoSet" in shell:
                    (mesh / "faceZones").write_text("""FoamFile\n{\n}\n1\n(\n    solidFuel\n    {\n        type faceZone;\n    }\n)\n""")
                output = "cells: 20\nMesh OK.\n" if "checkMesh" in shell else "End\n"
                return SimpleNamespace(returncode=0, stdout=output, stderr="")

            with patch("api.openscad.subprocess.run", side_effect=run):
                result = _prepare_harness_region_topology(case, {
                    "openfoam_bashrc": "/opt/OpenFOAM/etc/bashrc",
                    "check_mesh_mode": "full",
                    "region_topology": {
                        "profile": "tutorial_native_single_solid",
                        "carrier_patch_prefixes": ["Fuel_Cardboard"],
                        "merged_carrier_patch": "solidFuel",
                        "shared_face_zone": "solidFuel",
                        "required_case_parameters": [
                            "commodity_thickness_m", "solid_normal_layers",
                        ],
                    },
                })

        self.assertEqual(result["source_patches"], ["Fuel_Cardboard_A", "Fuel_Cardboard_B"])
        self.assertEqual(result["solid_region_status"], "pending_case_parameters")
        self.assertTrue(any("createPatch" in command for command in commands))
        self.assertTrue(any("topoSet" in command for command in commands))

    def test_visual_role_is_well_formed_but_not_meshed(self) -> None:
        visual = Path("rack.stl")
        fuel = Path("boxes.stl")
        self.assertEqual(_module_meta("Visual_Steel_RackSystem")["role"], "Visual")
        self.assertTrue(_module_meta("Visual_Steel_RackSystem")["well_formed"])
        self.assertEqual(
            _mesh_module_stls([
                ("Visual_Steel_RackSystem", visual),
                ("Fuel_Cardboard_BoxArray", fuel),
            ]),
            [("Fuel_Cardboard_BoxArray", fuel)],
        )

    def test_reference_scene_keeps_positioned_partial_sprinkler(self) -> None:
        settings, rejections = _explicit_generated_scene_settings({
            "sprinklers": [{
                "name": "sprinkler_over_rack",
                "position": [0.0, 0.0, 7.315],
                "direction": [0.0, 0.0, -1.0],
                "mass_flow_rate": 0.418 / 9,
                "injection_velocity": 80.0,
                "droplet_mean_diameter": 88e-6,
                "provenance": "paper figure 2 and full-scale run description",
            }],
        }, GeneratedSceneSettings())

        self.assertEqual(rejections, [])
        self.assertEqual(len(settings.sprinklers), 1)
        head = settings.sprinklers[0]
        self.assertEqual(head.parameter_status, "illustrative_default")
        self.assertEqual(head.profile_id, "ai-freeform-partial-sprinkler-v1")
        self.assertAlmostEqual(head.mass_flow_rate, 0.418 / 9)
        self.assertAlmostEqual(head.droplet_mean_diameter, 88e-6)
        self.assertIn("cone_outer_angle", head.defaulted_fields)
        self.assertIn("mass_flow_rate", head.source_fields)

    def test_reference_scene_rejects_unprovenanced_sprinkler(self) -> None:
        settings, rejections = _explicit_generated_scene_settings({
            "sprinklers": [{
                "name": "unprovenanced_head",
                "position": [0.0, 0.0, 3.0],
                "direction": [0.0, 0.0, -1.0],
            }],
        }, GeneratedSceneSettings())

        self.assertEqual(settings.sprinklers, [])
        self.assertEqual(rejections[0]["name"], "unprovenanced_head")
        self.assertIn("provenance", rejections[0]["missing_fields"])

    def test_reference_scene_keeps_positioned_partial_ignitor(self) -> None:
        settings, rejections = _explicit_generated_scene_settings({
            "ignitors": [{
                "name": "paper_pilot",
                "position": [0.0, 0.0, 0.584],
                "direction": [0.0, 0.0, 1.0],
                "parent_patch": "Solid_Steel_BurnerShield",
                "target_hrr": 50_000,
                "fuel_species": "C3H8",
                "provenance": "paper figure 2 and burner description",
            }],
        }, GeneratedSceneSettings())

        self.assertEqual(rejections, [])
        self.assertEqual(len(settings.ignitors), 1)
        source = settings.ignitors[0]
        self.assertEqual(source.parameter_status, "illustrative_default")
        self.assertEqual(source.profile_id, "ai-freeform-partial-ignitor-v1")
        self.assertEqual(source.parent_patch, "Solid_Steel_BurnerShield")
        self.assertEqual(source.patch_name, "paper_pilot_Inlet")
        self.assertEqual(source.target_hrr, 50_000)
        self.assertIn("target_hrr", source.source_fields)
        self.assertIn("duration", source.defaulted_fields)

    def test_reference_scene_rejects_ignitor_without_parent_geometry(self) -> None:
        settings, rejections = _explicit_generated_scene_settings({
            "ignitors": [{
                "name": "floating_pilot",
                "position": [0.0, 0.0, 0.5],
                "direction": [0.0, 0.0, 1.0],
                "provenance": "paper ignition marker",
            }],
        }, GeneratedSceneSettings())

        self.assertEqual(settings.ignitors, [])
        self.assertEqual(rejections[0]["name"], "floating_pilot")
        self.assertIn("parent_patch", rejections[0]["missing_fields"])


if __name__ == "__main__":
    unittest.main()
