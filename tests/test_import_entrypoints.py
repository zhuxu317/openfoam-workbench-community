from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.testclient import TestClient


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from api import geometry as geometry_api
from main import app


class ImportEntrypointTests(unittest.TestCase):
    def test_artifact_routes_have_distinct_get_and_head_operation_ids(self):
        paths = app.openapi()['paths']
        for route in ('/geometry-studio/revisions/{revision}/artifact/model.glb',
                      '/geometry-studio/sessions/{session_id}/artifact/{name}'):
            self.assertNotEqual(paths[route]['get']['operationId'], paths[route]['head']['operationId'])

    def test_retired_room_capture_routes_are_absent(self) -> None:
        self.assertIn("/case/load", app.openapi()["paths"])
        with TestClient(app) as client:
            for endpoint in ("/room-capture/import", "/room-capture/validate"):
                with self.subTest(endpoint=endpoint):
                    self.assertEqual(client.post(endpoint).status_code, 404)

    def test_missing_geometry_is_structured_expected_state(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            case = Path(directory)
            with patch.object(geometry_api, "validate_case_path", return_value=case), \
                    patch.object(geometry_api, "uses_blockmesh_geometry", return_value=False):
                with self.assertRaises(HTTPException) as raised:
                    geometry_api.mesh_data(geometry_api.MeshDataRequest(case_path=str(case)))
        self.assertEqual(raised.exception.status_code, 404)
        self.assertEqual(raised.exception.detail["code"], "geometry_data_missing")

    def test_regional_results_do_not_imply_a_standalone_geometry(self):
        with tempfile.TemporaryDirectory() as folder:
            case = Path(folder)
            for region in ("air", "solid_wall", "fluid_2"):
                boundary = case / "VTK" / region / "plate_1000" / "boundary"
                boundary.mkdir(parents=True)
                (boundary / "wall.vtp").write_bytes(b"not a global patch")
            with (
                patch.object(geometry_api, "validate_case_path", return_value=case),
                patch.object(geometry_api, "uses_blockmesh_geometry", return_value=False),
                patch.object(geometry_api, "GMSH_PYTHON", sys.executable),
            ):
                for mode in ("smooth", "mesh"):
                    with self.subTest(mode=mode):
                        with self.assertRaises(HTTPException) as raised:
                            geometry_api.mesh_data(geometry_api.MeshDataRequest(case_path=str(case), mode=mode))
                        self.assertEqual(raised.exception.status_code, 404)
                        self.assertEqual(raised.exception.detail["code"], "geometry_data_missing")

    def test_unexpected_mesh_export_errors_remain_errors(self):
        with tempfile.TemporaryDirectory() as folder:
            case = Path(folder)
            (case / "mesh.msh").touch()
            with (
                patch.object(geometry_api, "validate_case_path", return_value=case),
                patch.object(geometry_api, "uses_blockmesh_geometry", return_value=False),
                patch.object(geometry_api.subprocess, "run", return_value=SimpleNamespace(
                    returncode=2, stderr="invalid mesh")),
                self.assertRaises(HTTPException) as raised,
            ):
                geometry_api.mesh_data(geometry_api.MeshDataRequest(case_path=str(case)))
            self.assertEqual(raised.exception.status_code, 500)
            self.assertEqual(raised.exception.detail["stderr"], "invalid mesh")


if __name__ == "__main__":
    unittest.main()
