from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from api.solver import SolverRequest


class SurfaceSourceRequestTests(unittest.TestCase):
    def test_solver_request_accepts_hrr_time_series(self) -> None:
        request = SolverRequest(
            case_path="/tmp/example",
            sources=[
                {
                    "name": "iso9705_ramp",
                    "delivery_mode": "surface_patch",
                    "patch_name": "Burner_Inlet",
                    "fuel_species": "C3H8",
                    "heat_of_combustion": 46_400_000,
                    "pilot_power": 0,
                    "time_series": [
                        {"time": 0, "target_hrr": 0, "temperature": 293.15},
                        {"time": 10, "target_hrr": 100_000, "temperature": 293.15},
                        {"time": 600, "target_hrr": 100_000, "temperature": 293.15},
                        {"time": 610, "target_hrr": 300_000, "temperature": 293.15},
                    ],
                }
            ],
        )

        source = request.sources[0]
        self.assertEqual(source.delivery_mode, "surface_patch")
        self.assertEqual(source.patch_name, "Burner_Inlet")
        self.assertEqual(len(source.time_series), 4)
        self.assertEqual(source.time_series[-1].target_hrr, 300_000)

    def test_surface_source_can_declare_a_wall_face_patch_selection(self) -> None:
        request = SolverRequest(
            case_path="/tmp/example",
            sources=[{
                "name": "steckler_burner",
                "delivery_mode": "surface_patch",
                "patch_name": "Boundary_Methane_Burner",
                "patch_creation": {
                    "parent_patch": "Floor",
                    "center": [0, 0, 0],
                    "normal": [0, 0, 1],
                    "radius": 0.15,
                    "half_thickness": 0.02,
                },
                "fuel_species": "CH4",
                "target_hrr": 62_900,
                "heat_of_combustion": 50_027_365,
                "pilot_power": 0,
            }],
        )

        selection = request.sources[0].patch_creation
        self.assertEqual(selection.parent_patch, "Floor")
        self.assertEqual(selection.radius, 0.15)


if __name__ == "__main__":
    unittest.main()
