from __future__ import annotations

import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from core.rack_conformal_mesh import (
    build_rack_block_mesh,
    conformal_eligibility,
)


def cube(x: float, y: float, z: float, sx: float, sy: float, sz: float) -> dict:
    return {
        "kind": "cube",
        "matrix": [
            1, 0, 0, x,
            0, 1, 0, y,
            0, 0, 1, z,
            0, 0, 0, 1,
        ],
        "size": [sx, sy, sz],
        "center": False,
    }


class RackConformalMeshTests(unittest.TestCase):
    def test_axis_aligned_modules_compile_to_separate_wall_patches(self) -> None:
        eligibility = conformal_eligibility({
            "Fuel_Wood_Pallet": [cube(0, 0, 0, 1, 1, 0.1)],
            "Fuel_Cardboard_Box": [cube(0, 0, 0.102, 1, 1, 1)],
        })

        self.assertTrue(eligibility["eligible"])
        dictionary, summary = build_rack_block_mesh(
            eligibility["boxes"],
            pad_xy=0.5,
            pad_z_bottom=0.5,
            pad_z_top=1.0,
            base_cell_size=0.2,
            near_cell_size=0.05,
            contact_tolerance=0.005,
        )

        self.assertIn("Fuel_Wood_Pallet", summary["patches"])
        self.assertIn("Fuel_Cardboard_Box", summary["patches"])
        self.assertIn("type wall;", dictionary)
        self.assertEqual(summary["coordinate_planes"][2], 5)
        self.assertEqual(summary["contact_tolerance"], 0.005)
        self.assertLessEqual(summary["effective_base_cell_size"], 0.2)

    def test_non_cube_primitive_is_not_eligible(self) -> None:
        eligibility = conformal_eligibility({
            "Fuel_Cylinder": [{"kind": "cylinder", "matrix": [1] * 16}],
        })

        self.assertFalse(eligibility["eligible"])
        self.assertEqual(
            eligibility["unsupported"][0]["reason"],
            "not an axis-aligned cube",
        )

    def test_film_receivers_are_split_by_orientation_on_carrier_mesh(self) -> None:
        eligibility = conformal_eligibility({
            "Fuel_Cardboard_BoxArray": [cube(0, 0, 0, 1, 1, 1)],
        })
        dictionary, summary = build_rack_block_mesh(
            eligibility["boxes"],
            pad_xy=0.5,
            pad_z_bottom=0.5,
            pad_z_top=1.0,
            base_cell_size=0.2,
            near_cell_size=0.05,
            directional_patch_prefixes=("Fuel_Cardboard",),
        )

        expected = {
            f"Fuel_Cardboard_BoxArray_{suffix}"
            for suffix in ("Xp", "Xm", "Yp", "Ym", "Zp", "Zm")
        }
        self.assertTrue(expected.issubset(summary["patches"]))
        self.assertTrue(all(name in dictionary for name in expected))
        self.assertFalse(
            summary["patch_lineage"]["Fuel_Cardboard_BoxArray_Zm"]["surface_film_wetted"]
        )
        self.assertTrue(
            summary["patch_lineage"]["Fuel_Cardboard_BoxArray_Zp"]["surface_film_wetted"]
        )


if __name__ == "__main__":
    unittest.main()
