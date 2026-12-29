"""Failure atomicity of Case archive import and renamed VTK reuse."""
import asyncio
import fcntl
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from fastapi import HTTPException, UploadFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from api import case, results


class TransactionalImportTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.cases = self.root / "cases"
        self.old = self.cases / "saved"
        self.old.mkdir(parents=True)
        (self.old / "keep").write_bytes(b"previous")
        self.enterContext(patch.dict(os.environ, {"PREPFOAM_PLUGIN_DB": str(self.root / "db")}))
        self.enterContext(patch.object(case, "CASES_ROOT", self.cases))
        self.enterContext(patch.object(results, "CASES_ROOT", self.cases))
        self.enterContext(patch("core.jobs.latest_for_case", return_value=None))
        self.preview = self.enterContext(patch("core.native_preview_jobs.request_native_preview"))

    def upload(self, name="saved", overwrite=False, bad=False):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("metadata.json", json.dumps({
                "case_name": "before", "schema_version": "1", "options": {"include_vtk": True},
                "workflow": {"geometry": {"params": {"source": "openfoam-blockmesh" if bad else "native-mesh"},
                                          "asset": "/results/workspace-static/show.png"}},
            }))
            if bad:
                zf.writestr("case/system/blockMeshDict", "vertices (); blocks (); boundary ();")
            zf.writestr("case/mesh.msh", "mesh")
            zf.writestr("case/VTK/before.vtm.series", '{"files":[{"name":"before_1.vtm","time":0.5}]}')
            zf.writestr("case/VTK/before_1/internal.vtu", '<DataArray Name="U"/>')
        buf.seek(0)
        return asyncio.run(case.import_case(UploadFile(file=buf), name, overwrite))

    def unchanged(self):
        self.assertEqual([self.old], list(self.cases.iterdir()))
        self.assertEqual(b"previous", (self.old / "keep").read_bytes())
        self.preview.assert_not_called()

    def test_failed_load_leaves_no_new_case_and_preserves_overwritten_case(self):
        for name, overwrite in [("new", False), ("saved", False), ("saved", True)]:
            with self.assertRaises(HTTPException) as raised:
                self.upload(name, overwrite, bad=True)
            self.assertEqual(422, raised.exception.status_code)
            self.unchanged()

    def test_locked_reader_or_writer_blocks_overwrite(self):
        for mode in (fcntl.LOCK_SH, fcntl.LOCK_EX):
            fd = os.open(self.old, os.O_RDONLY | os.O_DIRECTORY)
            try:
                fcntl.flock(fd, mode | fcntl.LOCK_NB)
                with self.assertRaises(HTTPException) as raised:
                    self.upload(overwrite=True)
                self.assertEqual(409, raised.exception.status_code)
                self.unchanged()
            finally:
                os.close(fd)

    def test_failure_at_publication_keeps_existing_directory(self):
        with patch("core.geometry_mesh.rename", side_effect=OSError):
            with self.assertRaises(HTTPException):
                self.upload(overwrite=True)
        self.unchanged()

    def test_directory_replacement_during_validation_is_detected(self):
        def swap(staged):
            self.old.rename(self.root / "previous")
            self.old.mkdir()
            (self.old / "keep").write_bytes(b"replacement")
        with patch("core.project_diagrams.initialize", side_effect=swap):
            with self.assertRaises(HTTPException) as raised:
                self.upload(overwrite=True)
        self.assertEqual(409, raised.exception.status_code)
        self.assertEqual(b"replacement", (self.old / "keep").read_bytes())
        self.assertEqual(b"previous", (self.root / "previous/keep").read_bytes())
        self.assertEqual([self.old], list(self.cases.iterdir()))
        self.preview.assert_not_called()

    def test_success_rebases_workflow_and_preserves_original_series(self):
        for overwrite, expected in [(False, "saved_2"), (True, "saved")]:
            target = self.cases / expected
            self.preview.reset_mock()
            response = self.upload(overwrite=overwrite)
            self.preview.assert_called_once_with(target)
            self.assertEqual(str(target), response.case_path)
            self.assertEqual(expected, response.workflow_patch["caseName"])
            geom = response.workflow_patch["geometry"]
            self.assertEqual(str(target), geom["case_path"])
            self.assertEqual(str(target / "mesh.msh"), geom["mesh_path"])
            self.assertEqual(f"/results/static/{expected}/show.png", geom["asset"])
            self.assertNotIn(".case-import-", response.model_dump_json())
            self.assertNotIn(".case-import-", (target / case.METADATA_SIDECAR).read_text())
            self.assertFalse((target / "keep").exists())
            inventory = results._materialize_vtk_response(target, False, None, existing_only=True)
            self.assertEqual(["U"], inventory.fields_volume)
            self.assertEqual(0.5, inventory.snapshots[0].time)
            self.assertIn(f"/{expected}/VTK/before_1/internal.vtu", inventory.snapshots[0].static_url)
            self.assertFalse(list(self.cases.glob(".case-import-*")))
