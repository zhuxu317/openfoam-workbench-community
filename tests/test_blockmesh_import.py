from __future__ import annotations

import json
import hashlib
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import HTTPException

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from backend.api import blockmesh as blockmesh_api
from backend.api import case as case_api
from backend.api import vision as vision_api
from backend.core import blockmesh_import

from scripts import tool_locations


TUTORIAL_ROOT = tool_locations.openfoam_root() / "tutorials"
PITZDAILY = TUTORIAL_ROOT / "incompressible/simpleFoam/pitzDaily"
SMALL_POOL_FIRE_2D = TUTORIAL_ROOT / "combustion/fireFoam/LES/smallPoolFire2D"
FIXTURE_ROOT = ROOT / "tests/fixtures/cases"


class OfflineBlockMeshCharacterizationTests(unittest.TestCase):
    def test_legacy_patches_are_diagnosed_without_enabling_the_editor(self) -> None:
        text = """scale 0.001;
vertices ((-10 0 -10)(-10 0 10)(10 0 10)(10 0 -10)(-10 100 -10)(-10 100 10)(10 100 10)(10 100 -10));
blocks (hex (0 1 2 3 4 5 6 7) (41 41 100) simpleGrading (1 1 1));
"""
        legacy = "patches (wall walls ((2 6 5 1)(0 4 7 3)(0 1 5 4)(4 5 6 7)(7 6 2 3)(3 2 1 0)));"
        with tempfile.TemporaryDirectory() as tmp:
            case = Path(tmp)
            (case / "system").mkdir()
            source = case / "system/blockMeshDict"
            for suffix in (legacy, "// " + legacy, legacy + "\nboundary ();"):
                source.write_text(text + suffix)
                before = source.read_bytes()
                with self.assertRaises(HTTPException) as error:
                    blockmesh_import.inspect_case(case, workspace_trusted=True)
                self.assertEqual(422, error.exception.status_code)
                self.assertEqual(suffix == legacy, "legacy patches" in error.exception.detail["msg"])
                self.assertEqual([], blockmesh_import.parse_blockmesh_summary(source)["patches"])
                self.assertEqual(source.read_bytes(), before)
                self.assertFalse((case / ".prepfoam").exists())

    def test_symbolic_vertices_remain_listable_but_do_not_invent_bounds(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            case = Path(tmp)
            (case / "system").mkdir()
            (case / "system/controlDict").write_text("application icoFoam;\n")
            source = case / "system/blockMeshDict"
            source.write_text("zmin -1; zmax 1; vertices ((1 0 $zmin) (1 0 $zmax));\n")
            before = source.read_bytes()
            with self.assertRaises(HTTPException) as error:
                case_api._reconstruct_metadata(case)
            self.assertEqual(error.exception.status_code, 422)
            self.assertIn("blockMeshDict", error.exception.detail["msg"])
            self.assertEqual(case_api._case_gallery_entry(case)["solver"], "icoFoam")
            self.assertFalse((case / "constant/polyMesh").exists())
            self.assertEqual(source.read_bytes(), before)

    def test_preview_requires_literal_straight_uniform_blocks(self) -> None:
        text = """convertToMeters 0.001;
vertices ((0 0 0)(100 0 0)(100 100 0)(0 100 0)(0 0 10)(100 0 10)(100 100 10)(0 100 10));
blocks (hex (0 1 2 3 4 5 6 7) (20 20 1) simpleGrading (1 1 1));
edges ();
boundary (
    movingWall { type wall; faces ((3 7 6 2)); }
    fixedWalls { type wall; faces ((0 1 5 4)(0 4 7 3)(1 2 6 5)); }
    frontAndBack { type empty; faces ((0 3 2 1)(4 5 6 7)); }
);
"""
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "blockMeshDict"
            source.write_text(text)
            summary = blockmesh_import.parse_blockmesh_summary(source)
            self.assertEqual(summary["preview_kind"], "uniform")
            self.assertEqual(summary["vertices"][6], [0.1, 0.1, 0.01])
            for old, new in (("edges ();", "edges (arc 0 1 (50 10 0));"),
                             ("(1 1 1)", "(1 2 1)"), ("0.001", "$factor"),
                             ("edges ();", '#include "more"'), ("0.001", "(1 1 1)")):
                with self.subTest(new=new):
                    source.write_text(text.replace(old, new))
                    self.assertNotIn("preview_kind", blockmesh_import.parse_blockmesh_summary(source))

    def test_pitzdaily_fixture_drives_the_current_import_adapter(self) -> None:
        with tempfile.TemporaryDirectory(prefix="prepfoam-pitz-fixture-") as directory:
            root = Path(directory)
            source = root / "OpenFOAM-v2206/tutorials/incompressible/simpleFoam/pitzDaily"
            shutil.copytree(FIXTURE_ROOT / "pitzdaily", source)
            target = root / "renamed_pitz_case"
            cache = root / "cache"
            digest = hashlib.sha256((source / "system/blockMeshDict").read_bytes()).hexdigest()
            with (
                patch.object(blockmesh_import, "PITZDAILY_SOURCE", source),
                patch.object(blockmesh_import, "PITZDAILY_BLOCKMESH_SHA256", digest),
                patch.object(blockmesh_import, "CACHE_ROOT", cache),
                patch.object(blockmesh_import, "CURATED_REGISTRY", cache / "curated.json"),
                patch.object(
                    blockmesh_import,
                    "INSTALLED_TUTORIAL_REGISTRY",
                    cache / "installed.json",
                ),
            ):
                provenance = blockmesh_import.create_pitzdaily_case(target)
                summary = blockmesh_import.parse_blockmesh_summary(
                    target / "system/blockMeshDict"
                )

            self.assertEqual(blockmesh_import.PITZDAILY_TEMPLATE_ID, provenance["template_id"])
            self.assertEqual(22, summary["vertex_count"])
            self.assertEqual(5, summary["block_count"])
            self.assertEqual("renamed_pitz_case", target.name)
            self.assertFalse((target / "constant/polyMesh").exists())

    def test_small_pool_fixture_keeps_the_three_stage_patch_recipe(self) -> None:
        with tempfile.TemporaryDirectory(prefix="prepfoam-pool-fixture-") as directory:
            case = Path(directory) / "renamed_pool_case"
            shutil.copytree(FIXTURE_ROOT / "small-pool-fire-2d", case)
            self.assertEqual(
                [
                    "blockMesh",
                    "topoSet",
                    "createPatch -overwrite",
                    "checkMesh -allGeometry -allTopology",
                ],
                blockmesh_import.mesh_recipe_for_source(case),
            )
            inspection = blockmesh_import.parse_blockmesh_summary(
                case / "system/blockMeshDict"
            )
            self.assertEqual([150, 150, 1], inspection["blocks"][0]["cell_counts"])


@unittest.skipUnless(
    os.environ.get("PREPFOAM_RUN_OPENFOAM_INTEGRATION") == "1" and PITZDAILY.is_dir(),
    "set PREPFOAM_RUN_OPENFOAM_INTEGRATION=1 to run installed OpenFOAM integration tests",
)
class BlockMeshImportTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="prepfoam-pitzdaily-test-")
        self.root = Path(self.temp.name)
        self.cache = self.root / "cache"
        self.registry = self.cache / "curated-cases.json"
        self.installed_registry = self.cache / "installed-tutorials.json"
        self.patches = [
            patch.object(blockmesh_import, "CACHE_ROOT", self.cache),
            patch.object(blockmesh_import, "CURATED_REGISTRY", self.registry),
            patch.object(blockmesh_import, "INSTALLED_TUTORIAL_REGISTRY", self.installed_registry),
        ]
        for item in self.patches:
            item.start()
        self.case = self.root / "editable_pitzDaily"
        blockmesh_import.create_pitzdaily_case(self.case)

    def tearDown(self) -> None:
        for item in reversed(self.patches):
            item.stop()
        self.temp.cleanup()

    def test_blockmesh_only_discovery_metadata_and_two_dimensional_evidence(self) -> None:
        summary = blockmesh_import.parse_blockmesh_summary(self.case / "system/blockMeshDict")
        self.assertEqual(22, summary["vertex_count"])
        self.assertEqual(5, summary["block_count"])
        self.assertEqual(20, sum(row["source_face_count"] for row in summary["patches"]))
        self.assertEqual(
            [
                ("inlet", "patch"),
                ("outlet", "patch"),
                ("upperWall", "wall"),
                ("lowerWall", "wall"),
                ("frontAndBack", "empty"),
            ],
            [(row["name"], row["mesh_patch_type"]) for row in summary["patches"]],
        )
        inspection = blockmesh_import.inspect_case(self.case)
        self.assertEqual(2, inspection["dimensionality"]["dimensionality"])
        self.assertEqual("z", inspection["dimensionality"]["empty_axis"])
        self.assertEqual("xy", inspection["dimensionality"]["active_plane"])
        self.assertEqual("absent", inspection["mesh"]["source"])
        metadata = case_api._reconstruct_metadata(self.case)["workflow"]
        self.assertEqual("openfoam-blockmesh", metadata["geometry"]["params"]["source"])
        self.assertEqual("blockMesh", metadata["geometry"]["mesh_kind"])
        self.assertNotIn("Floor", metadata["geometry"]["patches"])

    def test_blockmesh_only_case_appears_in_server_case_list(self) -> None:
        with patch.object(case_api, "CASES_ROOT", self.root):
            rows = case_api.list_loadable_cases()["cases"]
        self.assertEqual(["editable_pitzDaily"], [row["name"] for row in rows])
        self.assertEqual("blockMesh", rows[0]["mesh_kind"])

    def test_temperature_annotation_requests_real_result_continuation(self) -> None:
        answer = json.dumps({
            "rationale": "Add the ceiling block and monitor it.",
            "geometry_instruction": "Add a wall patch named ceilingBlock.",
            "cross_sections": [],
            "probes": [],
            "patch_monitors": [{
                "name": "ceilingBlock_Tmax",
                "patch": "ceilingBlock",
                "operation": "average",
                "fields": ["T"],
            }],
            "initial_regions": [],
            "ignitors": [],
            "sprinklers": [],
        })
        provider = SimpleNamespace(
            name="codex",
            default_model="test",
            complete=lambda *args, **kwargs: answer,
        )
        request = vision_api.AnnotationRequest(
            case_path=str(self.case),
            image_data_url="data:image/png;base64,eA==",
            user_intent="Add a ceiling block and tell me how hot it gets.",
            annotations=[],
        )
        with (
            patch.object(vision_api, "validate_case_path", return_value=self.case),
            patch.object(vision_api, "get_provider", return_value=provider),
            patch.object(
                vision_api.subprocess,
                "run",
                return_value=SimpleNamespace(returncode=1, stdout="", stderr=""),
            ),
        ):
            response = vision_api.annotation_to_monitor(request)

        self.assertEqual("max", response.patch_monitors[0].operation)
        self.assertEqual("patch_temperature", response.requested_outcome.kind)
        self.assertIn("report_patch_temperature", response.requested_outcome.continuation_prompt)

    def test_geometry_preview_uses_real_blocks_and_patch_catalog(self) -> None:
        preview = blockmesh_import.geometry_preview(self.case)
        blockmesh_import.record_valid_preview(self.case, preview)
        self.assertEqual(5, len(preview["blocks"]))
        self.assertEqual(5, len(preview["patches"]))
        self.assertFalse(next(row for row in preview["patches"] if row["name"] == "frontAndBack")["default_visible"])
        self.assertEqual("medium", preview["dimensionality"]["confidence"])
        self.assertFalse(blockmesh_import.state_for_case(self.case)["geometry_preview_stale"])

    def test_pitzdaily_dimensions_are_editable_without_reserializing_dictionary(self) -> None:
        block = self.case / "system/blockMeshDict"
        original = block.read_text()
        inspection = blockmesh_import.inspect_case(self.case)
        dimensions = {row["key"]: row["value"] for row in inspection["summary"]["editable_dimensions"]}
        self.assertAlmostEqual(0.0254, dimensions["inlet_height"])
        self.assertAlmostEqual(0.0254, dimensions["step_depth"])
        self.assertAlmostEqual(0.3106, dimensions["overall_length"])
        result = blockmesh_import.update_blockmesh_dimensions(
            self.case,
            {**dimensions, "inlet_height": 0.03, "outlet_height": 0.04},
            inspection["source_fingerprint"],
        )
        updated = block.read_text()
        self.assertIn("simpleGrading (0.5 $posY 1)", updated)
        self.assertIn("$negY", updated)
        self.assertIn("(-20.6 30 0.5)", updated)
        self.assertIn("(0 -25.4 -0.5)", updated)
        self.assertNotEqual(original, updated)
        values = {row["key"]: row["value"] for row in result["dimensions"]}
        self.assertAlmostEqual(0.03, values["inlet_height"])
        self.assertAlmostEqual(0.04, values["outlet_height"])
        self.assertEqual("absent", result["mesh_freshness"])

    def test_invalid_dimension_relationship_preserves_source(self) -> None:
        block = self.case / "system/blockMeshDict"
        original = block.read_text()
        inspection = blockmesh_import.inspect_case(self.case)
        values = {row["key"]: row["value"] for row in inspection["summary"]["editable_dimensions"]}
        values["overall_length"] = 0.1
        values["contraction_start"] = 0.2
        with self.assertRaises(HTTPException) as caught:
            blockmesh_import.update_blockmesh_dimensions(
                self.case, values, inspection["source_fingerprint"],
            )
        self.assertEqual(422, caught.exception.status_code)
        self.assertEqual(original, block.read_text())

    def test_ai_source_edit_is_staged_and_preserves_formal_mesh(self) -> None:
        block = self.case / "system/blockMeshDict"
        original = block.read_text()
        staged = blockmesh_import.build_staged_mesh(self.case)
        blockmesh_import.install_staged_mesh(self.case, staged)
        mesh_fingerprint = blockmesh_import.inspect_case(self.case)["mesh"]["fingerprint"]
        inspection = blockmesh_import.inspect_case(self.case)
        candidate = original.replace("(18 30 1)", "(20 30 1)", 1)
        result = blockmesh_import.update_blockmesh_source(
            self.case,
            candidate,
            inspection["source_fingerprint"],
        )
        self.assertIn("(20 30 1)", block.read_text())
        self.assertTrue((self.case / "constant/polyMesh").exists())
        self.assertEqual(mesh_fingerprint, blockmesh_import.inspect_case(self.case)["mesh"]["fingerprint"])
        self.assertEqual("possibly-stale", result["mesh_freshness"])
        self.assertNotEqual(inspection["source_fingerprint"], result["source_fingerprint"])

    def test_ai_source_edit_rejects_patch_contract_changes(self) -> None:
        block = self.case / "system/blockMeshDict"
        original = block.read_text()
        inspection = blockmesh_import.inspect_case(self.case)
        candidate = original.replace("inlet\n", "renamedInlet\n", 1)
        with self.assertRaises(HTTPException) as caught:
            blockmesh_import.update_blockmesh_source(
                self.case,
                candidate,
                inspection["source_fingerprint"],
            )
        self.assertEqual(422, caught.exception.status_code)
        self.assertEqual("patch_contract", caught.exception.detail["stage"])
        self.assertEqual(original, block.read_text())

    def test_ai_patch_contract_allows_appended_nonempty_wall_only(self) -> None:
        original = [("base", "patch"), ("frontAndBack", "empty")]
        candidate = [*original, ("CeilingBlock_walls", "wall")]
        additions = blockmesh_import._validate_ai_patch_contract(
            original,
            candidate,
            [{"name": "CeilingBlock_walls", "source_face_count": 4}],
        )
        self.assertEqual(["CeilingBlock_walls"], additions)

        with self.assertRaises(HTTPException) as caught:
            blockmesh_import._validate_ai_patch_contract(
                original,
                [*original, ("CeilingBlock_open", "patch")],
                [{"name": "CeilingBlock_open", "source_face_count": 1}],
            )
        self.assertEqual("patch_contract", caught.exception.detail["stage"])

    def test_new_wall_fields_inherit_base_without_overriding_wildcards(self) -> None:
        with tempfile.TemporaryDirectory(prefix="prepfoam-wall-fields-") as raw:
            worker = Path(raw)
            (worker / "system").mkdir()
            (worker / "0").mkdir()
            (worker / "system/blockMeshDict").write_text(
                "FoamFile {}\n"
                "vertices ();\nblocks ();\n"
                "boundary\n(\n"
                "    base { type wall; faces (); }\n"
                "    CeilingBlock_walls { type wall; faces (); }\n"
                ");\n"
            )
            (worker / "0/T").write_text(
                "FoamFile {}\nboundaryField\n{\n"
                "    base\n    {\n        type zeroGradient;\n    }\n}\n"
            )
            (worker / "0/G").write_text(
                "FoamFile {}\nboundaryField\n{\n"
                '    ".*"\n    {\n        type zeroGradient;\n    }\n}\n'
            )

            records = blockmesh_import._add_wall_patch_field_entries(worker)

            self.assertEqual(["T"], [row["field"] for row in records])
            self.assertIn("CeilingBlock_walls", (worker / "0/T").read_text())
            self.assertNotIn("CeilingBlock_walls", (worker / "0/G").read_text())

    def test_new_wall_radiation_properties_inherit_base(self) -> None:
        with tempfile.TemporaryDirectory(prefix="prepfoam-wall-radiation-") as raw:
            worker = Path(raw)
            (worker / "system").mkdir()
            (worker / "constant").mkdir()
            (worker / "system/blockMeshDict").write_text(
                "FoamFile {}\n"
                "vertices ();\nblocks ();\n"
                "boundary\n(\n"
                "    base { type patch; faces (); }\n"
                "    CeilingBlockWall { type wall; faces (); }\n"
                ");\n"
            )
            (worker / "constant/boundaryRadiationProperties").write_text(
                "FoamFile {}\n\n"
                "base\n{\n"
                "    type lookup;\n"
                "    emissivity 1.0;\n"
                "    transmissivity 0.0;\n"
                "}\n\n"
                "// ************************************************************************* //\n"
            )

            records = blockmesh_import._add_wall_patch_radiation_entries(worker)

            self.assertEqual(["CeilingBlockWall"], records[0]["added_patches"])
            self.assertEqual("base", records[0]["reference_patch"])
            updated = (worker / "constant/boundaryRadiationProperties").read_text()
            self.assertIn("CeilingBlockWall", updated)
            self.assertIn("emissivity 1.0;", updated)
            self.assertLess(updated.index("CeilingBlockWall"), updated.index("// ********"))

    def test_ai_dictionary_output_requires_a_complete_foam_dictionary(self) -> None:
        source = "FoamFile\n{\n    object blockMeshDict;\n}\n"
        self.assertEqual(source, blockmesh_api._dictionary_from_model_output(f"```foam\n{source}```"))
        with self.assertRaises(HTTPException):
            blockmesh_api._dictionary_from_model_output("I changed the outlet.")

    def test_mesh_annotation_context_keeps_blockmesh_provenance(self) -> None:
        inspection = blockmesh_import.inspect_case(self.case)
        context, _, _ = vision_api._annotation_geometry_context(
            self.case,
            {
                "geometry": {
                    "source": "openfoam-blockmesh",
                    "source_file": "system/blockMeshDict",
                    "blockmesh_summary": inspection["summary"],
                    "dimensionality": inspection["dimensionality"],
                },
                "view": {"mode": "mesh"},
            },
            None,
            [],
            {},
        )
        self.assertEqual("mesh", context["viewport"]["mode"])
        self.assertEqual("openfoam-blockmesh", context["geometry_source"])
        self.assertEqual(5, context["blockmesh_summary"]["block_count"])

    def test_staged_mesh_is_checked_before_atomic_install(self) -> None:
        staged = blockmesh_import.build_staged_mesh(self.case)
        self.assertTrue(staged["manifest"]["check_mesh"]["mesh_ok"])
        self.assertEqual(12225, staged["manifest"]["check_mesh"]["cells"])
        self.assertFalse((self.case / "constant/polyMesh").exists())
        installed = blockmesh_import.install_staged_mesh(self.case, staged)
        self.assertTrue((self.case / "constant/polyMesh/points").is_file())
        self.assertEqual("fresh", installed["state"]["mesh_freshness"])

    def test_staged_radiation_dictionary_is_installed_with_mesh(self) -> None:
        original = "FoamFile {}\nbase { type lookup; }\n"
        updated = original + "CeilingBlockWall { type lookup; }\n"
        radiation = self.case / "constant/boundaryRadiationProperties"
        radiation.write_text(original)
        staged = blockmesh_import.build_staged_mesh(self.case)
        cached = staged["cache"] / "constant/boundaryRadiationProperties"
        cached.write_text(updated)
        staged["manifest"]["wall_radiation_entries"] = [{
            "reference_patch": "base",
            "added_patches": ["CeilingBlockWall"],
        }]

        installed = blockmesh_import.install_staged_mesh(self.case, staged)

        self.assertTrue(installed["updated_boundary_radiation"])
        self.assertEqual(updated, radiation.read_text())
        self.assertEqual(original, Path(installed["radiation_backup"]).read_text())

    def test_staging_fingerprint_tracks_boundary_radiation_inputs(self) -> None:
        before = blockmesh_import.source_fingerprint(self.case, "blockMesh+checkMesh")
        (self.case / "constant/boundaryRadiationProperties").write_text(
            "FoamFile {}\nbase { type lookup; }\n"
        )

        after = blockmesh_import.source_fingerprint(self.case, "blockMesh+checkMesh")

        self.assertNotEqual(before, after)

    def test_source_edit_invalidates_preview_without_overwriting_mesh(self) -> None:
        preview = blockmesh_import.geometry_preview(self.case)
        blockmesh_import.record_valid_preview(self.case, preview)
        staged = blockmesh_import.build_staged_mesh(self.case)
        blockmesh_import.install_staged_mesh(self.case, staged)
        block = self.case / "system/blockMeshDict"
        block.write_text(block.read_text().replace("(18 30 1)", "(20 30 1)", 1))
        state = blockmesh_import.mark_source_stale(self.case)
        self.assertTrue(state["geometry_preview_stale"])
        self.assertTrue((self.case / "constant/polyMesh/points").is_file())
        self.assertEqual("possibly-stale", blockmesh_import.state_for_case(self.case)["mesh_freshness"])

    def test_dangerous_directives_are_rejected(self) -> None:
        block = self.case / "system/blockMeshDict"
        block.write_text(block.read_text() + '\n#codeStream { code #{ system("touch /tmp/no"); #}; }\n')
        with self.assertRaises(HTTPException) as caught:
            blockmesh_import.geometry_preview(self.case, force=True)
        self.assertEqual(403, caught.exception.status_code)

    def test_empty_patch_field_must_remain_empty(self) -> None:
        field = self.case / "0/U"
        invalid = field.read_text().replace(
            "frontAndBack\n    {\n        type            empty;",
            "frontAndBack\n    {\n        type            zeroGradient;",
        )
        self.assertEqual(
            ["frontAndBack"],
            blockmesh_import.validate_empty_patch_fields(self.case, field, invalid),
        )

    def test_json_only_copy_does_not_include_generated_outputs(self) -> None:
        self.assertFalse((self.case / "constant/polyMesh").exists())
        self.assertFalse((self.case / "VTK").exists())
        self.assertFalse(any(self.case.glob("processor*")))
        self.assertTrue((self.case / ".prepfoam/tutorial-source.json").is_file())

    def test_trusted_workspace_adopts_moved_official_copy_persistently(self) -> None:
        blockmesh_import._json_write_atomic(self.registry, {"cases": {}})
        self.assertFalse(blockmesh_import.is_curated_case(self.case))
        with self.assertRaises(HTTPException) as caught:
            blockmesh_import.geometry_preview(self.case)
        self.assertEqual(403, caught.exception.status_code)
        self.assertEqual("case-not-registered", caught.exception.detail["reason"])

        preview = blockmesh_import.geometry_preview(self.case, workspace_trusted=True)

        self.assertEqual(5, len(preview["blocks"]))
        self.assertTrue(blockmesh_import.is_curated_case(self.case))
        registry_row = blockmesh_import._curated_registry()["cases"][str(self.case.resolve())]
        self.assertTrue(registry_row["adopted_from_trusted_workspace"])
        self.assertEqual(5, len(blockmesh_import.geometry_preview(self.case)["blocks"]))

    def test_unregistered_arbitrary_case_remains_rejected(self) -> None:
        arbitrary = self.root / "arbitrary"
        shutil.copytree(self.case, arbitrary)
        shutil.rmtree(arbitrary / ".prepfoam")
        blockmesh_import._json_write_atomic(self.registry, {"cases": {}})
        with self.assertRaises(HTTPException) as caught:
            blockmesh_import.build_staged_mesh(arbitrary)
        self.assertEqual(403, caught.exception.status_code)
        self.assertEqual("case-not-registered", caught.exception.detail["reason"])


