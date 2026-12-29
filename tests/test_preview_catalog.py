import contextlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
HAS_VIZ = all(importlib.util.find_spec(name) for name in ("meshio", "numpy", "pyvista"))


@unittest.skipUnless(HAS_VIZ, "preview catalog tests require the declared visualization environment")
class PreviewCatalogTests(unittest.TestCase):
    def test_thin_multilayer_mesh_is_not_default_visible_planar_grid(self):
        import pyvista as pv
        from scripts.cache_mesh_preview import _build_internal_grid_preview

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for layers, expected in ((2, 'planar_grid'), (5, 'all_cells')):
                snapshot = root / str(layers)
                snapshot.mkdir()
                grid = pv.ImageData(dimensions=(5, 5, layers), spacing=(25, 25, 1))
                grid.cast_to_unstructured_grid().save(snapshot / 'internal.vtu')
                preview = _build_internal_grid_preview(snapshot, snapshot / 'preview', 1000, False)
                self.assertEqual(preview['mode'], expected)
                self.assertEqual(bool(preview.get('default_visible')), layers == 2)

    def setUp(self):
        import meshio
        from scripts import preview_render
        self.meshio = meshio
        self.preview = preview_render

    def test_custom_surface_names_and_multiple_triangle_blocks(self):
        mesh = self.meshio.Mesh(
            points=[[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]],
            cells=[("triangle", [[0, 1, 2]]), ("triangle", [[0, 2, 3]])],
            cell_data={"gmsh:physical": [[7], [9]]},
            field_data={"customInlet": [7, 2], "customWall": [9, 2]},
        )
        with patch.object(self.preview.meshio, "read", return_value=mesh):
            _, surfaces, _ = self.preview._load_patches(Path("unused.msh"))
        self.assertEqual(set(surfaces), {"customInlet", "customWall"})
        self.assertEqual(surfaces["customInlet"].tolist(), [[0, 1, 2]])
        self.assertEqual(surfaces["customWall"].tolist(), [[0, 2, 3]])

    def test_real_catalog_subprocess_writes_no_preview(self):
        mesh = self.meshio.Mesh(
            points=[[0, 0, 0], [1, 0, 0], [0, 1, 0]],
            cells=[("triangle", [[0, 1, 2]])],
            cell_data={"gmsh:physical": [[7]], "gmsh:geometrical": [[7]]},
            field_data={"customInlet": [7, 2]},
        )
        with tempfile.TemporaryDirectory() as directory:
            case = Path(directory)
            self.meshio.write(case / "mesh.msh", mesh, file_format="gmsh22", binary=False)
            before = (case / "mesh.msh").read_bytes()
            result = subprocess.run([sys.executable, str(ROOT / "scripts/preview_render.py"),
                                     "--case", directory, "--catalog-only"],
                                    capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            summary = json.loads(result.stdout)
            self.assertEqual(summary["views"], [])
            self.assertEqual(summary["patches"][0]["name"], "customInlet")
            self.assertEqual(summary["patches"][0]["n_triangles"], 1)
            self.assertFalse((case / "preview").exists())
            self.assertEqual((case / "mesh.msh").read_bytes(), before)

    def test_formal_mesh_preference_does_not_read_stale_gmsh(self):
        import numpy as np
        with tempfile.TemporaryDirectory() as directory:
            case = Path(directory)
            (case / "mesh.msh").touch()
            (case / "constant/polyMesh").mkdir(parents=True)
            (case / "constant/polyMesh/points").touch()
            with (patch.object(sys, "argv", ["preview", "--case", directory, "--catalog-only", "--prefer-polymesh"]),
                  patch.object(self.preview, "_load_patches") as gmsh,
                  patch.object(self.preview, "_load_snappy_patches", return_value=(np.array([[0, 0, 0], [1, 1, 1]]), {}, {})) as formal,
                  contextlib.redirect_stdout(io.StringIO())):
                self.assertEqual(self.preview.main(), 0)
            gmsh.assert_not_called()
            formal.assert_called_once()


if __name__ == "__main__":
    unittest.main()
