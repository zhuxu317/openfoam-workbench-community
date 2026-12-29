from __future__ import annotations

import json
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from fastapi import HTTPException

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from api import results
import vtk_export
from scripts import build_result_video


class TransactionalVtkTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.case = self.root / "example"
        self.live = self.case / "VTK"
        self.log = self.case / "log.foamToVTK"
        self.write_vtk(self.live, "old", 1)
        self.log.write_text("Previous success, not the current failure")
        self.old = self.tree(self.live)
        self.scheduler = patch.object(vtk_export.subprocess, "run")
        self.run = self.scheduler.start()
        self.addCleanup(self.scheduler.stop)
        self.run.side_effect = self.convert

    @staticmethod
    def tree(root):
        return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*") if p.is_file()}

    @staticmethod
    def write_vtk(folder, field, step=2):
        name = f"example_{step}"
        (folder / name).mkdir(parents=True)
        (folder / name / "internal.vtu").write_text(
            f'<VTKFile type="UnstructuredGrid"><DataArray Name="{field}"/></VTKFile>'
        )
        (folder / f"{name}.vtm").write_text(
            f'<VTKFile><DataSet file="{name}/internal.vtu"/></VTKFile>'
        )
        (folder / "example.vtm.series").write_text(json.dumps({
            "files": [{"name": f"./{name}.vtm", "time": step / 10}]
        }))

    def convert(self, cmd, **kwargs):
        if "--log" not in cmd:  # Optional display preview.
            raise FileNotFoundError
        attempt = Path(cmd[cmd.index("--log") + 1])
        self.assertNotEqual(attempt, self.log)
        self.assertFalse(attempt.exists())
        attempt.write_text("Current conversion")
        operation = shlex.split(cmd[-1])
        self.assertEqual(operation[-2], "-name")
        self.staged = self.case / operation[-1]
        self.assertTrue(self.staged.parent.name.startswith(".prepfoam-vtk-"))
        region = operation[operation.index("-region") + 1] if "-region" in operation else ""
        self.write_vtk(self.staged / region, "new")
        return subprocess.CompletedProcess(cmd, 0, stderr="")

    def request(self, force=True, region="region0"):
        return results._materialize_vtk_response(
            self.case, force, region, existing_only=not force,
            static_prefix="/fixture", include_postprocessing=False,
        )

    def intact(self):
        self.assertEqual(self.old, self.tree(self.live))
        self.assertEqual(["old"], self.request(False).fields_volume)
        self.assertFalse(list(self.case.glob(".prepfoam-vtk-*")))

    def test_scheduler_refusal_does_not_replay_an_old_log(self):
        for reason, status, clue in [
            ("RuntimeError: untracked MPI launcher(s) already active; pid=44321", 409, "external MPI"),
            ("TimeoutError: rank capacity unavailable", 409, "no free ranks"),
            ("RuntimeError: insufficient available memory", 503, "memory"),
            ("Traceback: /private/path", 503, "did not start"),
        ]:
            with self.subTest(reason=reason):
                self.run.side_effect = None
                self.run.return_value = subprocess.CompletedProcess([], 1, stderr=reason)
                with self.assertRaises(HTTPException) as raised:
                    self.request()
                self.assertEqual(status, raised.exception.status_code)
                self.assertIn(clue, raised.exception.detail)
                self.assertNotRegex(raised.exception.detail, "Previous success|44321|private")
                self.assertIn("Previous success", self.log.read_text())
                self.intact()

    def test_converter_failure_and_timeout_never_publish_partial_results(self):
        for rc, status in [(1, 500), (124, 504)]:
            def failed(*a, **kw):
                self.convert(*a, **kw)
                return subprocess.CompletedProcess([], rc, stderr="")
            self.run.side_effect = failed
            with self.assertRaises(HTTPException) as raised:
                self.request()
            self.assertEqual(status, raised.exception.status_code)
            self.assertIn("log.foamToVTK", raised.exception.detail)
            self.assertEqual("Current conversion", self.log.read_text())
            self.intact()

    def test_exit_zero_with_invalid_data_is_not_success(self):
        for bad in ["missing", "truncated", "wrong_series", "wrong_step", "linked", "broken_reference"]:
            with self.subTest(bad=bad):
                sentinel = self.root / "outside"
                sentinel.write_text("unchanged")
                def incomplete(*a, **kw):
                    process = self.convert(*a, **kw)
                    vtu = self.staged / "example_2/internal.vtu"
                    if bad == "missing":
                        vtu.unlink()
                    if bad == "truncated":
                        vtu.write_text('<VTKFile type="UnstructuredGrid">')
                    if bad == "wrong_series":
                        (self.staged / "example.vtm.series").write_text('{"files":[]}')
                    if bad == "wrong_step":
                        (self.staged / "example_3").mkdir()
                    if bad == "linked":
                        vtu.unlink()
                        vtu.symlink_to(sentinel)
                    if bad == "broken_reference":
                        (self.staged / "example_2.vtm").write_text('<x><DataSet file="../outside"/></x>')
                    return process
                self.run.side_effect = incomplete
                with self.assertRaisesRegex(HTTPException, "incomplete"):
                    self.request()
                self.intact()
                self.assertEqual("unchanged", sentinel.read_text())

    def test_first_publish_and_atomic_replacement(self):
        self.live.rename(self.root / "before")
        for _ in range(2):
            result = self.request()
            self.assertEqual(["new"], result.fields_volume)
            self.assertEqual(0.2, result.snapshots[0].time)
            self.assertEqual(result, self.request(False))
            self.assertNotIn(".prepfoam-vtk-", str(result))
            self.assertFalse(list(self.case.glob(".prepfoam-vtk-*")))

    def test_region_publish_is_scoped_and_other_regions_remain_available(self):
        points = self.case / "constant/air/polyMesh/points"
        points.parent.mkdir(parents=True)
        points.touch()
        result = self.request(region="air")
        self.assertEqual(str(self.case / "VTK_air/air"), result.vtk_root)
        self.assertEqual(["new"], result.fields_volume)
        self.intact()

    def test_lock_rejects_parallel_export_and_does_not_block_inventory(self):
        from concurrent.futures import ThreadPoolExecutor
        entered, finish = threading.Event(), threading.Event()

        def paused(*args, **kw):
            result = self.convert(*args, **kw)
            entered.set()
            self.assertTrue(finish.wait(5))
            return result

        self.run.side_effect = paused
        with ThreadPoolExecutor(1) as pool:
            writer = pool.submit(self.request)
            try:
                self.assertTrue(entered.wait(5))
                self.assertEqual(["old"], self.request(False).fields_volume)
                with self.assertRaises(HTTPException) as raised:
                    self.request()
                self.assertEqual(409, raised.exception.status_code)
                self.assertEqual(1, self.run.call_count)
                self.assertEqual(self.old, self.tree(self.live))
            finally:
                finish.set()
            self.assertEqual(["new"], writer.result().fields_volume)
        self.assertEqual(["new"], self.request(False).fields_volume)

    def test_spawn_and_publish_errors_preserve_the_current_snapshot(self):
        self.run.side_effect = OSError("unavailable")
        with self.assertRaises(HTTPException):
            self.request()
        self.intact()
        self.run.side_effect = self.convert
        with patch.object(vtk_export, "_publish", side_effect=OSError("unsupported exchange")):
            with self.assertRaises(HTTPException):
                self.request()
        self.intact()

    def test_linked_target_and_substituted_stage_never_touch_external_files(self):
        external = self.root / "other"
        self.live.rename(external)
        self.live.symlink_to(external, target_is_directory=True)
        with self.assertRaises(HTTPException):
            self.request()
        self.run.assert_not_called()
        self.assertEqual(self.old, self.tree(external))
        self.live.unlink()
        external.rename(self.live)
        external.mkdir()
        (external / "keep").write_text("untouched")
        def changed(*a, **kw):
            result = self.convert(*a, **kw)
            stage = self.staged.parent
            stage.rename(self.root / "moved")
            stage.symlink_to(external, target_is_directory=True)
            return result
        self.run.side_effect = changed
        with self.assertRaises(HTTPException):
            self.request()
        self.assertEqual("untouched", (external / "keep").read_text())
        self.assertEqual(self.old, self.tree(self.live))

    def test_renderer_not_installed_does_not_turn_a_published_export_into_a_failure(self):
        with patch.object(results, "CASES_ROOT", self.root):
            result = results._materialize_vtk_response(self.case, True, "region0")
        self.assertEqual(["new"], result.fields_volume)
        self.assertEqual([], result.internal_surfaces)
        self.assertIn("--force", self.run.call_args.args[0])

    def test_archive_refuses_active_conversion_and_excludes_staged_files(self):
        from api import case as bundle
        import io
        import zipfile

        old = self.case / ".prepfoam-vtk-orphan/output/cavity_1/internal.vtu"
        tmp = self.case / "postProcessing/resultPreview/a/.prepfoam-preview-abc/preview.vtp"
        for file in (old, tmp):
            file.parent.mkdir(parents=True)
            file.write_bytes(b"unpublished")

        def concurrent_save(*args, **kwargs):
            for include in (False, True):
                output = io.BytesIO()
                request = bundle.ExportRequest(case_path=str(self.case), include_vtk=include)
                with self.assertRaises(HTTPException) as error:
                    bundle._write_prepfoam_bundle(self.case, request, output)
                self.assertEqual(409, error.exception.status_code)
                self.assertFalse(output.getvalue())
            return self.convert(*args, **kwargs)

        self.run.side_effect = concurrent_save
        self.request()
        for include in (False, True):
            output = io.BytesIO()
            request = bundle.ExportRequest(case_path=str(self.case), include_vtk=include)
            bundle._write_prepfoam_bundle(self.case, request, output)
            with zipfile.ZipFile(output) as archive:
                self.assertFalse(any(".prepfoam-" in path for path in archive.namelist()))
                self.assertEqual(include, any(path.startswith("case/VTK/") for path in archive.namelist()))

    def test_video_and_api_share_refusal_and_publication_behaviour(self):
        args = SimpleNamespace(cache_case=self.case, region="region0", output_dir=self.root,
                               case_id="qa", variant="primary", export_timeout=5, force_export=True)
        progress = self.root / "progress"
        self.run.side_effect = None
        self.run.return_value = subprocess.CompletedProcess([], 1, stderr="rank capacity unavailable")
        with self.assertRaisesRegex(RuntimeError, "no free ranks"):
            build_result_video.ensure_vtk(args, progress)
        self.intact()
        self.run.side_effect = self.convert
        build_result_video.ensure_vtk(args, progress)
        self.assertEqual(["new"], self.request(False).fields_volume)
