import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

import numpy as np
import pyvista as pv

from scripts.cache_result_surfaces import build_cache


class ResultSurfacePlaneTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.case = Path(directory.name)
        self.snapshot = self.case / "VTK" / "cavity_100"
        self.snapshot.mkdir(parents=True)

    def render(self, dimensions, spacing, origin=(0, 0, 0)):
        grid = pv.ImageData(dimensions=dimensions, spacing=spacing, origin=origin)
        grid.cell_data["p"] = np.arange(grid.n_cells, dtype=float)
        grid.cast_to_unstructured_grid().save(self.snapshot / "internal.vtu")
        result = build_cache(self.case, max_points=160_000, force=False)
        self.assertFalse(result["skipped"])
        item, = result["surfaces"]
        surface = pv.read(Path(result["cache_dir"]) / item["snapshot"] / item["file"])
        return item, surface

    def test_cavity_one_layer_slices_all_400_cells(self):
        item, surface = self.render((21, 21, 2), (0.005, 0.005, 0.01))
        self.assertEqual(item["source"], "center_slice_z")
        self.assertEqual((item["points"], item["cells"]), (441, 400))
        self.assertTrue(np.allclose(surface.points[:, 2], 0.005))
        self.assertEqual(set(surface.cell_data["p"]), set(range(400)))
        self.assertEqual(build_cache(self.case, 160_000, False)["surfaces"][0]["source"], "cached")

    def test_refresh_preserves_legacy_data_and_rebuilds_stale_surfaces(self):
        import os
        root = self.case / "postProcessing/resultPreview/cavity_100"
        root.mkdir(parents=True)
        legacy = root / "internal_surface.vtp"
        legacy.write_bytes(b"existing legacy data")
        item, _ = self.render((21, 21, 2), (0.005, 0.005, 0.01))
        self.assertEqual(item["file"], "internal_surface_v2.vtp")
        self.assertEqual(build_cache(self.case, 160000, False)["surfaces"][0]["source"], "cached")
        os.utime(root / item["file"], ns=(0, 0))
        self.assertEqual(build_cache(self.case, 160000, False)["surfaces"][0]["cells"], 400)
        self.assertEqual(build_cache(self.case, 160000, True)["surfaces"][0]["source"], "center_slice_z")
        self.assertEqual(legacy.read_bytes(), b"existing legacy data")

    def test_thin_multilayer_3d_keeps_existing_center_plane(self):
        item, surface = self.render((21, 21, 3), (0.005, 0.005, 0.005), origin=(0, 0, 1000))
        self.assertEqual(item["source"], "center_slice_x")
        self.assertEqual(surface.n_cells, 40)

    def test_thick_extrusion_keeps_existing_3d_plane(self):
        item, _ = self.render((21, 21, 2), (0.005, 0.005, 0.08))
        self.assertEqual(item["source"], "center_slice_x")

    def test_geometry_fallback_reads_earliest_global_boundary_alongside_regions(self):
        (self.case / "VTK" / "solid_wall").mkdir()
        (self.case / "VTK" / "fluid_2").mkdir()
        for step in (100, 20):
            boundary = self.case / "VTK" / f"cavity_{step}" / "boundary"
            boundary.mkdir(parents=True)
            pv.Cube().save(boundary / f"wall{step}.vtp")
        exporter = Path(__file__).resolve().parents[1] / "scripts" / "export_mesh_data.py"
        result = subprocess.run([sys.executable, str(exporter), "--case", str(self.case)],
                                capture_output=True, text=True, check=True, timeout=20)
        payload = json.loads(result.stdout)
        self.assertEqual([p["name"] for p in payload["patches"]], ["wall20"])
        self.assertEqual(len(payload["patches"][0]["indices"]), 36)
