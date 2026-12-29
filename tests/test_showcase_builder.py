from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch


HAS_GEOMETRY_ENV = all(importlib.util.find_spec(name) for name in ("numpy", "pyvista", "trimesh", "PIL"))
if HAS_GEOMETRY_ENV:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    try:
        import build_showcase_demos as builder
    finally:
        sys.path.pop(0)


@unittest.skipUnless(HAS_GEOMETRY_ENV, "showcase builder tests require the declared viz311 geometry environment")
class ShowcaseBuilderTests(unittest.TestCase):
    def test_urban_display_guide_is_a_raised_rim_not_coplanar_ground(self):
        code = builder.auxiliary_scad('urban-heatwave-campus', builder.np.array([[0., 0., 0.], [100., 80., 15.]]))
        self.assertIn('translate([-20.0,-20.0,0.2]) difference()', code)
        self.assertIn('cube([140.0,120.0,0.2])', code)
        self.assertIn('cube([139.0,119.0,0.4])', code)

    def test_landcover_raster_classes_have_disjoint_closed_top_surfaces(self):
        np = builder.np
        classes = np.array([[0, 0, 1, 1], [0, 2, 2, 1], [3, 3, 2, 1]])
        edges_x = np.arange(5, dtype=float) * 12
        edges_y = np.arange(4, dtype=float) * 12
        seen = set()
        for value in range(4):
            mask = classes == value
            mesh = builder.raster_solid(mask, edges_x, edges_y, -2, 0)
            self.assertTrue(mesh.is_watertight)
            self.assertTrue(mesh.is_winding_consistent)
            self.assertAlmostEqual(mesh.volume, int(mask.sum()) * 12 * 12 * 2)
            triangles = mesh.triangles
            tops = triangles[np.all(np.isclose(triangles[:, :, 2], 0), axis=1)]
            centroids = {tuple(row) for row in tops.mean(axis=1)}
            self.assertEqual(len(tops), 2 * int(mask.sum()))
            self.assertEqual(len(centroids), len(tops))
            self.assertFalse(seen & centroids)
            seen.update(centroids)

    def test_scad_spec_preserves_object_names_units_and_extrusion(self):
        spec = {"assembly_name": "Buildings", "objects": [
            {"kind": "box", "name": "Rack_A", "origin_m": [1, 2, 0], "size_m": [0.6, 1.2, 2]},
            {"kind": "extrusion", "name": "OSM_123", "polygon_m": [[0, 0], [1, 0], [0, 1]], "z0_m": 0, "height_m": 3},
        ]}
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary)
            with patch.object(builder, "compile_scad", return_value=(output / "model.stl", {})) as compile_mock:
                builder.build_cad(spec, output, "openscad")
            code = compile_mock.call_args.args[0]
            self.assertIn("module Rack_A()", code)
            self.assertIn("cube([0.6, 1.2, 2])", code)
            self.assertIn("linear_extrude(height=3)", code)
            self.assertIn("module Buildings()", code)
            self.assertEqual(spec, json.loads((output / "cad-spec.json").read_text()))

    def test_planar_inspection_ids_do_not_depend_on_triangle_order(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            mesh = builder.trimesh.creation.box(extents=[2, 3, 4])
            source = root / "box.stl"
            mesh.export(source)
            first = builder.planar_inspection_body(source, "Room", root / "faces-a")
            mesh.faces = mesh.faces[::-1]
            mesh.export(source)
            second = builder.planar_inspection_body(source, "Room", root / "faces-b")
            self.assertEqual(first, second)
            self.assertEqual(6, len(first["faces"]))
            self.assertAlmostEqual(52, sum(face["area_m2"] for face in first["faces"]))
            self.assertEqual(6, len({face["face_id"] for face in first["faces"]}))

    def test_invalid_suffix_is_rejected_before_case_access(self):
        for suffix in ("/../../case", "_a/../b", "_foo;bar", "missing_prefix"):
            with self.assertRaises(ValueError):
                builder.build_one("fm-fire", case_suffix=suffix)

    def test_refined_mesh_keeps_local_controls_and_separate_checks(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "log.checkMesh").write_text("Failed 1 mesh checks.\n")
            with patch.object(builder, "run", side_effect=[
                SimpleNamespace(stdout='{"setup": true}'),
                SimpleNamespace(stdout='{"n_cells": 100, "n_failed_checks": 1}'),
            ]) as runner, patch.object(builder.subprocess, "run", return_value=SimpleNamespace(returncode=0, stdout="Mesh OK.\n", stderr="")) as checker:
                report = builder.mesh_case("drivaer", root, [{"name": "Body", "path": root / "body.stl"}], None, refined=True)
            setup = runner.call_args_list[0].args[0]
            self.assertEqual("0.6", setup[setup.index("--cell-size") + 1])
            self.assertEqual("4", setup[setup.index("--surf-lo") + 1])
            self.assertEqual({"Body": [4, 4]}, json.loads(setup[setup.index("--surface-levels-json") + 1]))
            self.assertIn('set --; source "$profile"', checker.call_args.args[0][2])
            solve = runner.call_args_list[1].args[0]
            self.assertEqual("1", solve[solve.index("--nproc") + 1])
            self.assertIn("full", solve)
            self.assertEqual(1, report["quality"]["n_failed_checks"])
            self.assertTrue(report["ordinary_check"]["mesh_ok"])
            self.assertTrue((root / "log.checkMesh.basic").is_file())


if __name__ == "__main__":
    unittest.main()
