from __future__ import annotations

import json
import io
import zipfile
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from backend.api import case as case_api, results
from backend.core import result_runs


class ResultRunTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.runs = self.root / "benchmark_runs"
        self.cache = self.runs / ".result-cache"
        self.run = self.runs / "run-1" / "plume"
        self.case = self.run / "medium"
        (self.case / "constant").mkdir(parents=True)
        (self.case / "system").mkdir()
        (self.case / "system" / "controlDict").write_text("application fireFoam;\n")
        (self.case / "0").mkdir()
        (self.run / "manifest.json").write_text(json.dumps({
            "case_id": "plume",
            "highest_level": "G4",
            "validation_conclusion": "Not Assessable",
            "mesh_variants": {"medium": {"cells": 123}},
        }))
        self.patches = [
            patch.object(result_runs, "BENCHMARK_RUNS_ROOT", self.runs),
            patch.object(result_runs, "RESULT_CACHE_ROOT", self.cache),
        ]
        for item in self.patches:
            item.start()

    def tearDown(self) -> None:
        for item in reversed(self.patches):
            item.stop()
        self.temporary.cleanup()

    def test_catalog_uses_manifest_variants_only(self) -> None:
        undeclared = self.run / "fine"
        (undeclared / "constant").mkdir(parents=True)
        (undeclared / "system").mkdir()
        (undeclared / "system" / "controlDict").write_text("")

        runs = result_runs.list_result_runs()

        self.assertEqual(runs[0]["id"], "run-1")
        self.assertEqual(runs[0]["cases"][0]["variants"][0]["id"], "medium")
        self.assertEqual(len(runs[0]["cases"][0]["variants"]), 1)

    def test_parallel_times_are_detected_without_reconstruction(self) -> None:
        for rank in range(2):
            processor = self.case / f"processor{rank}"
            for time_name in ("0", "1", "30"):
                (processor / time_name).mkdir(parents=True)

        state = result_runs.result_time_state(self.case)

        self.assertTrue(state["decomposed"])
        self.assertEqual(state["processor_count"], 2)
        self.assertEqual(state["solver_time_count"], 3)
        self.assertEqual(state["solver_latest_time"], 30.0)

    def test_cache_is_zero_copy_symlink_view(self) -> None:
        (self.case / "1").mkdir()
        (self.case / "30").mkdir()
        target = result_runs.resolve_result_run("run-1", "plume", "medium")
        cache_case = result_runs.prepare_result_cache(target)

        self.assertTrue((cache_case / "constant").is_symlink())
        self.assertEqual((cache_case / "constant").resolve(), (self.case / "constant").resolve())
        self.assertTrue((cache_case / "1").is_symlink())
        self.assertEqual((cache_case / "1").resolve(), (self.case / "1").resolve())
        self.assertTrue((cache_case / "30").is_symlink())
        self.assertEqual((cache_case / "30").resolve(), (self.case / "30").resolve())

    def test_existing_cache_adopts_new_reconstructed_time(self) -> None:
        target = result_runs.resolve_result_run("run-1", "plume", "medium")
        cache_case = result_runs.prepare_result_cache(target)
        (self.case / "10").mkdir()

        refreshed = result_runs.prepare_result_cache(target)

        self.assertEqual(refreshed, cache_case)
        self.assertTrue((cache_case / "10").is_symlink())
        self.assertEqual((cache_case / "10").resolve(), (self.case / "10").resolve())

    def test_path_not_declared_by_manifest_is_rejected(self) -> None:
        with self.assertRaises(HTTPException) as error:
            result_runs.resolve_result_run("run-1", "plume", "fine")
        self.assertEqual(error.exception.status_code, 404)

    def test_vtk_state_uses_physical_series_time_not_export_step(self) -> None:
        vtk = self.root / "VTK"
        (vtk / "case_1624").mkdir(parents=True)
        series = vtk / "case.vtm.series"
        series.write_text(json.dumps({
            "file-series-version": "1.0",
            "files": [{"name": "case_1624.vtm", "time": 1.49989}],
        }))

        snapshots = results._list_snapshots(vtk, "case")

        self.assertEqual(results._snapshot_series_times(snapshots, series), [1.49989])

    def add_vtk_export(self, prefix, time=0.5):
        vtk = self.case / "VTK"
        snapshot = vtk / f"{prefix}_100"
        snapshot.mkdir(parents=True)
        (snapshot / "internal.vtu").write_text('<DataArray Name="U"/>')
        (vtk / f"{prefix}.vtm.series").write_text(json.dumps({
            "files": [{"name": snapshot.name + ".vtm", "time": time}]
        }))
        return snapshot

    def test_archive_does_not_make_an_old_preview_fresh(self):
        import os

        snap = self.add_vtk_export("medium")
        preview = self.case / "postProcessing/resultPreview" / snap.name
        preview.mkdir(parents=True)
        legacy = preview / "internal_surface.vtp"
        latest = preview / "internal_surface_v2.vtp"
        legacy.write_text("old")
        latest.write_text("stale")
        os.utime(latest, ns=(0, 0))

        def previews(include):
            output = io.BytesIO()
            request = case_api.ExportRequest(case_path=str(self.case), include_vtk=include)
            case_api._write_prepfoam_bundle(self.case, request, output)
            with zipfile.ZipFile(output) as archive:
                return [Path(name).name for name in archive.namelist() if "resultPreview/" in name]

        self.assertEqual([], previews(True))
        latest.write_text("fresh")
        self.assertEqual([latest.name], previews(True))
        self.assertEqual([], previews(False))
        (snap / "internal.vtu").unlink()
        self.assertEqual([], previews(True))

    def test_renamed_bundle_preserves_series_and_reexport(self):
        self.add_vtk_export("original")
        (self.case / ".viscfd_metadata.json").write_text(json.dumps({
            "case_name": "original", "options": {"include_vtk": True}
        }))
        with (patch.object(results, "CASES_ROOT", self.root),
              patch.object(results, "validate_case_path", return_value=self.case)):
            inventory = results.existing_vtk(str(self.case))
            state = results.result_state(results.ResultStateRequest(case_path=str(self.case)))
        self.assertEqual(inventory.case_name, self.case.name)
        self.assertEqual(inventory.fields_volume, ["U"])
        self.assertEqual(state.vtk_snapshot_count, 1)
        self.assertEqual(state.vtk_latest_time, 0.5)
        self.assertEqual(inventory.snapshots[0].time, 0.5)
        self.assertTrue(inventory.snapshots[0].static_url.endswith("/medium/VTK/original_100/internal.vtu"))
        output = io.BytesIO()
        case_api._write_prepfoam_bundle(self.case, case_api.ExportRequest(case_path=str(self.case)), output)
        with zipfile.ZipFile(output) as bundle:
            metadata = json.loads(bundle.read("metadata.json"))
        self.assertEqual(metadata["case_name"], "medium")
        self.assertEqual(metadata["vtk_series_name"], "original")

    def test_archive_lookup_never_guesses_merges_or_overrides_live_export(self):
        vtk = self.case / "VTK"
        source = self.add_vtk_export("old")
        self.add_vtk_export("other")
        sidecar = self.case / ".viscfd_metadata.json"
        for metadata in ({}, {"case_name": "old"}, {"case_name": "old", "options": {"include_vtk": False}},
                         {"case_name": "../old", "options": {"include_vtk": True}}):
            sidecar.write_text(json.dumps(metadata))
            self.assertEqual(results._case_vtk_files(self.case, vtk), (None, []))
        sidecar.write_text(json.dumps({"case_name": "old", "options": {"include_vtk": True}}))
        stale = vtk / "old_42"
        stale.mkdir()
        (stale / "internal.vtu").touch()
        self.assertEqual(results._case_vtk_files(self.case, vtk)[1], [source])
        (vtk / "old.vtm.series").write_text('{"files":[null,{"name":"../old_100.vtm","time":1}]}')
        self.assertEqual(results._case_vtk_files(self.case, vtk), (None, []))
        (vtk / "old.vtm.series").write_text('{"files":[{"name":"old_100.vtm","time":1}]}')
        new = self.add_vtk_export(self.case.name)
        self.assertEqual(results._case_vtk_files(self.case, vtk)[1], [new])
        out = io.BytesIO()
        case_api._write_prepfoam_bundle(self.case, case_api.ExportRequest(case_path=str(self.case)), out)
        with zipfile.ZipFile(out) as archive:
            metadata = json.loads(archive.read("metadata.json"))
        self.assertNotIn("vtk_series_name", metadata)
        self.assertEqual(metadata["case_name"], self.case.name)

    def test_series_reader_rejects_bad_entries_and_keeps_relative_filenames(self):
        series = self.case / "example.vtm.series"
        series.write_text(json.dumps({"files": [
            {"name": "./example_0.vtm", "time": 0.25},
            {"name": "../example_1.vtm", "time": 0.5},
            {"name": "example_2.vtm", "time": 10 ** 500},
            {"name": "example_3.vtm", "time": True},
            {"name": "example_4.vtm", "time": float("nan")},
        ]}))
        self.assertEqual(results._series_times(series), {"example_0": 0.25})

    def add_native_region(self, region, field, prefix="medium"):
        poly = self.case / "constant" / region / "polyMesh"
        poly.mkdir(parents=True)
        (poly / "points").touch()
        root = self.case / "VTK"
        snapshot = root / region / f"{prefix}_70"
        snapshot.mkdir(parents=True)
        (snapshot / "internal.vtu").write_text(f'<DataArray Name="{field}"/>')
        for folder, name in ((root / region, prefix), (root, prefix + "-regions")):
            (folder / f"{name}.vtm.series").write_text(json.dumps({
                "files": [{"name": f"{name}_70.vtm", "time": 0.14}]
            }))
        return snapshot

    def region_inventory(self, region):
        with (patch.object(results, "CASES_ROOT", self.root),
              patch.object(results, "validate_case_path", return_value=self.case),
              patch.object(results, "_run_foam_to_vtk", side_effect=AssertionError("read only"))):
            return results.existing_vtk(str(self.case), region)

    def test_native_region_inventory_is_explicit_and_never_combines_fields(self):
        self.add_native_region("air", "U")
        self.add_native_region("plate", "T")
        default = self.region_inventory(None)
        self.assertEqual(default.region, "region0")
        self.assertEqual(default.available_regions, ["air", "plate"])
        self.assertEqual(default.snapshots, [])
        with patch.object(results, "_run_foam_to_vtk", side_effect=AssertionError("Ambiguous region")):
            with self.assertRaises(HTTPException) as error:
                results._materialize_vtk_response(self.case, True, None)
        self.assertEqual(error.exception.status_code, 400)
        for region, field in (("air", "U"), ("plate", "T")):
            data = self.region_inventory(region)
            self.assertEqual(data.fields_volume, [field])
            self.assertEqual([s.time for s in data.snapshots], [0.14])
            self.assertTrue(data.snapshots[0].static_url.endswith(
                f"/medium/VTK/{region}/medium_70/internal.vtu"))
        with self.assertRaises(HTTPException) as error:
            self.region_inventory("unregistered")
        self.assertEqual(error.exception.status_code, 400)

    def test_missing_default_preview_keeps_dedicated_regional_preview_accessible(self):
        for part in ('polyMesh', 'air/polyMesh'):
            mesh = self.case / 'constant' / part
            mesh.mkdir(parents=True)
            (mesh / 'points').touch()
        frame = self.case / 'VTK_air/air/medium_70'
        frame.mkdir(parents=True)
        (frame / 'internal.vtu').write_text('<DataArray Name="U"/>')
        default = self.region_inventory(None)
        self.assertEqual(default.region, 'region0')
        self.assertEqual(default.available_regions, ['region0', 'air'])
        self.assertEqual(default.snapshots, [])
        self.assertEqual(self.region_inventory('air').fields_volume, ['U'])
        self.assertFalse((self.case / 'VTK').exists())

    def test_sole_native_region_is_readable_without_generating_a_dedicated_export(self):
        self.add_native_region("plate", "T")
        before = set(self.case.rglob("*"))
        inventory = self.region_inventory(None)
        self.assertEqual((inventory.region, inventory.available_regions), ("plate", ["plate"]))
        self.assertEqual([s.time for s in inventory.snapshots], [0.14])
        with patch.object(results, "validate_case_path", return_value=self.case):
            state = results.result_state(results.ResultStateRequest(case_path=str(self.case), region="plate"))
        self.assertEqual((state.vtk_snapshot_count, state.vtk_latest_time), (1, 0.14))
        self.assertEqual(before, set(self.case.rglob("*")))

    def test_dedicated_region_precedes_native_even_when_incomplete(self):
        self.add_native_region("air", "U")
        dedicated = self.case / "VTK_air" / "air"
        dedicated.mkdir(parents=True)
        with self.assertRaises(HTTPException) as error:
            self.region_inventory("air")
        self.assertEqual(error.exception.status_code, 409)
        new = dedicated / "medium_80"
        new.mkdir()
        (new / "internal.vtu").write_text('<DataArray Name="rho"/>')
        data = self.region_inventory("air")
        self.assertEqual(data.fields_volume, ["rho"])
        self.assertIn("/VTK_air/air/", data.snapshots[0].static_url)

    def test_incomplete_or_stale_all_regions_is_not_reused(self):
        snapshot = self.add_native_region("air", "U", prefix="old")
        root = self.case / "VTK"
        (self.case / ".viscfd_metadata.json").write_text(json.dumps({
            "case_name": "old", "options": {"include_vtk": True}
        }))
        self.assertEqual(self.region_inventory("air").fields_volume, ["U"])
        (root / "medium-regions.vtm.series").write_text("{}")
        with self.assertRaises(HTTPException):
            self.region_inventory("air")
        (root / "medium-regions.vtm.series").unlink()
        combined = root / "old-regions.vtm.series"
        for entries in ([], [{"name": "old-regions_70.vtm", "time": 3.5}],
                        [{"name": "old-regions_70.vtm", "time": 0.14},
                         {"name": "old-regions_71.vtm", "time": 0.15}]):
            combined.write_text(json.dumps({"files": entries}))
            with self.assertRaises(HTTPException) as error:
                self.region_inventory("air")
            self.assertEqual(error.exception.status_code, 409)
        combined.write_text(json.dumps({"files": [{"name": "old-regions_70.vtm", "time": 0.14}]}))
        (snapshot / "internal.vtu").unlink()
        with self.assertRaises(HTTPException):
            self.region_inventory("air")


if __name__ == "__main__":
    unittest.main()
