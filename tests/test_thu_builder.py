import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch


HAS_GEOMETRY = all(importlib.util.find_spec(name) for name in ("numpy", "pyvista", "trimesh", "PIL"))
if HAS_GEOMETRY:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    try:
        import build_thu_demo as builder
    finally:
        sys.path.pop(0)


@unittest.skipUnless(HAS_GEOMETRY, "THU CAD builder checks require the declared geometry environment")
class THUBuilderTests(unittest.TestCase):
    def item(self, name="Test_Building"):
        return {"name": name, "id": "way/test", "label": "Test", "height_m": 7,
                "height_status": "illustrative_estimate", "details": {},
                "rings_m": [[[0, 0], [0, 4], [12, 4], [12, 0]]]}

    def test_stable_names_and_courtyard_difference(self):
        item = self.item()
        item["rings_m"].append([[1, 1], [1, 3], [3, 3], [3, 1]])
        code = builder.building_code(item)
        self.assertIn("module Test_Building()", code)
        self.assertEqual(code.count("polygon(points="), 2)
        self.assertIn("difference()", code)
        self.assertIn("linear_extrude(height=7.0)", code)
        with self.assertRaisesRegex(ValueError, "module name"):
            builder.building_code({**item, "name": 'x();import("bad")'})

    def test_gate_preserves_three_boolean_openings(self):
        item = self.item("Second_Gate")
        item["details"] = {"opening_width_fraction": 0.23, "opening_spring_m": 3.2}
        code = builder.building_code(item)
        self.assertIn("difference()", code)
        self.assertIn("for(x=[-3.719", code)
        self.assertIn("rotate([90,0,0]) cylinder", code)

    def test_dome_breakdown_cannot_change_reported_height(self):
        item = self.item("Tsinghua_Auditorium")
        item.update(height_m=27, details={"body_height_m": 16, "drum_height_m": 7, "dome_radius_m": 11, "dome_rise_m": 4})
        self.assertIn("sphere(r=11.0", builder.building_code(item))
        item["details"]["dome_rise_m"] = 9
        with self.assertRaisesRegex(ValueError, "total height"):
            builder.building_code(item)

    def test_geometry_build_refuses_existing_directory_before_compilation(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "scene.json"
            source.write_text("{}")
            with patch.object(builder, "compile_scad") as compile_mock:
                with self.assertRaises(FileExistsError):
                    builder.build_geometry(source, root)
                compile_mock.assert_not_called()

    def test_explicit_ground_bounds_and_recreation_class(self):
        scene = {"parameters": {"mesh": {"context_margin_m": 1, "ground_raster_m": 1,
                                        "ground_bounds_m": [[-2, -2], [3, 3]]}},
                 "landcover": [{"id": "way/test", "tags": {"leisure": "playground"},
                                "rings_m": [[[-1, -1], [2, -1], [2, 2], [-1, 2]]]}]}
        with tempfile.TemporaryDirectory() as temporary:
            bounds = builder.np.array([[0, 0, 0], [1, 1, 2]])
            assets, report = builder.ground_assets(scene, Path(temporary), bounds)
            self.assertEqual({asset["name"] for asset in assets}, {"Ground_General", "Ground_Recreation"})
            self.assertEqual(report["bounds_m"], [[-2, -2], [3, 3]])
            scene["parameters"]["mesh"]["ground_bounds_m"] = [[0.5, 0], [3, 3]]
            with self.assertRaisesRegex(ValueError, "contain all selected buildings"):
                builder.ground_assets(scene, Path(temporary), bounds)

    def test_mesh_refuses_existing_polymesh_or_wrong_builder(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            state = root / "THU_BUILD_STATE.json"
            state.write_text(json.dumps({"builder": "other", "stage": "geometry_validated"}))
            with patch.object(builder, "run") as run_mock:
                with self.assertRaisesRegex(ValueError, "new unmeshed"):
                    builder.mesh_and_publish(root)
                state.write_text(json.dumps({"builder": "thu-v1", "stage": "geometry_validated"}))
                (root / "constant" / "polyMesh").mkdir(parents=True)
                with self.assertRaisesRegex(ValueError, "new unmeshed"):
                    builder.mesh_and_publish(root)
                run_mock.assert_not_called()


if __name__ == "__main__":
    unittest.main()
