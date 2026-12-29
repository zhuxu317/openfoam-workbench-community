from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from core.solver_source_catalog import (
    catalog_for_context,
    related_source_editable,
    related_source_language,
)


def item_factory(**payload):
    return SimpleNamespace(**payload)


class SolverSourceCatalogTests(unittest.TestCase):
    def test_geometry_catalog_is_grouped_and_filters_binary_files(self) -> None:
        with tempfile.TemporaryDirectory(prefix="prepfoam-source-catalog-") as raw:
            case = Path(raw)
            (case / "system").mkdir()
            (case / "freeform.scad").write_text("cube(1);")
            (case / "system/blockMeshDict").write_text("FoamFile {}")
            (case / "system/mesh.png").write_bytes(b"\0png")
            rows = catalog_for_context(case, "geometry", item_factory)
            paths = [row.relative_path for row in rows]
            self.assertEqual(["system/blockMeshDict", "freeform.scad"], paths)
            self.assertTrue(rows[0].editable)
            self.assertEqual("OpenSCAD", related_source_language(Path("freeform.scad")))

    def test_boundary_catalog_discovers_initial_fields_and_read_only_mesh_metadata(self) -> None:
        with tempfile.TemporaryDirectory(prefix="prepfoam-source-boundary-") as raw:
            case = Path(raw)
            (case / "0").mkdir()
            (case / "constant/polyMesh").mkdir(parents=True)
            (case / "0/U").write_text("field")
            (case / "0/p").write_text("field")
            (case / "constant/polyMesh/boundary").write_text("mesh")
            rows = catalog_for_context(case, "bc:inlet", item_factory)
            by_path = {row.relative_path: row for row in rows}
            self.assertIn("0/U", by_path)
            self.assertIn("constant/polyMesh/boundary", by_path)
            self.assertTrue(by_path["0/U"].editable)
            self.assertFalse(by_path["constant/polyMesh/boundary"].editable)

    def test_source_editability_and_language_are_context_free(self) -> None:
        self.assertFalse(related_source_editable(Path("constant/polyMesh/boundary")))
        self.assertFalse(related_source_editable(Path("constant/materials.json")))
        self.assertTrue(related_source_editable(Path("system/controlDict")))
        self.assertEqual("JSON", related_source_language(Path("VTK/series.series")))
        self.assertEqual("data", related_source_language(Path("post/data.csv")))
        self.assertEqual("log", related_source_language(Path("log.solver.txt")))


if __name__ == "__main__":
    unittest.main()