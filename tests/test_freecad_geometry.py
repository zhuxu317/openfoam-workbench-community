from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from api import freecad as freecad_api
from api import case as case_api
from api import openscad as openscad_api
from api import solver as solver_api
from api.geometry import GeometryResponse
from core.case_artifacts import geometry_source
from core.freecad_geometry import FREECAD_MANIFEST, FREECAD_MODEL_SPEC, FREECAD_PATCH_MANIFEST, freecad_surface_files
from core.freecad_geometry import (
    AxisAngleRotation,
    CadEntityNames,
    CadPatchGroup,
    CadPatchManifest,
    CadFaceSelector,
    BoxPrimitive,
    CylinderPrimitive,
    SpherePrimitive,
    ConePrimitive,
    PipePrimitive,
    EnclosurePrimitive,
    CadModelSpec,
    CadSourceRef,
    CadParameterEdit,
    CadBooleanOperation,
    CadPrimitiveRecord,
    CanonicalTransform3D,
    Transform3DInput,
    compose_transforms,
    edit_primitive_parameter,
    editable_primitive_parameters,
    load_freecad_manifest,
    load_entity_names,
    load_patch_manifest,
    load_source_ref,
    manifest_body_descriptors,
    confirm_patch_rematch,
    rematch_patch_manifest,
    save_patch_manifest,
    selector_face_ids,
    transform_point,
)
from core.freecad_revisions import (
    RevisionOperation,
    create_revision,
    current_revision_id,
    ensure_revision_baseline,
    list_revisions,
    revision_diff,
    undo_revision,
)


ASCII_STL = """solid body
facet normal 0 0 1
  outer loop
    vertex 0 0 0
    vertex 1 0 0
    vertex 0 1 0
  endloop
endfacet
endsolid body
"""
FACE_ID = "cad_entity_0123456789abcdef_face_fedcba9876543210"


def write_worker_output(destination: Path, source_name: str = "fixture.step") -> None:
    geometry = destination / "geometry"
    geometry.mkdir(parents=True)
    (geometry / "Solid_Imported_Fixture.stl").write_text(ASCII_STL)
    faces = destination / "faces"
    faces.mkdir()
    (faces / f"{FACE_ID}.stl").write_text(ASCII_STL)
    (destination / "model.FCStd").write_bytes(b"synthetic-test-model")
    (destination / "manifest.json").write_text(json.dumps({
        "schema_version": 1,
        "provider": "freecad",
        "provider_status": "experimental",
        "freecad_version": "1.1.3",
        "source_name": source_name,
        "bodies": [{
            "name": "Solid_Imported_Fixture",
            "entity_id": "cad_entity_0123456789abcdef",
            "label": "Fixture",
            "role": "Solid",
            "material": "Imported",
            "enabled": True,
            "bbox_min": [0, 0, 0],
            "bbox_max": [1, 1, 1],
            "n_triangles": 1,
            "stl_path": ".prepfoam/geometry/Solid_Imported_Fixture.stl",
            "transform": {"translation_m": [0, 0, 0]},
            "faces": [{
                "face_id": FACE_ID,
                "entity_id": "cad_entity_0123456789abcdef",
                "surface_type": "Plane",
                "area_m2": 1.0,
                "centroid_m": [0.5, 0.5, 0.0],
                "bbox_min": [0, 0, 0],
                "bbox_max": [1, 1, 0],
                "normal": [0, 0, 1],
                "adjacent_face_ids": [],
                "source_fingerprint": "0" * 32,
                "n_triangles": 1,
                "stl_path": f".prepfoam/freecad/faces/{FACE_ID}.stl",
            }],
        }],
    }))


def install_active_worker_output(case: Path, source_name: str = "fixture.step") -> None:
    freecad_dir = case / ".prepfoam" / "freecad"
    write_worker_output(freecad_dir, source_name)
    source_dir = freecad_dir / "source"
    source_dir.mkdir()
    (source_dir / source_name).write_bytes(b"synthetic CAD source")
    active_geometry = case / ".prepfoam" / "geometry"
    active_geometry.mkdir(parents=True)
    for source in (freecad_dir / "geometry").glob("*.stl"):
        (active_geometry / source.name).write_bytes(source.read_bytes())