@unittest.skipUnless(
    os.environ.get("PREPFOAM_RUN_OPENFOAM_INTEGRATION") == "1"
    and SMALL_POOL_FIRE_2D.is_dir(),
    "set PREPFOAM_RUN_OPENFOAM_INTEGRATION=1 to run installed OpenFOAM integration tests",
)
class InstalledTutorialRegistryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="prepfoam-installed-tutorial-test-")
        self.root = Path(self.temp.name)
        self.cache = self.root / "cache"
        self.registry = self.cache / "curated-cases.json"
        self.installed_registry = self.cache / "installed-tutorials.json"
        self.gallery_registry = self.cache / "tutorial-registry.json"
        self.patches = [
            patch.object(blockmesh_import, "CACHE_ROOT", self.cache),
            patch.object(blockmesh_import, "CURATED_REGISTRY", self.registry),
            patch.object(blockmesh_import, "INSTALLED_TUTORIAL_REGISTRY", self.installed_registry),
            patch.object(blockmesh_import, "TUTORIAL_GALLERY_REGISTRY", self.gallery_registry),
        ]
        for item in self.patches:
            item.start()
        self.case = self.root / "smallPoolFire2D_copy"
        for directory in ("0.orig", "constant", "system"):
            shutil.copytree(SMALL_POOL_FIRE_2D / directory, self.case / directory)
        descriptor = case_api._tutorial_descriptor(SMALL_POOL_FIRE_2D)
        self.tutorial_root = TUTORIAL_ROOT
        blockmesh_import.register_installed_tutorial_root(
            self.tutorial_root,
            "OpenFOAM-v2206",
        )
        descriptor = case_api._tutorial_descriptor(SMALL_POOL_FIRE_2D)
        self.source_fingerprint = descriptor["source_fingerprint"]
        self.expected_template_id = blockmesh_import.tutorial_template_id(
            SMALL_POOL_FIRE_2D,
            TUTORIAL_ROOT,
            descriptor["openfoam_version"],
        )
        blockmesh_import._json_write_atomic(self.gallery_registry, {
            "schema_version": 1,
            "templates": [{
                "key": "combustion_firefoam_les_smallpoolfire2d",
                "source_path": "combustion/fireFoam/LES/smallPoolFire2D",
            }],
        })
        blockmesh_import._json_write_atomic(
            self.case / blockmesh_import.TUTORIAL_PROVENANCE,
            {
                "schema_version": 1,
                "source": "server-tutorial-copy",
                "source_path": str(SMALL_POOL_FIRE_2D),
                "source_fingerprint": self.source_fingerprint,
                "openfoam_version": descriptor["openfoam_version"],
                "created_by": "prepfoam-browser",
            },
        )

    def tearDown(self) -> None:
        for item in reversed(self.patches):
            item.stop()
        self.temp.cleanup()

    def test_legacy_copy_is_adopted_and_full_mesh_recipe_is_installed(self) -> None:
        inspection = blockmesh_import.inspect_case(self.case)
        self.assertEqual("curated", inspection["trust"]["status"])
        provenance = json.loads((self.case / blockmesh_import.TUTORIAL_PROVENANCE).read_text())
        self.assertEqual("openfoam-official-tutorial", provenance["source"])
        self.assertEqual(self.expected_template_id, provenance["template_id"])
        self.assertIsNotNone(blockmesh_import.installed_tutorial_source(SMALL_POOL_FIRE_2D))
        self.assertEqual(
            ["blockMesh", "topoSet", "createPatch -overwrite", "checkMesh -allGeometry -allTopology"],
            provenance["mesh_recipe"],
        )
        (self.case / "0").mkdir()
        (self.case / "0/stale-generated-field").write_text("stale\n")

        staged = blockmesh_import.build_staged_mesh(self.case, force=True)
        self.assertEqual("0.orig", staged["manifest"]["zero_source"])
        self.assertEqual(provenance["mesh_recipe"], staged["manifest"]["commands"])
        self.assertTrue(staged["manifest"]["check_mesh"]["mesh_ok"])
        self.assertFalse((self.case / "constant/polyMesh").exists())

        installed = blockmesh_import.install_staged_mesh(self.case, staged)
        self.assertTrue(installed["restored_zero"])
        self.assertIsNotNone(installed["zero_backup"])
        self.assertTrue((Path(installed["zero_backup"]) / "stale-generated-field").is_file())
        self.assertFalse((self.case / "0/stale-generated-field").exists())
        self.assertTrue((self.case / "0/U").is_file())
        boundary = (self.case / "constant/polyMesh/boundary").read_text()
        self.assertIn("inlet", boundary)
        self.assertIn("inlet", (self.case / "0/U").read_text())
        final_catalog = blockmesh_import.inspect_case(self.case)["patches"]
        self.assertEqual(["base", "outlet", "sides", "frontAndBack", "inlet"], [row["name"] for row in final_catalog])
        self.assertEqual("fixedValue", next(row for row in final_catalog if row["name"] == "inlet")["field_boundary_conditions"]["U"])

    def test_gallery_working_copy_without_source_sidecar_is_adopted_from_anchors(self) -> None:
        (self.case / blockmesh_import.TUTORIAL_PROVENANCE).unlink()
        blockmesh_import._json_write_atomic(self.registry, {"schema_version": 1, "cases": {}})
        blockmesh_import.register_installed_tutorial_source(
            SMALL_POOL_FIRE_2D,
            self.tutorial_root,
            self.source_fingerprint,
            "OpenFOAM-v2206",
        )
        blockmesh_import._json_write_atomic(
            self.case / blockmesh_import.TUTORIAL_WORKING_COPY,
            {
                "schema_version": 1,
                "template_key": "combustion_firefoam_les_smallpoolfire2d",
            },
        )

        inspection = blockmesh_import.inspect_case(self.case)

        self.assertEqual("curated", inspection["trust"]["status"])
        provenance = json.loads(
            (self.case / blockmesh_import.TUTORIAL_PROVENANCE).read_text()
        )
        self.assertEqual(self.expected_template_id, provenance["template_id"])
        self.assertEqual(
            "prepfoam-example-working-copy",
            provenance["created_by"],
        )

    def test_generic_rectangular_2d_contract_resizes_sides_and_regenerates(self) -> None:
        inspection = blockmesh_import.inspect_case(self.case)
        dimensions = {
            row["key"]: row["value"]
            for row in inspection["summary"]["editable_dimensions"]
        }
        self.assertEqual(
            {"domain_width": 1.0, "side_length": 1.0, "extrusion_thickness": 0.02},
            dimensions,
        )

        result = blockmesh_import.update_blockmesh_dimensions(
            self.case,
            {"side_length": 0.5},
            inspection["source_fingerprint"],
        )
        updated = {
            row["key"]: row["value"]
            for row in result["dimensions"]
        }
        self.assertEqual(0.5, updated["side_length"])
        self.assertIn("( 0.5 0.5 -0.01)", (self.case / "system/blockMeshDict").read_text())
        self.assertEqual([150, 150, 1], blockmesh_import.parse_blockmesh_summary(
            self.case / "system/blockMeshDict",
        )["blocks"][0]["cell_counts"])

        staged = blockmesh_import.build_staged_mesh(self.case, force=True)
        self.assertEqual(0.5, staged["manifest"]["check_mesh"]["bounds"]["max"][1])
        self.assertEqual(22500, staged["manifest"]["check_mesh"]["cells"])
        blockmesh_import.install_staged_mesh(self.case, staged)
        self.assertEqual("fresh", blockmesh_import.inspect_case(self.case)["mesh"]["freshness"])


if __name__ == "__main__":
    unittest.main()
