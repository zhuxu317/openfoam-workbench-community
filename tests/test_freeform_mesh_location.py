from __future__ import annotations

import json
import math
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "scripts"))

from api.openscad import (
    CompileRequest,
    MeshRequest,
    _merge_meshed_geometry_params,
    _mesh_quality_gate,
    _snappy_mesh_metrics,
)
from snappy_run import parse_patch_face_counts

SCRIPT = ROOT / "scripts" / "snappy_setup_freeform.py"


class FreeformMeshLocationTests(unittest.TestCase):
    def test_meshing_preserves_room_capture_state(self) -> None:
        previous = {
            "source": "room_capture",
            "room_capture_schema": "prepfoam.room-capture/1.0",
            "normalized_room_path": "/case/.prepfoam/room_capture/normalized-room.json",
            "scene_settings": {"sprinklers": [{"name": "head_1"}]},
            "location_in_mesh_source": "room_capture_interior",
            "mesh_pending": True,
        }
        merged = _merge_meshed_geometry_params(previous, {
            "cell_size": 0.15,
            "mesh_quality": {"severity": "warn"},
        })

        self.assertEqual(merged["source"], "room_capture")
        self.assertEqual(merged["room_capture_schema"], "prepfoam.room-capture/1.0")
        self.assertEqual(merged["scene_settings"]["sprinklers"][0]["name"], "head_1")
        self.assertEqual(merged["location_in_mesh_source"], "room_capture_interior")
        self.assertEqual(merged["cell_size"], 0.15)
        self.assertFalse(merged["mesh_pending"])

    def test_zero_face_geometry_patch_is_broken_but_empty_base_patch_is_not(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            case = Path(directory)
            mesh = case / "constant" / "polyMesh"
            mesh.mkdir(parents=True)
            (mesh / "boundary").write_text(
                "3\n(\n"
                "    Floor\n    {\n        type wall;\n        nFaces 0;\n        startFace 0;\n    }\n"
                "    Fuel_Source\n    {\n        type wall;\n        nFaces 0;\n        startFace 0;\n    }\n"
                "    Solid_Wall\n    {\n        type wall;\n        nFaces 12;\n        startFace 0;\n    }\n"
                ")\n"
            )
            counts = parse_patch_face_counts(case)
            self.assertEqual(counts, {"Floor": 0, "Fuel_Source": 0, "Solid_Wall": 12})
            metrics = _snappy_mesh_metrics(
                {
                    "n_cells": 1000,
                    "patch_face_counts": counts,
                    "zero_face_patches": ["Floor", "Fuel_Source"],
                },
                {"Fuel_Source", "Solid_Wall"},
            )
            severity, issues = _mesh_quality_gate(metrics)
            self.assertEqual(severity, "broken")
            self.assertEqual(metrics["zero_face_patches"], ["Fuel_Source"])
            self.assertIn("cannot receive boundary conditions", issues[0])

    def test_request_accepts_finite_custom_seed_and_rejects_nan(self) -> None:
        request = MeshRequest(case_name="enclosed", location_in_mesh=(0, 0, 1))
        self.assertEqual(request.location_in_mesh, (0.0, 0.0, 1.0))
        self.assertIsNone(CompileRequest(scad_code="cube([1,1,1]);").location_in_mesh)
        with self.assertRaisesRegex(ValueError, "must be finite"):
            MeshRequest(case_name="bad", location_in_mesh=(math.nan, 0, 0))

    def test_surface_film_can_be_scheduled_with_the_mesh_job(self) -> None:
        request = MeshRequest(
            case_name="rack",
            surface_film=True,
            surface_film_profile_id="fm-v2306-rack-surface-film-v1",
        )
        self.assertTrue(request.surface_film)
        self.assertEqual(
            request.surface_film_profile_id,
            "fm-v2306-rack-surface-film-v1",
        )

    def test_full_check_reports_any_concave_cells_explicitly(self) -> None:
        severity, issues = _mesh_quality_gate({
            "n_cells": 1_000_000,
            "n_concave": 50_000,
            "n_failed_checks": 1,
        })

        self.assertEqual(severity, "warn")
        self.assertIn("50000 concave cells (5.00%)", issues[0])
        self.assertIn("strict full-geometry check does not pass", issues[0])

    def test_setup_writes_custom_seed_and_rejects_outside_domain(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            stl = root / "surface.stl"
            stl.write_text(
                "solid surface\n"
                "facet normal 0 0 1\nouter loop\n"
                "vertex 0 0 0\nvertex 1 0 0\nvertex 0 1 0\n"
                "endloop\nendfacet\nendsolid surface\n"
            )
            case = root / "case"
            command = [
                sys.executable,
                str(SCRIPT),
                "--stl",
                str(stl),
                "--dst",
                str(case),
                "--surface-snap",
                "off",
                "--location-in-mesh",
                "0.25",
                "0.25",
                "0.25",
            ]
            completed = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(completed.returncode, 0, completed.stderr + completed.stdout)
            summary = json.loads(completed.stdout)
            self.assertEqual(summary["location_in_mesh"], [0.25, 0.25, 0.25])
            self.assertEqual(summary["location_in_mesh_mode"], "custom")
            dictionary = (case / "system" / "snappyHexMeshDict").read_text()
            block_dictionary = (case / "system" / "blockMeshDict").read_text()
            self.assertTrue(dictionary.startswith("/*--------------------------------*- C++ -*"))
            self.assertIn("Version:  v2206", dictionary)
            self.assertTrue(dictionary.endswith("// ************************************************************************* //\n"))
            self.assertTrue(block_dictionary.startswith("/*--------------------------------*- C++ -*"))
            self.assertIn("    object      blockMeshDict;", block_dictionary)
            self.assertIn("locationInMesh (0.2500 0.2500 0.2500);", dictionary)
            self.assertIn("snap            false;", dictionary)
            self.assertIn('file "surface.eMesh";', dictionary)
            feature_dictionary = (case / "system" / "surfaceFeatureExtractDict").read_text()
            self.assertIn("surface.stl", feature_dictionary)
            self.assertIn("includedAngle 150;", feature_dictionary)

            outside = subprocess.run(
                [*command[:-4], "--location-in-mesh", "100", "100", "100"],
                capture_output=True,
                text=True,
            )
            self.assertEqual(outside.returncode, 2)
            self.assertIn("strictly inside the background domain", outside.stdout)


if __name__ == "__main__":
    unittest.main()
