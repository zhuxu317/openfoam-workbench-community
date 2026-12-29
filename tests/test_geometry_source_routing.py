from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from api import case as case_api
from api import geometry as geometry_api
from core import blockmesh_import
from core.case_artifacts import geometry_source, uses_blockmesh_geometry


class GeometrySourceRoutingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory(prefix="prepfoam-geometry-source-")
        self.case = Path(self.temporary.name) / "openscad_snappy_case"
        (self.case / "system").mkdir(parents=True)
        (self.case / "constant" / "triSurface").mkdir(parents=True)
        (self.case / "system" / "blockMeshDict").write_text("FoamFile {}\n")
        (self.case / "system" / "snappyHexMeshDict").write_text("FoamFile {}\n")
        (self.case / "freeform.scad").write_text("module Solid_Test() { cube([1, 1, 1]); }\n")

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def test_named_geometry_groups_roundtrip_through_checkpoint_and_load_without_physical_edits(self) -> None:
        groups = [
            {"group_id": "selection:equipment", "name": "Equipment", "entity_kind": "body", "member_ids": ["body-a"]},
            {"group_id": "selection:sensors", "name": "Sensor surfaces", "entity_kind": "face", "member_ids": ["face-a", "missing-face"]},
        ]
        workflow = {"geometryGroups": groups, "geometry": {
            "case_path": str(self.case), "params": {"source": "openscad", "modules": []},
        }, "labels": [{"patch": "originalWall", "bc_type": "wall"}]}
        originals = {path: path.read_bytes() for path in self.case.rglob("*") if path.is_file()}
        app = FastAPI()
        app.include_router(case_api.router)
        context = SimpleNamespace(manifest=SimpleNamespace(case_id="test-case"),
                                  context=SimpleNamespace(context_revision=1), binding_disposition="existing")
        with patch.object(case_api, "validate_case_path", return_value=self.case), \
                patch.object(case_api, "get_case_context_service", return_value=Mock(ensure=Mock(return_value=context))), \
                TestClient(app) as client:
            saved = client.post("/case/checkpoint", json={"case_path": str(self.case), "workflow": workflow})
            self.assertEqual(saved.status_code, 200, saved.text)
            loaded = client.post("/case/load", json={"case_path": str(self.case)})
            self.assertEqual(loaded.status_code, 200, loaded.text)
        self.assertEqual(loaded.json()["workflow_patch"]["geometryGroups"], groups)
        self.assertEqual(loaded.json()["workflow_patch"]["labels"], workflow["labels"])
        persisted = json.loads((self.case / case_api.METADATA_SIDECAR).read_text())
        self.assertEqual(persisted["workflow"]["geometryGroups"], groups)
        for path, content in originals.items():
            self.assertEqual(path.read_bytes(), content)

    def test_background_blockmesh_does_not_override_openscad_source(self) -> None:
        metadata = {
            "workflow": {
                "geometry": {
                    "case_path": str(self.case),
                    "params": {"source": "openscad", "modules": []},
                }
            }
        }
        (self.case / ".viscfd_metadata.json").write_text(json.dumps(metadata))

        self.assertEqual("openscad", geometry_source(self.case))
        self.assertFalse(uses_blockmesh_geometry(self.case))
        workflow = case_api._build_workflow_patch(self.case, metadata)
        self.assertEqual("openscad", workflow["geometry"]["params"]["source"])

    def test_stale_blockmesh_sidecar_is_reconciled_with_openscad_source(self) -> None:
        metadata = {
            "workflow": {
                "geometry": {
                    "case_path": str(self.case),
                    "params": {"source": "openfoam-blockmesh"},
                }
            }
        }
        (self.case / ".viscfd_metadata.json").write_text(json.dumps(metadata))

        self.assertEqual("openscad", geometry_source(self.case))
        workflow = case_api._build_workflow_patch(self.case, metadata)
        self.assertEqual("openscad", workflow["geometry"]["params"]["source"])
        self.assertEqual("snappyHexMesh", workflow["geometry"]["mesh_kind"])

        changed = case_api._persist_reconciled_geometry(
            self.case, metadata, workflow
        )
        persisted = json.loads((self.case / ".viscfd_metadata.json").read_text())
        self.assertTrue(changed)
        self.assertEqual(
            "openscad",
            persisted["workflow"]["geometry"]["params"]["source"],
        )
        self.assertFalse(
            case_api._persist_reconciled_geometry(
                self.case, persisted, workflow
            )
        )

    def test_webview_asset_urls_are_restored_before_case_state_is_persisted(self) -> None:
        metadata = {
            "workflow": {
                "geometry": {
                    "params": {
                        "modules": [{
                            "name": "Solid_Test",
                            "stl_url": "/results/workspace-static/.prepfoam/geometry/Solid_Test.stl",
                        }],
                    },
                },
            },
        }
        (self.case / ".viscfd_metadata.json").write_text(json.dumps(metadata))

        with patch.object(case_api, "CASES_ROOT", self.case.parent):
            changed = case_api._persist_portable_case_asset_urls(self.case, metadata)

        self.assertTrue(changed)
        self.assertEqual(
            "/results/static/openscad_snappy_case/.prepfoam/geometry/Solid_Test.stl",
            metadata["workflow"]["geometry"]["params"]["modules"][0]["stl_url"],
        )
        persisted = json.loads((self.case / ".viscfd_metadata.json").read_text())
        self.assertNotIn("workspace-static", json.dumps(persisted))

    def test_missing_stl_falls_back_to_existing_quick_csg_preview(self) -> None:
        artifacts = self.case / ".prepfoam" / "geometry"
        artifacts.mkdir(parents=True)
        (artifacts / "Solid_Test.preview.csg").write_text(
            "group() {\n"
            "  multmatrix([[1, 0, 0, 2], [0, 1, 0, 3], "
            "[0, 0, 1, 4], [0, 0, 0, 1]]) {\n"
            "    cube(size = [1, 2, 3], center = false);\n"
            "  }\n"
            "}\n"
        )
        geometry = {
            "params": {
                "source": "openscad",
                "modules": [{
                    "name": "Solid_Test",
                    "stl_url": "/results/static/openscad_snappy_case/stale.stl",
                }],
            },
        }

        with patch.object(case_api, "CASES_ROOT", self.case.parent):
            case_api._hydrate_openscad_preview(self.case, geometry)

        module = geometry["params"]["modules"][0]
        self.assertEqual("", module["stl_url"])
        self.assertEqual(1, len(module["primitives"]))
        self.assertEqual([2.0, 3.0, 4.0], module["bbox_min"])
        self.assertEqual([3.0, 5.0, 7.0], module["bbox_max"])

    def test_mesh_data_uses_native_geometry_export_not_blockmesh_adapter(self) -> None:
        (self.case / "mesh.msh").write_text("placeholder")
        metadata = {
            "workflow": {
                "geometry": {
                    "case_path": str(self.case),
                    "params": {"source": "openscad", "modules": []},
                }
            }
        }
        (self.case / ".viscfd_metadata.json").write_text(json.dumps(metadata))
        payload = {"patches": [], "bounds": {"min": [0, 0, 0], "max": [1, 1, 1]}}

        with (
            patch.object(geometry_api, "validate_case_path", return_value=self.case),
            patch.object(
                geometry_api,
                "blockmesh_geometry_preview",
                side_effect=AssertionError("background blockMesh must not be treated as Geometry"),
            ),
            patch.object(
                geometry_api.subprocess,
                "run",
                return_value=SimpleNamespace(returncode=0, stdout=json.dumps(payload), stderr=""),
            ),
        ):
            result = geometry_api.mesh_data(
                geometry_api.MeshDataRequest(case_path=str(self.case), mode="smooth")
            )

        self.assertEqual(payload, result)

    def test_blockmesh_view_only_reads_cached_preview_without_case_writes(self):
        before = {p: p.read_bytes() for p in self.case.rglob('*') if p.is_file()}
        with patch.object(geometry_api, 'validate_case_path', return_value=self.case), \
                patch.object(geometry_api, 'uses_blockmesh_geometry', return_value=True), \
                patch.object(geometry_api, 'current_workspace_trusted', return_value=False), \
                patch.object(geometry_api, 'blockmesh_geometry_preview', return_value={'patches': []}) as preview:
            self.assertEqual({'patches': []}, geometry_api.mesh_data(geometry_api.MeshDataRequest(case_path=str(self.case))))
        preview.assert_called_once_with(self.case, False, allow_build=False)
        self.assertEqual(before, {p: p.read_bytes() for p in self.case.rglob('*') if p.is_file()})

    def test_missing_preview_cache_never_launches_blockmesh_for_a_read(self):
        cache = Path(self.temporary.name) / 'uncreated-cache'
        with patch.object(blockmesh_import, 'assert_execution_allowed'), \
                patch.object(blockmesh_import, 'parse_blockmesh_summary', return_value={}), \
                patch.object(blockmesh_import, 'source_fingerprint', return_value='fixture-hash'), \
                patch.object(blockmesh_import, 'CACHE_ROOT', cache), \
                patch.object(blockmesh_import, '_run_openfoam', side_effect=AssertionError('No compute during view')):
            with self.assertRaises(HTTPException) as error:
                blockmesh_import.geometry_preview(self.case, allow_build=False)
        self.assertEqual(409, error.exception.status_code)
        self.assertEqual('preview_required', error.exception.detail['code'])
        self.assertFalse(cache.exists())

    def test_tutorial_card_creates_input_only_working_copy(self) -> None:
        cases_root = Path(self.temporary.name) / "cases"
        template = cases_root / "Templates" / "OpenFOAM" / "seeded_pool"
        for directory in (
            "0", "constant/polyMesh", "system", "100",
            "VTK/seeded_pool_100/boundary", "VTK/seeded_pool_200/boundary",
        ):
            (template / directory).mkdir(parents=True, exist_ok=True)
        (template / "0/U").write_text("FoamFile {}\n")
        (template / "0.orig").mkdir()
        (template / "0.orig/U").write_text("FoamFile {}\n")
        (template / "constant/polyMesh/points").write_text("mesh points\n")
        (template / "constant/transportProperties").write_text("FoamFile {}\n")
        (template / "system/controlDict").write_text("application fireFoam;\n")
        (template / "system/blockMeshDict").write_text("FoamFile {}\n")
        (template / "100/U").write_text("historical result\n")
        (template / "VTK/seeded_pool_100/internal.vtu").write_text("historical vtk\n")
        (template / "VTK/seeded_pool_100/boundary/pool.vtp").write_text("boundary preview\n")
        (template / "VTK/seeded_pool_200/boundary/pool.vtp").write_text("later boundary\n")
        (template / "postProcessing/report").mkdir(parents=True)
        (template / "postProcessing/report/result.png").write_bytes(b"result")
        (template / "log.fireFoam").write_text("historical log\n")
        (template / "template.json").write_text(json.dumps({"key": "pool-example"}))
        (template / ".viscfd_metadata.json").write_text(json.dumps({
            "schema_version": "1",
            "case_name": "seeded_pool",
            "workflow": {
                "caseName": "seeded_pool",
                "geometry": {
                    "case_path": str(template),
                    "mesh_path": "",
                    "params": {
                        "source": "openfoam_tutorial",
                        "template_key": "pool-example",
                        "result": "postProcessing/report/result.png",
                    },
                },
            },
        }))

        cache = Path(self.temporary.name) / "cache"
        curated_registry = cache / "curated-cases.json"
        installed_registry = cache / "installed-tutorials.json"
        gallery_registry = cache / "tutorial-registry.json"
        blockmesh_import._json_write_atomic(gallery_registry, {
            "schema_version": 1,
            "templates": [{"key": "pool-example", "source_path": "seeded_pool"}],
        })
        with (
            patch.object(geometry_api, "CASES_ROOT", cases_root),
            patch.object(blockmesh_import, "CURATED_REGISTRY", curated_registry),
            patch.object(blockmesh_import, "INSTALLED_TUTORIAL_REGISTRY", installed_registry),
            patch.object(blockmesh_import, "TUTORIAL_GALLERY_REGISTRY", gallery_registry),
        ):
            source_record = blockmesh_import.register_installed_tutorial_source(
                template,
                template.parent,
                blockmesh_import.tutorial_source_fingerprint(template),
                "OpenFOAM-v2206",
            )
            result = geometry_api.create_tutorial_working_copy(
                geometry_api.TutorialWorkingCopyRequest(
                    template_key="pool-example",
                    case_name="small_pool_case",
                )
            )
            target = Path(result["case_path"])
            self.assertTrue(blockmesh_import.is_curated_case(target))
            source_provenance = json.loads(
                (target / blockmesh_import.TUTORIAL_PROVENANCE).read_text()
            )
            self.assertEqual(source_record["template_id"], source_provenance["template_id"])
            self.assertEqual("pool-example", source_provenance["template_key"])

        target = Path(result["case_path"])
        self.assertNotEqual(template, target)
        self.assertTrue((target / "0/U").is_file())
        self.assertTrue((target / "constant/polyMesh/points").is_file())
        self.assertTrue((target / "system/controlDict").is_file())
        self.assertFalse((target / "100").exists())
        self.assertTrue((target / "VTK/seeded_pool_100/boundary/pool.vtp").is_file())
        self.assertFalse((target / "VTK/seeded_pool_100/internal.vtu").exists())
        self.assertFalse((target / "VTK/seeded_pool_200").exists())
        self.assertFalse((target / "postProcessing").exists())
        self.assertFalse((target / "log.fireFoam").exists())
        self.assertTrue((template / "100/U").is_file())
        copied_metadata = json.loads((target / ".viscfd_metadata.json").read_text())
        self.assertEqual("small_pool_case", copied_metadata["workflow"]["caseName"])
        self.assertEqual(str(target), copied_metadata["workflow"]["geometry"]["case_path"])
        self.assertEqual(
            "openfoam-blockmesh",
            copied_metadata["workflow"]["geometry"]["params"]["source"],
        )
        self.assertEqual("", copied_metadata["workflow"]["geometry"]["params"]["result"])
        provenance = json.loads(
            (target / ".prepfoam/tutorial-working-copy.json").read_text()
        )
        self.assertFalse(provenance["historical_results_copied"])
        self.assertTrue((target / ".prepfoam/tutorial-source.json").is_file())

    def test_vtk_snapshot_count_does_not_walk_boundary_assets(self) -> None:
        vtk = self.case / "VTK" / "case_0"
        (vtk / "boundary").mkdir(parents=True)
        (vtk / "internal.vtu").write_text("snapshot\n")
        (vtk / "boundary/internal.vtu").write_text("not a snapshot\n")
        region = self.case / "VTK_regions" / "case_1" / "filmRegion"
        region.mkdir(parents=True)
        (region / "internal.vtu").write_text("region snapshot\n")

        self.assertEqual(2, case_api._vtk_snapshot_count(self.case))

    def test_existing_tutorial_working_copy_reconciles_to_blockmesh(self) -> None:
        case = Path(self.temporary.name) / "small_pool_working_copy"
        (case / "system").mkdir(parents=True)
        (case / "constant/polyMesh").mkdir(parents=True)
        (case / "system/blockMeshDict").write_text("FoamFile {}\n")
        metadata = {
            "workflow": {
                "geometry": {
                    "params": {
                        "source": "openfoam_tutorial",
                        "working_copy_of": "small-pool-fire-2d",
                    },
                },
            },
        }
        (case / ".viscfd_metadata.json").write_text(json.dumps(metadata))

        self.assertEqual("openfoam-blockmesh", geometry_source(case, metadata))
        self.assertTrue(uses_blockmesh_geometry(case, metadata))


if __name__ == "__main__":
    unittest.main()
