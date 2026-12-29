from __future__ import annotations

import unittest

from scripts.showcase_geometry_inspection import data_center_inspection_manifest


def face(face_id: str, centroid: list[float], normal: list[float], area: float = 1.0) -> dict:
    return {
        "face_id": face_id,
        "surface_type": "Plane",
        "area_m2": area,
        "centroid_m": centroid,
        "normal": normal,
    }


def candidate(name: str, centroid: list[float], normal: list[float], area: float = 1.0) -> dict:
    epsilon = 1e-7
    return {
        "recommended_name": name,
        "selection_rule": {
            "selectors": [{
                "surface_type": "plane",
                "area_m2": area,
                "area_tolerance_m2": 1e-6,
                "centroid_range_m": [
                    [value - epsilon for value in centroid],
                    [value + epsilon for value in centroid],
                ],
                "plane_normal": normal,
                "normal_tolerance": 1e-6,
                "geometry_signature": f"signature-{name}",
            }],
        },
    }


class ShowcaseGeometryInspectionTests(unittest.TestCase):
    def test_data_center_faces_are_separated_into_display_and_cfd_groups(self):
        worker = {"bodies": [{"enabled": True, "faces": [
            face("room-south", [5, 0, 1.6], [0, -1, 0], 32),
            face("rack-west", [3.575, 2.4, 1], [1, 0, 0], 2.4),
            face("supply-bottom", [3.875, 3.5, -0.25], [0, 0, -1], 0.36),
            face("return-top", [4.2, 1, 3.5], [0, 0, 1], 0.64),
        ]}]}
        project = {"cfd_patch_candidates": [
            candidate("Room_South_Wall", [5, 0, 1.6], [0, -1, 0], 32),
            candidate("Rack_A_01", [3.575, 2.4, 1], [1, 0, 0], 2.4),
            candidate("Supply_01_Bottom_Inlet", [3.875, 3.5, -0.25], [0, 0, -1], 0.36),
            candidate("Return_A_01_Top_Outlet", [4.2, 1, 3.5], [0, 0, 1], 0.64),
        ]}

        manifest = data_center_inspection_manifest(worker, project)

        self.assertEqual(4, manifest["diagnostics"]["classified_face_count"])
        self.assertEqual([], manifest["diagnostics"]["unclassified_face_ids"])
        self.assertEqual(["room-south"], manifest["open_enclosure_face_ids"])
        display = {group["name"]: group["face_ids"] for group in manifest["display_groups"]}
        self.assertEqual(["rack-west"], display["Rack surfaces"])
        patches = {group["name"]: group for group in manifest["cfd_patch_groups"]}
        self.assertEqual("inlet", patches["supplyInlets"]["semantic"])
        self.assertTrue(patches["supplyInlets"]["read_only"])

    def test_missing_and_ambiguous_selectors_are_reported_without_guessing(self):
        shared = face("face-a", [0, 0, 0], [0, 0, 1])
        duplicate = face("face-b", [0, 0, 0], [0, 0, 1])
        worker = {"bodies": [{"enabled": True, "faces": [shared, duplicate]}]}
        project = {"cfd_patch_candidates": [
            candidate("Room_Ceiling", [0, 0, 0], [0, 0, 1]),
            candidate("Room_Floor", [2, 2, 2], [0, 0, -1]),
        ]}

        manifest = data_center_inspection_manifest(worker, project)

        self.assertEqual(1, len(manifest["diagnostics"]["ambiguous_selectors"]))
        self.assertEqual(1, len(manifest["diagnostics"]["unresolved_selectors"]))
        self.assertEqual([], manifest["display_groups"])


if __name__ == "__main__":
    unittest.main()