class FreeCadGeometryTests(unittest.TestCase):
    def test_transform3d_normalizes_axis_angle_and_applies_center(self) -> None:
        transform = Transform3DInput(
            translation_m=(1.0, 0.0, 0.0),
            rotation=AxisAngleRotation(
                axis=(0.0, 0.0, 2.0), angle_deg=90.0, center_m=(1.0, 1.0, 0.0),
            ),
        ).canonical()
        self.assertAlmostEqual(1.0, sum(value * value for value in transform.quaternion_xyzw))
        point = transform_point(transform, (2.0, 1.0, 0.0))
        for actual, expected in zip(point, (2.0, 2.0, 0.0)):
            self.assertAlmostEqual(expected, actual)

    def test_transform3d_composition_is_delta_after_current(self) -> None:
        current = CanonicalTransform3D(translation_m=(1.0, 0.0, 0.0))
        delta = Transform3DInput(
            rotation=AxisAngleRotation(axis=(0.0, 0.0, 1.0), angle_deg=90.0),
        ).canonical()
        combined = compose_transforms(current, delta)
        point = transform_point(combined, (0.0, 0.0, 0.0))
        self.assertAlmostEqual(0.0, point[0], places=10)
        self.assertAlmostEqual(1.0, point[1], places=10)

    def test_transform3d_rejects_ambiguous_or_invalid_rotation(self) -> None:
        with self.assertRaisesRegex(ValueError, "exactly one"):
            AxisAngleRotation(axis=(0, 0, 1), angle_deg=10, angle_rad=1)
        with self.assertRaisesRegex(ValueError, "must not be zero"):
            AxisAngleRotation(axis=(0, 0, 0), angle_deg=10)

    def test_primitive_schemas_reject_ambiguous_or_nonphysical_dimensions(self) -> None:
        with self.assertRaises(ValueError):
            BoxPrimitive(name="bad_box", size_m=(1, 0, 1))
        with self.assertRaises(ValueError):
            PipePrimitive(name="bad_pipe", inner_radius_m=0.5, outer_radius_m=0.4, length_m=1)
        with self.assertRaises(ValueError):
            CylinderPrimitive(name="bad_axis", radius_m=0.2, height_m=1, axis=(0, 0, 0))
        with self.assertRaises(ValueError):
            EnclosurePrimitive(name="bad_room", inner_size_m=(2, -1, 2), wall_thickness_m=0.1)

        record = CadPrimitiveRecord(
            entity_id="cad_entity_0123456789abcdef",
            definition=BoxPrimitive(name="editable_box", size_m=(1, 2, 3)),
        )
        updated, before, after = edit_primitive_parameter(
            CadModelSpec(primitives=(record,)),
            CadParameterEdit(entity_id=record.entity_id, parameter_name="size_x_m", value_m=1.5),
        )
        self.assertEqual(1.0, before)
        self.assertEqual(1.5, after)
        self.assertEqual(1.5, editable_primitive_parameters(updated.primitives[0])["size_x_m"])
        with self.assertRaisesRegex(ValueError, "not editable"):
            edit_primitive_parameter(
                CadModelSpec(primitives=(record,)),
                CadParameterEdit(entity_id=record.entity_id, parameter_name="radius_m", value_m=1),
            )
        with self.assertRaisesRegex(ValueError, "Workbench-created primitive"):
            edit_primitive_parameter(
                CadModelSpec(),
                CadParameterEdit(entity_id=record.entity_id, parameter_name="size_x_m", value_m=1),
            )
        with self.assertRaises(ValueError):
            CadParameterEdit.model_validate({
                "entity_id": record.entity_id,
                "parameter_name": "Constraint17",
                "value_m": 1,
                "property_path": "Sketch.Constraints[17]",
            })
    def test_manifest_drives_geometry_source_and_surface_files(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            case = Path(directory)
            write_worker_output(case / ".prepfoam" / "freecad")
            geometry = case / ".prepfoam" / "geometry"
            geometry.mkdir(parents=True)
            (geometry / "Solid_Imported_Fixture.stl").write_text(ASCII_STL)

            self.assertEqual("freecad", geometry_source(case))
            self.assertEqual(
                [("Solid_Imported_Fixture", geometry / "Solid_Imported_Fixture.stl")],
                freecad_surface_files(case),
            )

    def test_manifest_rejects_path_traversal(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            case = Path(directory)
            manifest = case / FREECAD_MANIFEST
            manifest.parent.mkdir(parents=True)
            manifest.write_text(json.dumps({
                "schema_version": 1,
                "bodies": [{"name": "Body", "stl_path": "../../outside.stl"}],
            }))
            with self.assertRaisesRegex(ValueError, "unsafe"):
                freecad_surface_files(case)
        with self.assertRaisesRegex(ValueError, "Case-relative CAD path"):
            CadSourceRef(
                relative_path="../../outside.FCStd",
                sha256="0" * 64,
                original_name="outside.FCStd",
                origin="external_freecad",
            )

    def test_face_rematching_is_conservative_and_selector_is_geometric(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source_root = Path(directory) / "source"
            target_root = Path(directory) / "target"
            write_worker_output(source_root)
            write_worker_output(target_root)
            source = json.loads((source_root / "manifest.json").read_text())
            target = json.loads((target_root / "manifest.json").read_text())
            source_face = source["bodies"][0]["faces"][0]
            target_face = target["bodies"][0]["faces"][0]
            replacement_id = "cad_entity_0123456789abcdef_face_aaaaaaaaaaaaaaaa"
            target_face["face_id"] = replacement_id
            target_face["area_m2"] = 0.99
            target_face["centroid_m"] = [0.5, 0.5, 0.01]
            patches = CadPatchManifest(groups=(CadPatchGroup(
                patch_id="cad_patch_inlet", name="inlet", semantic="inlet",
                face_ids=(source_face["face_id"],),
                selectors=(CadFaceSelector(surface_type="Plane", area_m2=1.0),),
            ),))
            matched = rematch_patch_manifest(source, target, patches)
            self.assertEqual((replacement_id,), matched.groups[0].face_ids)
            self.assertEqual("matched", matched.rematches[0].status)
            self.assertGreaterEqual(matched.rematches[0].confidence, 0.82)
            self.assertEqual((replacement_id,), selector_face_ids(target, patches.groups[0].selectors[0]))

            duplicate = {**target_face, "face_id": "cad_entity_0123456789abcdef_face_bbbbbbbbbbbbbbbb"}
            target["bodies"][0]["faces"].append(duplicate)
            ambiguous = rematch_patch_manifest(source, target, patches)
            self.assertEqual((source_face["face_id"],), ambiguous.groups[0].face_ids)
            self.assertEqual("ambiguous", ambiguous.rematches[0].status)
            confirmed = confirm_patch_rematch(
                target,
                ambiguous,
                source_face_id=source_face["face_id"],
                target_face_id=replacement_id,
            )
            self.assertEqual((replacement_id,), confirmed.groups[0].face_ids)
            self.assertEqual("confirmed", confirmed.rematches[0].status)

            target["bodies"][0]["faces"] = [{**target_face, "surface_type": "Cylinder"}]
            unresolved = rematch_patch_manifest(source, target, patches)
            self.assertEqual("unresolved", unresolved.rematches[0].status)
            self.assertIsNone(unresolved.rematches[0].target_face_id)

    def test_source_catalog_exposes_text_metadata_not_cad_binaries(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            case = Path(directory)
            freecad_dir = case / ".prepfoam" / "freecad"
            write_worker_output(freecad_dir)
            (freecad_dir / "transforms.json").write_text("{}\n")
            (freecad_dir / "source").mkdir()
            (freecad_dir / "source" / "fixture.step").write_bytes(b"ISO-10303-21;")

            paths = {
                item.relative_path
                for item in solver_api._related_source_catalog(case, "geom_freeform")
            }

            self.assertIn(".prepfoam/freecad/manifest.json", paths)
            self.assertIn(".prepfoam/freecad/transforms.json", paths)
            self.assertNotIn(".prepfoam/freecad/model.FCStd", paths)
            self.assertFalse(any(path.endswith(".step") for path in paths))

    def test_import_endpoint_persists_experimental_workflow(self) -> None:
        app = FastAPI()
        app.include_router(freecad_api.router)
        with tempfile.TemporaryDirectory() as directory:
            cases = Path(directory) / "cases"
            cases.mkdir()

            def fake_worker(source: Path, destination: Path, transforms=None, model_spec=None):
                write_worker_output(destination, source.name)
                return json.loads((destination / "manifest.json").read_text())

            with (
                patch.object(freecad_api, "DEFAULT_CASES_ROOT", cases),
                patch.object(openscad_api, "CASES_ROOT", cases),
                patch.object(freecad_api, "_worker", side_effect=fake_worker),
            ):
                response = TestClient(app).post(
                    "/freecad/import",
                    data={"case_name": "cad_fixture"},
                    files={"file": ("fixture.step", io.BytesIO(b"ISO-10303-21;"), "application/step")},
                )

            self.assertEqual(200, response.status_code, response.text)
            payload = response.json()
            geometry = payload["workflow_patch"]["geometry"]
            self.assertEqual("freecad", geometry["params"]["source"])
            self.assertEqual("experimental", geometry["params"]["provider_status"])
            self.assertTrue(geometry["params"]["mesh_pending"])
            source = geometry["params"]["freecad_source"]
            self.assertEqual("fixture.step", source["file"])
            self.assertRegex(source["sha256"], r"^[a-f0-9]{64}$")
            self.assertEqual("mm", source["cad_unit"])
            self.assertEqual("m", source["workbench_unit"])
            self.assertEqual(1, source["body_count"])
            self.assertEqual(1, source["face_count"])
            self.assertNotIn(str(cases), json.dumps(source))
            self.assertEqual(["Solid_Imported_Fixture"], geometry["patches"])
            self.assertTrue((cases / "cad_fixture" / FREECAD_MANIFEST).is_file())
            self.assertEqual(FACE_ID, geometry["params"]["modules"][0]["faces"][0]["face_id"])
            self.assertEqual([FACE_ID], geometry["params"]["cad_patch_diagnostics"]["unassigned_face_ids"])

    def test_external_working_copy_reimport_preserves_source_lineage(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            case = Path(directory) / "cases" / "cad_fixture"
            install_active_worker_output(case)
            initial = ensure_revision_baseline(case)
            app = FastAPI()
            app.include_router(freecad_api.router)

            def fake_worker(source: Path, destination: Path, transforms=None, model_spec=None):
                write_worker_output(destination, source.name)
                return json.loads((destination / "manifest.json").read_text())

            with (
                patch.object(freecad_api, "validate_case_path", return_value=case),
                patch.object(freecad_api, "_worker", side_effect=fake_worker),
                patch.object(freecad_api.settings, "prepfoam_allow_local_freecad_gui", False),
                patch.object(openscad_api, "CASES_ROOT", case.parent),
            ):
                client = TestClient(app)
                exported = client.post("/freecad/export", json={
                    "case_path": str(case), "revision_id": initial["revision_id"], "format": "fcstd",
                })
                self.assertEqual(200, exported.status_code, exported.text)
                export_data = exported.json()
                self.assertFalse(export_data["gui"]["available"])
                downloaded = client.get(export_data["download_url"].removeprefix("/api"), params={"case_path": str(case)})
                self.assertEqual(200, downloaded.status_code, downloaded.text)
                self.assertEqual(b"synthetic-test-model", downloaded.content)
                opened = client.post("/freecad/working-copies/open", json={
                    "case_path": str(case), "working_copy_id": export_data["working_copy_id"],
                })
                self.assertEqual(200, opened.status_code, opened.text)
                self.assertFalse(opened.json()["opened"])

                reimported = client.post(
                    "/freecad/reimport",
                    data={
                        "case_path": str(case),
                        "base_revision_id": initial["revision_id"],
                        "reference_revision_id": initial["revision_id"],
                    },
                    files={"file": ("edited.FCStd", io.BytesIO(b"external edited model"), "application/octet-stream")},
                )
                self.assertEqual(200, reimported.status_code, reimported.text)
                external_revision = current_revision_id(case)
                self.assertEqual("external_freecad", load_source_ref(case).origin)
                self.assertEqual("external_freecad", list_revisions(case)[-1]["actor"])
                self.assertIn("revision_diff", reimported.json())
                original = case / ".prepfoam" / "freecad" / "source" / "fixture.step"
                self.assertTrue(original.is_file())

                undone = client.post("/freecad/revisions/undo", json={
                    "case_path": str(case), "base_revision_id": external_revision,
                })
                self.assertEqual(200, undone.status_code, undone.text)
                self.assertEqual("initial_import", load_source_ref(case).origin)
                self.assertEqual(initial["revision_id"], current_revision_id(case))

    def test_patch_group_round_trip_and_conflict_rejection(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            case = Path(directory) / "cad_fixture"
            freecad_dir = case / ".prepfoam" / "freecad"
            install_active_worker_output(case)
            app = FastAPI()
            app.include_router(freecad_api.router)
            with (
                patch.object(freecad_api, "validate_case_path", return_value=case),
                patch.object(openscad_api, "CASES_ROOT", case.parent),
            ):
                client = TestClient(app)
                inspected = client.post("/freecad/inspect", json={"case_path": str(case)})
                self.assertEqual(200, inspected.status_code, inspected.text)
                self.assertEqual(FACE_ID, inspected.json()["bodies"][0]["faces"][0]["face_id"])
                created = client.post("/freecad/patches/upsert", json={
                    "case_path": str(case),
                    "name": "cooling_inlet",
                    "semantic": "inlet",
                    "face_ids": [FACE_ID],
                })
                self.assertEqual(200, created.status_code, created.text)
                params = created.json()["workflow_patch"]["geometry"]["params"]
                group = params["cad_patch_manifest"]["groups"][0]
                self.assertEqual("cooling_inlet", group["name"])
                self.assertTrue(params["cad_patch_diagnostics"]["ready"])
                self.assertTrue((case / FREECAD_PATCH_MANIFEST).is_file())

                conflict = client.post("/freecad/patches/upsert", json={
                    "case_path": str(case),
                    "name": "second_wall",
                    "semantic": "wall",
                    "face_ids": [FACE_ID],
                })
                self.assertEqual(422, conflict.status_code, conflict.text)
                stored = json.loads((case / FREECAD_PATCH_MANIFEST).read_text())
                self.assertEqual(["cooling_inlet"], [item["name"] for item in stored["groups"]])

                removed = client.post("/freecad/patches/delete", json={
                    "case_path": str(case),
                    "patch_id": group["patch_id"],
                })
                self.assertEqual(200, removed.status_code, removed.text)
                self.assertEqual([], removed.json()["workflow_patch"]["geometry"]["params"]["cad_patch_manifest"]["groups"])

    def test_case_hydration_restores_face_artifact_urls(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            cases = Path(directory) / "cases"
            case = cases / "cad_fixture"
            freecad_dir = case / ".prepfoam" / "freecad"
            install_active_worker_output(case)
            geometry_dir = case / ".prepfoam" / "geometry"
            (geometry_dir / "Solid_Imported_Fixture.stl").write_text(ASCII_STL)
            manifest = json.loads((case / FREECAD_MANIFEST).read_text())
            geometry = {"params": {"source": "freecad", "modules": manifest["bodies"]}}

            with patch.object(case_api, "CASES_ROOT", cases):
                case_api._hydrate_openscad_preview(case, geometry)

            face = geometry["params"]["modules"][0]["faces"][0]
            self.assertEqual(FACE_ID, face["face_id"])
            self.assertIn(f"/.prepfoam/freecad/faces/{FACE_ID}.stl?v=", face["stl_url"])

            loaded = case_api._build_workflow_patch(case, {
                "workflow": {"geometry": geometry},
            })
            source = loaded["geometry"]["params"]["freecad_source"]
            self.assertEqual("fixture.step", source["file"])
            self.assertRegex(source["sha256"], r"^[a-f0-9]{64}$")
            self.assertEqual(1, source["body_count"])
            self.assertEqual(1, source["face_count"])
            self.assertNotIn(str(case), json.dumps(source))

    def test_mesh_dispatch_uses_manifest_surfaces_without_an_llm_provider(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            case = Path(directory) / "cad_fixture"
            write_worker_output(case / ".prepfoam" / "freecad")
            geometry = case / ".prepfoam" / "geometry"
            geometry.mkdir(parents=True)
            stl = geometry / "Solid_Imported_Fixture.stl"
            stl.write_text(ASCII_STL)
            expected = GeometryResponse(
                case_path=str(case), mesh_path=str(case / "constant" / "polyMesh"),
                nodes=8, tets=1, domain=[1, 1, 1], stack=[1, 1, 1],
                patches=["Solid_Imported_Fixture"], params={"source": "freecad"},
                param_annotations=[], mesh_kind="snappyHexMesh",
            )
            profile = SimpleNamespace(
                key="openfoam-firefoam-v2206", bashrc="/tmp/foam/bashrc", available=lambda: True,
            )
            with (
                patch.object(openscad_api, "_case_dir", return_value=case),
                patch.object(openscad_api, "CASES_ROOT", case.parent),
                patch.object(openscad_api, "apply_mesh_harness", side_effect=lambda *_args, **_kwargs: (_args[1], None)),
                patch.object(openscad_api, "get_solver", return_value=profile),
                patch.object(openscad_api, "get_provider", side_effect=AssertionError("FreeCAD mesh requested an LLM")),
                patch.object(openscad_api, "_finalize_mesh", return_value=expected) as finalize,
            ):
                result = openscad_api.mesh_from_preview(
                    openscad_api.MeshRequest(
                        case_name=case.name, case_path=str(case), mesh_backend="auto",
                    ),
                    x_llm_provider=None,
                )

            self.assertEqual(expected, result)
            args, kwargs = finalize.call_args
            self.assertEqual([("Solid_Imported_Fixture", stl)], args[2])
            self.assertIsNone(args[5])
            self.assertEqual("snappy", args[4]["mesh_backend"])
            self.assertEqual("freecad", kwargs["source_kind"])

    def test_transform_preserves_unspecified_body_offsets(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            case = Path(directory) / "cad_fixture"
            freecad_dir = case / ".prepfoam" / "freecad"
            install_active_worker_output(case)
            source_dir = freecad_dir / "source"
            source_dir.mkdir(exist_ok=True)
            (source_dir / "fixture.step").write_bytes(b"ISO-10303-21;")
            manifest_path = case / FREECAD_MANIFEST
            manifest = json.loads(manifest_path.read_text())
            manifest["bodies"].append({
                **manifest["bodies"][0],
                "name": "Solid_Imported_Second",
                "entity_id": "cad_entity_1111111111111111",
                "stl_path": ".prepfoam/geometry/Solid_Imported_Second.stl",
                "transform": {"translation_m": [1.0, 2.0, 3.0]},
                "faces": [{
                    **manifest["bodies"][0]["faces"][0],
                    "face_id": "cad_entity_1111111111111111_face_2222222222222222",
                    "entity_id": "cad_entity_1111111111111111",
                    "stl_path": ".prepfoam/freecad/faces/cad_entity_1111111111111111_face_2222222222222222.stl",
                }],
            })
            manifest_path.write_text(json.dumps(manifest))
            (case / ".prepfoam" / "geometry" / "Solid_Imported_Second.stl").write_text(ASCII_STL)
            second_face = freecad_dir / "faces" / "cad_entity_1111111111111111_face_2222222222222222.stl"
            second_face.write_text(ASCII_STL)
            captured = {}

            def fake_worker(source: Path, destination: Path, transforms=None, model_spec=None):
                captured.update(transforms or {})
                write_worker_output(destination, source.name)
                return json.loads((destination / "manifest.json").read_text())

            with (
                patch.object(freecad_api, "validate_case_path", return_value=case),
                patch.object(openscad_api, "CASES_ROOT", case.parent),
                patch.object(freecad_api, "_worker", side_effect=fake_worker),
            ):
                freecad_api.transform_freecad_case(freecad_api.FreeCadTransformRequest(
                    case_path=str(case),
                    transforms={
                        "Solid_Imported_Fixture": freecad_api.BodyTransform(translation_m=(0.5, 0, 0)),
                    },
                ))

            self.assertEqual([0.5, 0.0, 0.0], captured["Solid_Imported_Fixture"]["translation_m"])
            self.assertEqual([1.0, 2.0, 3.0], captured["Solid_Imported_Second"]["translation_m"])

    def test_transform_endpoint_composes_relative_axis_angle(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            case = Path(directory) / "cad_fixture"
            freecad_dir = case / ".prepfoam" / "freecad"
            install_active_worker_output(case)
            source_dir = freecad_dir / "source"
            source_dir.mkdir(exist_ok=True)
            (source_dir / "fixture.step").write_bytes(b"ISO-10303-21;")
            captured = {}

            def fake_worker(source: Path, destination: Path, transforms=None, model_spec=None):
                captured.update(transforms or {})
                write_worker_output(destination, source.name)
                return json.loads((destination / "manifest.json").read_text())

            with (
                patch.object(freecad_api, "validate_case_path", return_value=case),
                patch.object(openscad_api, "CASES_ROOT", case.parent),
                patch.object(freecad_api, "_worker", side_effect=fake_worker),
            ):
                freecad_api.transform_freecad_case(freecad_api.FreeCadTransformRequest(
                    case_path=str(case),
                    transforms={
                        "Solid_Imported_Fixture": freecad_api.BodyTransform(
                            mode="relative",
                            translation_m=(0.25, 0.0, 0.0),
                            rotation=AxisAngleRotation(axis=(0, 0, 1), angle_deg=90),
                        ),
                    },
                ))

            transform = captured["Solid_Imported_Fixture"]
            self.assertEqual(1, transform["schema_version"])
            self.assertEqual([0.25, 0.0, 0.0], transform["translation_m"])
            self.assertAlmostEqual(2 ** -0.5, transform["quaternion_xyzw"][2])
            self.assertAlmostEqual(2 ** -0.5, transform["quaternion_xyzw"][3])

    def test_revision_history_undo_redo_diff_and_stale_conflict(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            case = Path(directory) / "cad_fixture"
            install_active_worker_output(case)
            source_dir = case / ".prepfoam" / "freecad" / "source"
            source_dir.mkdir(exist_ok=True)
            (source_dir / "fixture.step").write_bytes(b"ISO-10303-21;")

            def fake_worker(source: Path, destination: Path, transforms=None, model_spec=None):
                write_worker_output(destination, source.name)
                manifest_path = destination / "manifest.json"
                manifest = json.loads(manifest_path.read_text())
                manifest["bodies"][0]["transform"] = (transforms or {}).get(
                    "Solid_Imported_Fixture", manifest["bodies"][0]["transform"],
                )
                manifest_path.write_text(json.dumps(manifest))
                return manifest

            app = FastAPI()
            app.include_router(freecad_api.router)
            with (
                patch.object(freecad_api, "validate_case_path", return_value=case),
                patch.object(openscad_api, "CASES_ROOT", case.parent),
                patch.object(freecad_api, "_worker", side_effect=fake_worker),
            ):
                client = TestClient(app)
                transformed = client.post("/freecad/transform", json={
                    "case_path": str(case),
                    "transforms": {"Solid_Imported_Fixture": {"translation_m": [0.5, 0, 0]}},
                })
                self.assertEqual(200, transformed.status_code, transformed.text)
                transform_revision = transformed.json()["workflow_patch"]["geometry"]["params"]["cad_revision_id"]
                revisions = list_revisions(case)
                self.assertEqual(["baseline_import", "transform3d"], [item["operation"]["type"] for item in revisions])
                baseline_revision = revisions[0]["revision_id"]

                patched = client.post("/freecad/patches/upsert", json={
                    "case_path": str(case),
                    "base_revision_id": transform_revision,
                    "name": "cooling_inlet",
                    "semantic": "inlet",
                    "face_ids": [FACE_ID],
                })
                self.assertEqual(200, patched.status_code, patched.text)
                patch_revision = patched.json()["workflow_patch"]["geometry"]["params"]["cad_revision_id"]
                diff = client.post("/freecad/revisions/diff", json={
                    "case_path": str(case),
                    "left_revision_id": transform_revision,
                    "right_revision_id": patch_revision,
                })
                self.assertEqual(200, diff.status_code, diff.text)
                self.assertTrue(diff.json()["patches"]["changed"])

                undone = client.post("/freecad/revisions/undo", json={
                    "case_path": str(case), "base_revision_id": patch_revision,
                })
                self.assertEqual(200, undone.status_code, undone.text)
                self.assertEqual(transform_revision, current_revision_id(case))
                self.assertEqual((), load_patch_manifest(case).groups)
                redone = client.post("/freecad/revisions/redo", json={
                    "case_path": str(case), "base_revision_id": transform_revision,
                })
                self.assertEqual(200, redone.status_code, redone.text)
                self.assertEqual(patch_revision, current_revision_id(case))
                self.assertEqual("cooling_inlet", load_patch_manifest(case).groups[0].name)

                stale = client.post("/freecad/patches/upsert", json={
                    "case_path": str(case),
                    "base_revision_id": transform_revision,
                    "name": "stale_wall",
                    "semantic": "wall",
                    "face_ids": [FACE_ID],
                })
                self.assertEqual(409, stale.status_code, stale.text)
                self.assertEqual(patch_revision, current_revision_id(case))
                self.assertEqual(3, len(list_revisions(case)))

                switched = client.post("/freecad/revisions/switch", json={
                    "case_path": str(case),
                    "base_revision_id": patch_revision,
                    "revision_id": baseline_revision,
                })
                self.assertEqual(200, switched.status_code, switched.text)
                self.assertEqual(baseline_revision, current_revision_id(case))

    def test_failed_worker_does_not_create_transform_revision(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            case = Path(directory) / "cad_fixture"
            install_active_worker_output(case)
            source_dir = case / ".prepfoam" / "freecad" / "source"
            source_dir.mkdir(exist_ok=True)
            (source_dir / "fixture.step").write_bytes(b"ISO-10303-21;")
            app = FastAPI()
            app.include_router(freecad_api.router)
            with (
                patch.object(freecad_api, "validate_case_path", return_value=case),
                patch.object(freecad_api, "_worker", side_effect=HTTPException(422, "worker failed")),
            ):
                client = TestClient(app, raise_server_exceptions=False)
                response = client.post("/freecad/transform", json={
                    "case_path": str(case),
                    "transforms": {"Solid_Imported_Fixture": {"translation_m": [0.5, 0, 0]}},
                })
            self.assertEqual(422, response.status_code)
            revisions = list_revisions(case)
            self.assertEqual(["baseline_import"], [item["operation"]["type"] for item in revisions])

    def test_entity_rename_is_revisioned_validate_is_read_only_and_undo_restores_name(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            case = Path(directory) / "cad_fixture"
            install_active_worker_output(case)
            def fake_worker(source: Path, destination: Path, transforms=None, model_spec=None):
                write_worker_output(destination, source.name)
                return json.loads((destination / "manifest.json").read_text())

            app = FastAPI()
            app.include_router(freecad_api.router)
            with (
                patch.object(freecad_api, "validate_case_path", return_value=case),
                patch.object(openscad_api, "CASES_ROOT", case.parent),
                patch.object(freecad_api, "_worker", side_effect=fake_worker),
            ):
                client = TestClient(app)
                renamed = client.post("/freecad/entities/rename", json={
                    "case_path": str(case),
                    "entity_id": "cad_entity_0123456789abcdef",
                    "name": "supply_plenum",
                    "actor": "AI",
                })
                self.assertEqual(200, renamed.status_code, renamed.text)
                params = renamed.json()["workflow_patch"]["geometry"]["params"]
                self.assertEqual("supply_plenum", params["modules"][0]["display_name"])
                self.assertEqual("Fixture", params["modules"][0]["source_label"])
                rename_revision = params["cad_revision_id"]
                baseline_revision = list_revisions(case)[0]["revision_id"]
                self.assertEqual("rename_entity", list_revisions(case)[-1]["operation"]["type"])
                self.assertEqual(
                    {"cad_entity_0123456789abcdef": "supply_plenum"},
                    load_entity_names(case).names,
                )

                transformed = client.post("/freecad/transform", json={
                    "case_path": str(case),
                    "base_revision_id": rename_revision,
                    "transforms": {
                        "cad_entity_0123456789abcdef": {"translation_m": [0.1, 0, 0]},
                    },
                })
                self.assertEqual(200, transformed.status_code, transformed.text)
                transform_revision = transformed.json()["workflow_patch"]["geometry"]["params"]["cad_revision_id"]
                self.assertEqual("supply_plenum", load_entity_names(case).names["cad_entity_0123456789abcdef"])

                reloaded = case_api._build_workflow_patch(case, {
                    "workflow": {"geometry": {
                        "case_path": str(case),
                        "params": {
                            "source": "freecad",
                            "modules": [{"name": "Solid_Imported_Fixture"}],
                            "mesh_pending": False,
                        },
                    }},
                })
                reloaded_module = reloaded["geometry"]["params"]["modules"][0]
                self.assertEqual("supply_plenum", reloaded_module["display_name"])
                self.assertEqual("cad_entity_0123456789abcdef", reloaded_module["entity_id"])
                self.assertEqual(1, len(reloaded_module["faces"]))

                before_count = len(list_revisions(case))
                validation = client.post("/freecad/validate", json={"case_path": str(case)})
                self.assertEqual(200, validation.status_code, validation.text)
                self.assertEqual("passed", validation.json()["status"])
                self.assertFalse(validation.json()["patch_ready"])
                self.assertEqual(before_count, len(list_revisions(case)))
                self.assertTrue(revision_diff(case, baseline_revision, rename_revision)["entity_names"]["changed"])

                undone = client.post("/freecad/revisions/undo", json={
                    "case_path": str(case), "base_revision_id": transform_revision,
                })
                self.assertEqual(200, undone.status_code, undone.text)
                self.assertEqual("supply_plenum", load_entity_names(case).names["cad_entity_0123456789abcdef"])
                undone = client.post("/freecad/revisions/undo", json={
                    "case_path": str(case), "base_revision_id": rename_revision,
                })
                self.assertEqual(200, undone.status_code, undone.text)
                self.assertEqual({}, load_entity_names(case).names)

    def test_face_display_names_are_revisioned_and_legacy_name_files_remain_compatible(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            case = Path(directory) / "cad_fixture"
            install_active_worker_output(case)
            names_path = case / ".prepfoam" / "freecad" / "entity-names.json"
            names_path.write_text(json.dumps({
                "schema_version": 1,
                "names": {"cad_entity_0123456789abcdef": "air handler"},
            }))
            legacy_names = load_entity_names(case)
            self.assertEqual({}, legacy_names.face_names)
            manifest = load_freecad_manifest(case)
            descriptors = manifest_body_descriptors(case, manifest)
            self.assertEqual("air handler", descriptors[0]["display_name"])
            self.assertEqual("inferred", descriptors[0]["faces"][0]["name_origin"])
            self.assertEqual("top plane", descriptors[0]["faces"][0]["display_name"])

            app = FastAPI()
            app.include_router(freecad_api.router)
            with (
                patch.object(freecad_api, "validate_case_path", return_value=case),
                patch.object(openscad_api, "CASES_ROOT", case.parent),
            ):
                client = TestClient(app)
                baseline_revision = ensure_revision_baseline(case)["revision_id"]
                renamed = client.post("/freecad/faces/rename", json={
                    "case_path": str(case),
                    "face_id": FACE_ID,
                    "name": "supply inlet face",
                    "base_revision_id": baseline_revision,
                    "actor": "user",
                })
                self.assertEqual(200, renamed.status_code, renamed.text)
                params = renamed.json()["workflow_patch"]["geometry"]["params"]
                face = params["modules"][0]["faces"][0]
                self.assertEqual(FACE_ID, face["face_id"])
                self.assertEqual("supply inlet face", face["display_name"])
                self.assertEqual("user", face["name_origin"])
                rename_revision = params["cad_revision_id"]
                self.assertEqual("rename_face", list_revisions(case)[-1]["operation"]["type"])
                self.assertEqual("supply inlet face", load_entity_names(case).face_names[FACE_ID])
                self.assertTrue(revision_diff(case, baseline_revision, rename_revision)["face_names"]["changed"])

                undone = client.post("/freecad/revisions/undo", json={
                    "case_path": str(case), "base_revision_id": rename_revision,
                })
                self.assertEqual(200, undone.status_code, undone.text)
                restored = undone.json()["workflow_patch"]["geometry"]["params"]["modules"][0]["faces"][0]
                self.assertEqual(FACE_ID, restored["face_id"])
                self.assertEqual("inferred", restored["name_origin"])
                self.assertEqual({}, load_entity_names(case).face_names)

    def test_topology_revision_does_not_inherit_face_name_by_display_text(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            case = Path(directory) / "cad_fixture"
            install_active_worker_output(case)
            baseline = ensure_revision_baseline(case)["revision_id"]
            named = create_revision(
                case,
                operation=RevisionOperation(
                    type="rename_face", parameters={"face_id": FACE_ID, "name": "north outlet"},
                ),
                actor="user",
                patch_manifest=load_patch_manifest(case),
                entity_names=CadEntityNames(face_names={FACE_ID: "north outlet"}),
                expected_parent=baseline,
            )
            worker_output = Path(directory) / "worker-output"
            write_worker_output(worker_output)
            replacement_id = "cad_entity_0123456789abcdef_face_aaaaaaaaaaaaaaaa"
            manifest_path = worker_output / "manifest.json"
            manifest = json.loads(manifest_path.read_text())
            manifest["bodies"][0]["faces"][0]["face_id"] = replacement_id
            manifest["bodies"][0]["faces"][0]["stl_path"] = f".prepfoam/freecad/faces/{replacement_id}.stl"
            manifest_path.write_text(json.dumps(manifest))
            (worker_output / "faces" / FACE_ID).with_suffix(".stl").rename(
                worker_output / "faces" / f"{replacement_id}.stl"
            )

            create_revision(
                case,
                operation=RevisionOperation(type="boolean_apply", parameters={"kind": "cut"}),
                actor="user",
                patch_manifest=CadPatchManifest(),
                worker_output=worker_output,
                transforms={},
                entity_names=load_entity_names(case),
                expected_parent=named["revision_id"],
            )
            self.assertEqual({}, load_entity_names(case).face_names)
            descriptor = manifest_body_descriptors(case, load_freecad_manifest(case))[0]["faces"][0]
            self.assertEqual(replacement_id, descriptor["face_id"])
            self.assertEqual("inferred", descriptor["name_origin"])

    def test_primitive_endpoint_persists_model_spec_and_revision(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            case = Path(directory) / "cad_fixture"
            install_active_worker_output(case)
            source_dir = case / ".prepfoam" / "freecad" / "source"
            source_dir.mkdir(exist_ok=True)
            (source_dir / "fixture.step").write_bytes(b"ISO-10303-21;")
            captured = {}

            def fake_worker(source: Path, destination: Path, transforms=None, model_spec=None):
                captured["model_spec"] = model_spec
                write_worker_output(destination, source.name)
                primitive = model_spec.primitives[0]
                manifest_path = destination / "manifest.json"
                manifest = json.loads(manifest_path.read_text())
                primitive_face_id = f"{primitive.entity_id}_face_aaaaaaaaaaaaaaaa"
                body_name = "Solid_Primitive_EquipmentPlinth"
                body = {
                    **manifest["bodies"][0],
                    "name": body_name,
                    "entity_id": primitive.entity_id,
                    "label": primitive.definition.name,
                    "source_kind": "primitive",
                    "primitive": primitive.definition.model_dump(mode="json"),
                    "stl_path": f".prepfoam/geometry/{body_name}.stl",
                    "faces": [{
                        **manifest["bodies"][0]["faces"][0],
                        "face_id": primitive_face_id,
                        "entity_id": primitive.entity_id,
                        "stl_path": f".prepfoam/freecad/faces/{primitive_face_id}.stl",
                    }],
                }
                manifest["bodies"].append(body)
                manifest_path.write_text(json.dumps(manifest))
                (destination / "geometry" / f"{body_name}.stl").write_text(ASCII_STL)
                (destination / "faces" / f"{primitive_face_id}.stl").write_text(ASCII_STL)
                (destination / "model-spec.json").write_text(model_spec.model_dump_json(indent=2))
                return manifest

            app = FastAPI()
            app.include_router(freecad_api.router)
            with (
                patch.object(freecad_api, "validate_case_path", return_value=case),
                patch.object(freecad_api, "_worker", side_effect=fake_worker),
                patch.object(openscad_api, "CASES_ROOT", case.parent),
            ):
                response = TestClient(app).post("/freecad/primitives", json={
                    "case_path": str(case),
                    "primitive": {
                        "kind": "box", "name": "equipment_plinth",
                        "size_m": [1.0, 0.6, 0.2], "origin_m": [0, 0, 0],
                    },
                })
            self.assertEqual(200, response.status_code, response.text)
            self.assertEqual("box", captured["model_spec"].primitives[0].definition.kind)
            self.assertEqual(1, len(json.loads((case / FREECAD_MODEL_SPEC).read_text())["primitives"]))
            self.assertEqual("create_primitive", list_revisions(case)[-1]["operation"]["type"])
            modules = response.json()["workflow_patch"]["geometry"]["params"]["modules"]
            self.assertEqual(2, len(modules))


@unittest.skipUnless(
    os.environ.get("PREPFOAM_RUN_FREECAD_INTEGRATION") == "1",
    "set PREPFOAM_RUN_FREECAD_INTEGRATION=1 to run the installed FreeCAD worker",
)
class InstalledFreeCadTests(unittest.TestCase):
    def test_real_named_parameter_preview_apply_patch_rematch_and_undo(self) -> None:
        command = Path(os.environ.get(
            "PREPFOAM_FREECAD_CMD",
            ROOT / "tools/freecad-1.1.3/usr/bin/freecadcmd",
        ))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.FCStd"
            creator = root / "create.py"
            creator.write_text(
                "import FreeCAD as App\nimport Part\n"
                "d=App.newDocument('Fixture')\n"
                "o=d.addObject('Part::Feature','Seed')\n"
                "o.Label='Seed'\n"
                "o.Shape=Part.makeBox(100,100,100,App.Vector(10000,0,0))\n"
                f"d.saveAs({str(source)!r})\nraise SystemExit(0)\n"
            )
            created = subprocess.run([str(command), str(creator)], capture_output=True, text=True)
            self.assertEqual(0, created.returncode, created.stdout + created.stderr)
            initial_output = root / "initial"
            converted = subprocess.run(
                [str(command), str(ROOT / "scripts/freecad_worker.py")], capture_output=True, text=True,
                env={**os.environ, "PREPFOAM_FREECAD_SOURCE": str(source), "PREPFOAM_FREECAD_OUTPUT": str(initial_output)},
            )
            self.assertEqual(0, converted.returncode, converted.stdout[-4000:] + converted.stderr[-4000:])
            case = root / "cases" / "parameter_case"
            immutable_source = case / ".prepfoam" / "freecad" / "source" / source.name
            immutable_source.parent.mkdir(parents=True)
            shutil.copy2(source, immutable_source)
            initial = create_revision(
                case, operation=RevisionOperation(type="import", parameters={}), actor="user",
                patch_manifest=CadPatchManifest(), worker_output=initial_output, transforms={},
            )
            app = FastAPI()
            app.include_router(freecad_api.router)
            with (
                patch.object(freecad_api, "validate_case_path", return_value=case),
                patch.object(freecad_api, "_freecad_command", return_value=command),
                patch.object(openscad_api, "CASES_ROOT", case.parent),
            ):
                client = TestClient(app)
                primitive = client.post("/freecad/primitives", json={
                    "case_path": str(case), "base_revision_id": initial["revision_id"],
                    "primitive": {"kind": "box", "name": "editable_box", "size_m": [1, 1, 1]},
                })
                self.assertEqual(200, primitive.status_code, primitive.text)
                primitive_params = primitive.json()["workflow_patch"]["geometry"]["params"]
                primitive_module = next(item for item in primitive_params["modules"] if item["source_label"] == "editable_box")
                self.assertEqual("editable_primitive", primitive_module["cad_model_type"])
                self.assertEqual(1.0, primitive_module["editable_parameters"]["size_x_m"])
                top_face = next(face for face in primitive_module["faces"] if face.get("normal", [0, 0, 0])[2] > 0.9)
                assigned = client.post("/freecad/patches/upsert", json={
                    "case_path": str(case), "name": "heated_top", "semantic": "wall",
                    "face_ids": [top_face["face_id"]], "base_revision_id": primitive_params["cad_revision_id"],
                })
                self.assertEqual(200, assigned.status_code, assigned.text)
                base_revision = assigned.json()["workflow_patch"]["geometry"]["params"]["cad_revision_id"]
                preview = client.post("/freecad/parameters/preview", json={
                    "case_path": str(case), "base_revision_id": base_revision,
                    "edit": {
                        "entity_id": primitive_module["entity_id"], "parameter_name": "size_x_m", "value_m": 2.0,
                    },
                })
                self.assertEqual(200, preview.status_code, preview.text)
                preview_data = preview.json()
                self.assertEqual(base_revision, current_revision_id(case))
                self.assertEqual(1.0, preview_data["old_value_m"])
                self.assertEqual(2.0, preview_data["new_value_m"])
                self.assertTrue(preview_data["apply_allowed"])
                applied = client.post("/freecad/parameters/apply", json={
                    "case_path": str(case), "base_revision_id": base_revision,
                    "preview_id": preview_data["preview_id"],
                })
                self.assertEqual(200, applied.status_code, applied.text)
                applied_params = applied.json()["workflow_patch"]["geometry"]["params"]
                edited_body = next(body for body in load_freecad_manifest(case)["bodies"] if body["label"] == "editable_box")
                self.assertAlmostEqual(2.0, edited_body["volume_m3"], places=6)
                self.assertEqual(2.0, next(item for item in applied_params["modules"] if item["source_label"] == "editable_box")["editable_parameters"]["size_x_m"])
                current_faces = {
                    face["face_id"] for body in load_freecad_manifest(case)["bodies"] for face in body["faces"]
                }
                self.assertTrue(set(load_patch_manifest(case).groups[0].face_ids).issubset(current_faces))
                edited_revision = applied_params["cad_revision_id"]
                undone = client.post("/freecad/revisions/undo", json={
                    "case_path": str(case), "base_revision_id": edited_revision,
                })
                self.assertEqual(200, undone.status_code, undone.text)
                restored = next(body for body in load_freecad_manifest(case)["bodies"] if body["label"] == "editable_box")
                self.assertAlmostEqual(1.0, restored["volume_m3"], places=6)

    def test_real_export_external_reimport_diff_validation_and_undo(self) -> None:
        command = Path(os.environ.get(
            "PREPFOAM_FREECAD_CMD",
            ROOT / "tools/freecad-1.1.3/usr/bin/freecadcmd",
        ))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.FCStd"
            external = root / "external-edited.FCStd"
            creator = root / "create.py"
            creator.write_text(
                "import FreeCAD as App\nimport Part\n"
                "d=App.newDocument('Original')\n"
                "o=d.addObject('Part::Feature','Domain')\n"
                "o.Label='Domain'\n"
                "o.Shape=Part.makeBox(1000,1000,1000)\n"
                f"d.saveAs({str(source)!r})\n"
                "e=App.newDocument('ExternalEdit')\n"
                "p=e.addObject('Part::Feature','Domain')\n"
                "p.Label='Domain'\n"
                "p.Shape=Part.makeBox(1500,1000,1000)\n"
                f"e.saveAs({str(external)!r})\nraise SystemExit(0)\n"
            )
            created = subprocess.run([str(command), str(creator)], capture_output=True, text=True)
            self.assertEqual(0, created.returncode, created.stdout + created.stderr)
            initial_output = root / "initial"
            converted = subprocess.run(
                [str(command), str(ROOT / "scripts/freecad_worker.py")],
                capture_output=True, text=True,
                env={**os.environ, "PREPFOAM_FREECAD_SOURCE": str(source), "PREPFOAM_FREECAD_OUTPUT": str(initial_output)},
            )
            self.assertEqual(0, converted.returncode, converted.stdout[-4000:] + converted.stderr[-4000:])
            case = root / "cases" / "external_case"
            immutable_source = case / ".prepfoam" / "freecad" / "source" / source.name
            immutable_source.parent.mkdir(parents=True)
            shutil.copy2(source, immutable_source)
            initial = create_revision(
                case,
                operation=RevisionOperation(type="import", parameters={"source_name": source.name}),
                actor="user", patch_manifest=CadPatchManifest(), worker_output=initial_output, transforms={},
            )
            app = FastAPI()
            app.include_router(freecad_api.router)
            with (
                patch.object(freecad_api, "validate_case_path", return_value=case),
                patch.object(freecad_api, "_freecad_command", return_value=command),
                patch.object(freecad_api.settings, "prepfoam_allow_local_freecad_gui", False),
                patch.object(openscad_api, "CASES_ROOT", case.parent),
            ):
                client = TestClient(app)
                exported = client.post("/freecad/export", json={
                    "case_path": str(case), "revision_id": initial["revision_id"], "format": "fcstd",
                })
                self.assertEqual(200, exported.status_code, exported.text)
                working = exported.json()
                self.assertTrue((case / ".prepfoam" / "freecad" / "working-copies" / working["working_copy_id"] / working["filename"]).is_file())
                with external.open("rb") as stream:
                    reimported = client.post(
                        "/freecad/reimport",
                        data={
                            "case_path": str(case), "base_revision_id": initial["revision_id"],
                            "reference_revision_id": initial["revision_id"],
                        },
                        files={"file": (external.name, stream, "application/octet-stream")},
                    )
                self.assertEqual(200, reimported.status_code, reimported.text)
                result = reimported.json()
                edited_revision = result["workflow_patch"]["geometry"]["params"]["cad_revision_id"]
                self.assertAlmostEqual(1.5, load_freecad_manifest(case)["bodies"][0]["volume_m3"], places=6)
                self.assertEqual("external_freecad", load_source_ref(case).origin)
                self.assertEqual("passed", list_revisions(case)[-1]["validation"]["status"])
                self.assertTrue(result["revision_diff"]["entities"]["added"])
                self.assertTrue(result["revision_diff"]["entities"]["removed"])
                undone = client.post("/freecad/revisions/undo", json={
                    "case_path": str(case), "base_revision_id": edited_revision,
                })
                self.assertEqual(200, undone.status_code, undone.text)
                self.assertAlmostEqual(1.0, load_freecad_manifest(case)["bodies"][0]["volume_m3"], places=6)
                self.assertEqual("initial_import", load_source_ref(case).origin)
                self.assertTrue(immutable_source.is_file())

    def test_real_boolean_endpoint_requires_preview_then_applies_and_undoes(self) -> None:
        command = Path(os.environ.get(
            "PREPFOAM_FREECAD_CMD",
            ROOT / "tools/freecad-1.1.3/usr/bin/freecadcmd",
        ))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.FCStd"
            creator = root / "create.py"
            creator.write_text(
                "import FreeCAD as App\nimport Part\n"
                "d=App.newDocument('Fixture')\n"
                "o=d.addObject('Part::Feature','Domain')\n"
                "o.Label='Domain'\n"
                "o.Shape=Part.makeBox(2000,2000,2000)\n"
                f"d.saveAs({str(source)!r})\nraise SystemExit(0)\n"
            )
            created = subprocess.run([str(command), str(creator)], capture_output=True, text=True)
            self.assertEqual(0, created.returncode, created.stdout + created.stderr)
            initial_output = root / "initial"
            environment = {
                **os.environ,
                "PREPFOAM_FREECAD_SOURCE": str(source),
                "PREPFOAM_FREECAD_OUTPUT": str(initial_output),
            }
            converted = subprocess.run(
                [str(command), str(ROOT / "scripts/freecad_worker.py")],
                capture_output=True, text=True, env=environment,
            )
            self.assertEqual(0, converted.returncode, converted.stdout[-4000:] + converted.stderr[-4000:])
            case = root / "cases" / "boolean_case"
            immutable_source = case / ".prepfoam" / "freecad" / "source" / source.name
            immutable_source.parent.mkdir(parents=True)
            shutil.copy2(source, immutable_source)
            initial = create_revision(
                case,
                operation=RevisionOperation(type="import", parameters={"source_name": source.name}),
                actor="user", patch_manifest=CadPatchManifest(), worker_output=initial_output, transforms={},
            )
            app = FastAPI()
            app.include_router(freecad_api.router)
            with (
                patch.object(freecad_api, "validate_case_path", return_value=case),
                patch.object(freecad_api, "_freecad_command", return_value=command),
                patch.object(openscad_api, "CASES_ROOT", case.parent),
            ):
                client = TestClient(app)
                primitive = client.post("/freecad/primitives", json={
                    "case_path": str(case), "base_revision_id": initial["revision_id"],
                    "primitive": {"kind": "box", "name": "obstacle", "size_m": [1, 1, 1], "origin_m": [0.5, 0.5, 0.5]},
                })
                self.assertEqual(200, primitive.status_code, primitive.text)
                params = primitive.json()["workflow_patch"]["geometry"]["params"]
                base_revision = params["cad_revision_id"]
                imported_id = next(module["entity_id"] for module in params["modules"] if module["source_label"] == "Domain")
                obstacle_id = next(module["entity_id"] for module in params["modules"] if module["source_label"] == "obstacle")
                preview = client.post("/freecad/booleans/preview", json={
                    "case_path": str(case), "base_revision_id": base_revision,
                    "kind": "cut", "operand_entity_ids": [imported_id, obstacle_id], "result_name": "fluid_volume",
                })
                self.assertEqual(200, preview.status_code, preview.text)
                preview_data = preview.json()
                self.assertTrue(preview_data["apply_allowed"])
                self.assertAlmostEqual(7.0, preview_data["after"]["volume_m3"], places=6)
                self.assertTrue(preview_data["preview_modules"])
                self.assertEqual(base_revision, current_revision_id(case))
                self.assertEqual(2, len(list_revisions(case)))
                applied = client.post("/freecad/booleans/apply", json={
                    "case_path": str(case), "base_revision_id": base_revision,
                    "preview_id": preview_data["preview_id"],
                })
                self.assertEqual(200, applied.status_code, applied.text)
                result_params = applied.json()["workflow_patch"]["geometry"]["params"]
                applied_revision = result_params["cad_revision_id"]
                self.assertNotEqual(base_revision, applied_revision)
                self.assertEqual("cut", list_revisions(case)[-1]["operation"]["type"])
                self.assertEqual(1, len(load_freecad_manifest(case)["bodies"]))
                stale = client.post("/freecad/booleans/apply", json={
                    "case_path": str(case), "base_revision_id": base_revision,
                    "preview_id": preview_data["preview_id"],
                })
                self.assertEqual(409, stale.status_code, stale.text)
                undone = client.post("/freecad/revisions/undo", json={
                    "case_path": str(case), "base_revision_id": applied_revision,
                })
                self.assertEqual(200, undone.status_code, undone.text)
                self.assertEqual(2, len(load_freecad_manifest(case)["bodies"]))
                preview_dir = case / ".prepfoam" / "freecad" / "previews" / preview_data["preview_id"]
                with (preview_dir / "manifest.json").open("a", encoding="utf-8") as stream:
                    stream.write("\n")
                tampered = client.post("/freecad/booleans/apply", json={
                    "case_path": str(case), "base_revision_id": base_revision,
                    "preview_id": preview_data["preview_id"],
                })
                self.assertEqual(409, tampered.status_code, tampered.text)

    def test_real_worker_runs_cut_fuse_common_and_fluid_domain(self) -> None:
        command = Path(os.environ.get(
            "PREPFOAM_FREECAD_CMD",
            ROOT / "tools/freecad-1.1.3/usr/bin/freecadcmd",
        ))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.FCStd"
            creator = root / "create.py"
            creator.write_text(
                "import FreeCAD as App\nimport Part\n"
                "d=App.newDocument('Fixture')\n"
                "o=d.addObject('Part::Feature','Seed')\n"
                "o.Label='UnrelatedSeed'\n"
                "o.Shape=Part.makeBox(100,100,100,App.Vector(10000,0,0))\n"
                f"d.saveAs({str(source)!r})\nraise SystemExit(0)\n"
            )
            created = subprocess.run([str(command), str(creator)], capture_output=True, text=True)
            self.assertEqual(0, created.returncode, created.stdout + created.stderr)

            for index, kind in enumerate(("cut", "fuse", "common", "extract_fluid_domain"), 1):
                if kind == "extract_fluid_domain":
                    first = EnclosurePrimitive(
                        name="enclosure", inner_size_m=(2, 2, 2), wall_thickness_m=0.1,
                    )
                    second = BoxPrimitive(name="obstacle", size_m=(0.5, 0.5, 0.5), origin_m=(0.5, 0.5, 0.5))
                else:
                    first = BoxPrimitive(name="base", size_m=(2, 2, 2))
                    second = BoxPrimitive(name="tool", size_m=(1, 1, 1), origin_m=(0.5, 0.5, 0.5))
                first_id = f"cad_entity_{index * 2:016x}"
                second_id = f"cad_entity_{index * 2 + 1:016x}"
                result_id = f"cad_entity_{100 + index:016x}"
                spec = CadModelSpec(
                    primitives=(
                        CadPrimitiveRecord(entity_id=first_id, definition=first),
                        CadPrimitiveRecord(entity_id=second_id, definition=second),
                    ),
                    operations=(CadBooleanOperation(
                        operation_id=f"cad_op_{index:016x}", kind=kind,
                        operand_entity_ids=(first_id, second_id),
                        result_entity_id=result_id, result_name=f"result_{kind}",
                    ),),
                )
                spec_path = root / f"spec-{kind}.json"
                spec_path.write_text(spec.model_dump_json(indent=2))
                output = root / f"output-{kind}"
                environment = {
                    **os.environ,
                    "PREPFOAM_FREECAD_SOURCE": str(source),
                    "PREPFOAM_FREECAD_OUTPUT": str(output),
                    "PREPFOAM_FREECAD_MODEL_SPEC": str(spec_path),
                }
                converted = subprocess.run(
                    [str(command), str(ROOT / "scripts/freecad_worker.py")],
                    capture_output=True, text=True, env=environment,
                )
                self.assertEqual(0, converted.returncode, converted.stdout[-4000:] + converted.stderr[-4000:])
                manifest = json.loads((output / "manifest.json").read_text())
                result = next(body for body in manifest["bodies"] if body["entity_id"] == result_id)
                self.assertTrue(result["valid"] and result["closed"])
                self.assertEqual(kind, result["topology_operation"]["kind"])
                if kind == "cut":
                    self.assertAlmostEqual(7.0, result["volume_m3"], places=6)
                elif kind == "extract_fluid_domain":
                    self.assertAlmostEqual(7.875, result["volume_m3"], places=6)
                elif kind == "common":
                    self.assertAlmostEqual(1.0, result["volume_m3"], places=6)
                else:
                    self.assertAlmostEqual(8.0, result["volume_m3"], places=6)

    def test_real_worker_generates_all_whitelisted_primitives_and_exports(self) -> None:
        command = Path(os.environ.get(
            "PREPFOAM_FREECAD_CMD",
            ROOT / "tools/freecad-1.1.3/usr/bin/freecadcmd",
        ))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.FCStd"
            creator = root / "create.py"
            creator.write_text(
                "import FreeCAD as App\n"
                "import Part\n"
                "d=App.newDocument('Fixture')\n"
                "o=d.addObject('Part::Feature','Seed')\n"
                "o.Label='Seed'\n"
                "o.Shape=Part.makeBox(100,100,100)\n"
                f"d.saveAs({str(source)!r})\n"
                "raise SystemExit(0)\n"
            )
            created = subprocess.run([str(command), str(creator)], capture_output=True, text=True)
            self.assertEqual(0, created.returncode, created.stdout + created.stderr)
            definitions = (
                BoxPrimitive(name="box_obstacle", size_m=(1, 0.5, 0.25), origin_m=(1, 0, 0)),
                CylinderPrimitive(name="round_column", radius_m=0.2, height_m=1, origin_m=(3, 0, 0)),
                SpherePrimitive(name="sensor_dome", radius_m=0.3, center_m=(4, 0, 0)),
                ConePrimitive(name="diffuser", radius1_m=0.3, radius2_m=0.1, height_m=0.5, origin_m=(5, 0, 0)),
                PipePrimitive(name="duct", inner_radius_m=0.15, outer_radius_m=0.2, length_m=1, origin_m=(6, 0, 0)),
                EnclosurePrimitive(name="room_shell", inner_size_m=(1, 1, 1), wall_thickness_m=0.1, origin_m=(8, 0, 0)),
            )
            spec = CadModelSpec(primitives=tuple(
                CadPrimitiveRecord(entity_id=f"cad_entity_{index:016x}", definition=definition)
                for index, definition in enumerate(definitions, 1)
            ))
            spec_path = root / "model-spec.json"
            spec_path.write_text(spec.model_dump_json(indent=2))
            output = root / "output"
            environment = {
                **os.environ,
                "PREPFOAM_FREECAD_SOURCE": str(source),
                "PREPFOAM_FREECAD_OUTPUT": str(output),
                "PREPFOAM_FREECAD_MODEL_SPEC": str(spec_path),
            }
            converted = subprocess.run(
                [str(command), str(ROOT / "scripts/freecad_worker.py")],
                capture_output=True, text=True, env=environment,
            )
            self.assertEqual(0, converted.returncode, converted.stdout + converted.stderr)
            manifest = json.loads((output / "manifest.json").read_text())
            primitives = [body for body in manifest["bodies"] if body["source_kind"] == "primitive"]
            self.assertEqual(6, len(primitives))
            self.assertEqual(
                {"box", "cylinder", "sphere", "cone", "pipe", "enclosure"},
                {body["primitive"]["kind"] for body in primitives},
            )
            self.assertTrue(all(body["valid"] and body["closed"] for body in primitives))
            self.assertTrue((output / "model.FCStd").is_file())
            self.assertTrue((output / "model.step").is_file())
            self.assertTrue((output / "model.brep").is_file())
            self.assertEqual(spec.model_dump(mode="json"), json.loads((output / "model-spec.json").read_text()))

            transforms_path = root / "transforms.json"
            transforms_path.write_text(json.dumps({
                "Solid_Primitive_BoxObstacle": {
                    "schema_version": 1,
                    "translation_m": [0.5, 0, 0],
                    "quaternion_xyzw": [0, 0, 0, 1],
                    "center_m": [0, 0, 0],
                    "enabled": True,
                },
            }))
            moved_output = root / "moved"
            moved_environment = {
                **environment,
                "PREPFOAM_FREECAD_OUTPUT": str(moved_output),
                "PREPFOAM_FREECAD_TRANSFORMS": str(transforms_path),
            }
            moved = subprocess.run(
                [str(command), str(ROOT / "scripts/freecad_worker.py")],
                capture_output=True, text=True, env=moved_environment,
            )
            self.assertEqual(0, moved.returncode, moved.stdout + moved.stderr)
            moved_manifest = json.loads((moved_output / "manifest.json").read_text())
            box = next(body for body in moved_manifest["bodies"] if body["entity_id"] == "cad_entity_0000000000000001")
            self.assertEqual([1.5, 0.0, 0.0], box["bbox_min"])

    def test_real_topology_change_rematches_or_surfaces_uncertainty(self) -> None:
        command = Path(os.environ.get(
            "PREPFOAM_FREECAD_CMD",
            ROOT / "tools/freecad-1.1.3/usr/bin/freecadcmd",
        ))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.FCStd"
            target = root / "target.FCStd"
            creator = root / "topology.py"
            creator.write_text(
                "import FreeCAD as App\n"
                "import Part\n"
                "d=App.newDocument('Source')\n"
                "o=d.addObject('Part::Feature','Body')\n"
                "o.Label='Vessel'\n"
                "o.Shape=Part.makeBox(1000,1000,1000)\n"
                f"d.saveAs({str(source)!r})\n"
                "App.closeDocument(d.Name)\n"
                "d=App.newDocument('Target')\n"
                "o=d.addObject('Part::Feature','Body')\n"
                "o.Label='Vessel'\n"
                "base=Part.makeBox(1000,1000,1000)\n"
                "notch=Part.makeBox(100,100,100,App.Vector(900,900,900))\n"
                "o.Shape=base.cut(notch)\n"
                f"d.saveAs({str(target)!r})\n"
                "raise SystemExit(0)\n"
            )
            created = subprocess.run([str(command), str(creator)], capture_output=True, text=True)
            self.assertEqual(0, created.returncode, created.stdout + created.stderr)

            manifests = []
            for index, path in enumerate((source, target)):
                output = root / f"output-{index}"
                environment = {
                    **os.environ,
                    "PREPFOAM_FREECAD_SOURCE": str(path),
                    "PREPFOAM_FREECAD_OUTPUT": str(output),
                }
                converted = subprocess.run(
                    [str(command), str(ROOT / "scripts/freecad_worker.py")],
                    capture_output=True, text=True, env=environment,
                )
                self.assertEqual(0, converted.returncode, converted.stdout + converted.stderr)
                manifests.append(json.loads((output / "manifest.json").read_text()))
            source_face = next(
                face for face in manifests[0]["bodies"][0]["faces"]
                if face.get("normal", [0, 0, 0])[2] > 0.9
            )
            patches = CadPatchManifest(groups=(CadPatchGroup(
                patch_id="cad_patch_top", name="top", semantic="wall",
                face_ids=(source_face["face_id"],),
            ),))
            result = rematch_patch_manifest(manifests[0], manifests[1], patches)
            decision = result.rematches[0]
            self.assertEqual("matched", decision.status)
            if decision.status == "matched":
                target_face = next(
                    face for face in manifests[1]["bodies"][0]["faces"]
                    if face["face_id"] == decision.target_face_id
                )
                self.assertGreater(target_face.get("normal", [0, 0, 0])[2], 0.9)
            else:
                self.assertEqual((source_face["face_id"],), result.groups[0].face_ids)

    def test_worker_imports_fcstd_and_exports_metre_stl(self) -> None:
        command = Path(os.environ.get(
            "PREPFOAM_FREECAD_CMD",
            ROOT / "tools/freecad-1.1.3/usr/bin/freecadcmd",
        ))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.FCStd"
            creator = root / "create.py"
            creator.write_text(
                "import FreeCAD as App\n"
                "import Part\n"
                "d=App.newDocument('Fixture')\n"
                "o=d.addObject('Part::Feature','Box')\n"
                "o.Label='Box'\n"
                "o.Shape=Part.makeBox(1000,500,250)\n"
                f"d.saveAs({str(source)!r})\n"
                "raise SystemExit(0)\n"
            )
            created = subprocess.run([str(command), str(creator)], capture_output=True, text=True)
            self.assertEqual(0, created.returncode, created.stdout + created.stderr)
            output = root / "output"
            environment = {
                **os.environ,
                "PREPFOAM_FREECAD_SOURCE": str(source),
                "PREPFOAM_FREECAD_OUTPUT": str(output),
            }
            converted = subprocess.run(
                [str(command), str(ROOT / "scripts/freecad_worker.py")],
                capture_output=True, text=True, env=environment,
            )
            self.assertEqual(0, converted.returncode, converted.stdout + converted.stderr)
            manifest = json.loads((output / "manifest.json").read_text())
            self.assertEqual("1.1.3", manifest["freecad_version"])
            self.assertEqual([0.0, 0.0, 0.0], manifest["bodies"][0]["bbox_min"])
            self.assertEqual([1.0, 0.5, 0.25], manifest["bodies"][0]["bbox_max"])
            self.assertTrue((output / "geometry" / manifest["bodies"][0]["name"]).with_suffix(".stl").is_file())
            faces = manifest["bodies"][0]["faces"]
            self.assertEqual(6, len(faces))
            self.assertTrue(all("Face" not in face["face_id"] for face in faces))
            self.assertTrue(all((output / "faces" / f"{face['face_id']}.stl").is_file() for face in faces))
            self.assertTrue(all(len(face["adjacent_face_ids"]) == 4 for face in faces))
            case = root / "case"
            freecad_dir = case / ".prepfoam" / "freecad"
            freecad_dir.mkdir(parents=True)
            (freecad_dir / "manifest.json").write_text((output / "manifest.json").read_text())
            patches = CadPatchManifest(groups=(
                CadPatchGroup(patch_id="cad_patch_inlet", name="inlet", semantic="inlet", face_ids=(faces[0]["face_id"],)),
                CadPatchGroup(patch_id="cad_patch_outlet", name="outlet", semantic="outlet", face_ids=(faces[1]["face_id"],)),
            ))
            save_patch_manifest(case, manifest, patches)
            reloaded = load_patch_manifest(case)
            self.assertEqual(("inlet", "outlet"), tuple(group.name for group in reloaded.groups))

    def test_worker_rotation_matches_transform3d_convention(self) -> None:
        command = Path(os.environ.get(
            "PREPFOAM_FREECAD_CMD",
            ROOT / "tools/freecad-1.1.3/usr/bin/freecadcmd",
        ))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.FCStd"
            creator = root / "create.py"
            creator.write_text(
                "import FreeCAD as App\n"
                "import Part\n"
                "d=App.newDocument('Fixture')\n"
                "o=d.addObject('Part::Feature','Box')\n"
                "o.Label='Box'\n"
                "o.Shape=Part.makeBox(1000,500,250)\n"
                f"d.saveAs({str(source)!r})\n"
                "raise SystemExit(0)\n"
            )
            created = subprocess.run([str(command), str(creator)], capture_output=True, text=True)
            self.assertEqual(0, created.returncode, created.stdout + created.stderr)
            transforms = root / "transforms.json"
            transforms.write_text(json.dumps({
                "Solid_Imported_Box": {
                    "schema_version": 1,
                    "translation_m": [0, 0, 0],
                    "quaternion_xyzw": [0, 0, 2 ** -0.5, 2 ** -0.5],
                    "center_m": [0, 0, 0],
                    "enabled": True,
                },
            }))
            output = root / "output"
            environment = {
                **os.environ,
                "PREPFOAM_FREECAD_SOURCE": str(source),
                "PREPFOAM_FREECAD_OUTPUT": str(output),
                "PREPFOAM_FREECAD_TRANSFORMS": str(transforms),
            }
            converted = subprocess.run(
                [str(command), str(ROOT / "scripts/freecad_worker.py")],
                capture_output=True, text=True, env=environment,
            )
            self.assertEqual(0, converted.returncode, converted.stdout + converted.stderr)
            body = json.loads((output / "manifest.json").read_text())["bodies"][0]
            for actual, expected in zip(body["bbox_min"], (-0.5, 0.0, 0.0)):
                self.assertAlmostEqual(expected, actual, places=8)
            for actual, expected in zip(body["bbox_max"], (0.0, 1.0, 0.25)):
                self.assertAlmostEqual(expected, actual, places=8)

    def test_real_worker_revisions_preserve_patch_identity_and_undo(self) -> None:
        command = Path(os.environ.get(
            "PREPFOAM_FREECAD_CMD",
            ROOT / "tools/freecad-1.1.3/usr/bin/freecadcmd",
        ))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.FCStd"
            creator = root / "create.py"
            creator.write_text(
                "import FreeCAD as App\n"
                "import Part\n"
                "d=App.newDocument('Fixture')\n"
                "o=d.addObject('Part::Feature','Box')\n"
                "o.Label='Box'\n"
                "o.Shape=Part.makeBox(1000,500,250)\n"
                f"d.saveAs({str(source)!r})\n"
                "raise SystemExit(0)\n"
            )
            created = subprocess.run([str(command), str(creator)], capture_output=True, text=True)
            self.assertEqual(0, created.returncode, created.stdout + created.stderr)

            def run_worker(output: Path, transforms: dict | None = None) -> dict:
                environment = {
                    **os.environ,
                    "PREPFOAM_FREECAD_SOURCE": str(source),
                    "PREPFOAM_FREECAD_OUTPUT": str(output),
                }
                if transforms is not None:
                    transforms_path = output.parent / f"{output.name}.transforms.json"
                    transforms_path.write_text(json.dumps(transforms))
                    environment["PREPFOAM_FREECAD_TRANSFORMS"] = str(transforms_path)
                result = subprocess.run(
                    [str(command), str(ROOT / "scripts/freecad_worker.py")],
                    capture_output=True, text=True, env=environment,
                )
                self.assertEqual(0, result.returncode, result.stdout + result.stderr)
                return json.loads((output / "manifest.json").read_text())

            first_output = root / "first"
            first_manifest = run_worker(first_output)
            case = root / "case"
            immutable_source = case / ".prepfoam" / "freecad" / "source" / source.name
            immutable_source.parent.mkdir(parents=True)
            shutil.copy2(source, immutable_source)
            face_id = first_manifest["bodies"][0]["faces"][0]["face_id"]
            patches = CadPatchManifest(groups=(CadPatchGroup(
                patch_id="cad_patch_inlet", name="inlet", semantic="inlet", face_ids=(face_id,),
            ),))
            initial = create_revision(
                case,
                operation=RevisionOperation(type="import", parameters={"source_name": source.name}),
                actor="user",
                patch_manifest=patches,
                worker_output=first_output,
                transforms={},
            )
            transforms = {
                first_manifest["bodies"][0]["name"]: {
                    "schema_version": 1,
                    "translation_m": [0.25, 0.0, 0.0],
                    "quaternion_xyzw": [0.0, 0.0, 0.0, 1.0],
                    "center_m": [0.0, 0.0, 0.0],
                    "enabled": True,
                },
            }
            second_output = root / "second"
            second_manifest = run_worker(second_output, transforms)
            self.assertEqual(face_id, second_manifest["bodies"][0]["faces"][0]["face_id"])
            transformed_revision = create_revision(
                case,
                operation=RevisionOperation(type="transform3d", parameters={"transforms": transforms}),
                actor="AI",
                patch_manifest=patches,
                worker_output=second_output,
                transforms=transforms,
                expected_parent=initial["revision_id"],
            )
            diff = revision_diff(case, initial["revision_id"], transformed_revision["revision_id"])
            self.assertEqual(1, len(diff["entities"]["transform_changes"]))
            self.assertFalse(diff["patches"]["changed"])
            undo_revision(case)
            restored = load_freecad_manifest(case)
            self.assertEqual([0.0, 0.0, 0.0], restored["bodies"][0]["bbox_min"])
            self.assertEqual("inlet", load_patch_manifest(case).groups[0].name)


if __name__ == "__main__":
    unittest.main()
