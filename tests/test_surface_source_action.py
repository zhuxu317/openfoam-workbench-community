from pathlib import Path
import sys
import unittest

from pydantic import TypeAdapter, ValidationError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from core.actions import (
    ACTION_GUIDE,
    Action,
    AddBurnerSourceAction,
    GenerateBlockMeshAction,
    SetBlockMeshDimensionsAction,
    SECTION_OF_KIND,
)


class SurfaceSourceActionTests(unittest.TestCase):
    def test_blockmesh_actions_accept_only_nonempty_numeric_dimensions(self) -> None:
        resize = SetBlockMeshDimensionsAction(values={"side_length": 0.5})
        regenerate = GenerateBlockMeshAction()
        self.assertEqual({"side_length": 0.5}, resize.values)
        self.assertEqual("generate_blockmesh", regenerate.kind)
        with self.assertRaises(ValidationError):
            SetBlockMeshDimensionsAction(values={})

    def test_action_accepts_temporal_surface_burner(self) -> None:
        action = AddBurnerSourceAction(
            name="iso9705_ramp",
            delivery_mode="surface_patch",
            patch_name="Burner_Inlet",
            fuel_species="C3H8",
            start_time=0,
            duration=610,
            inlet_temperature=293.15,
            heat_of_combustion=46_400_000,
            pilot_power=0,
            profile_storage="csv_file",
            time_series=[
                {"time": 0, "target_hrr": 0, "temperature": 293.15},
                {"time": 10, "target_hrr": 100_000, "temperature": 293.15},
                {"time": 600, "target_hrr": 100_000, "temperature": 293.15},
                {"time": 610, "target_hrr": 300_000, "temperature": 293.15},
            ],
        )

        self.assertEqual(action.delivery_mode, "surface_patch")
        self.assertEqual(action.patch_name, "Burner_Inlet")
        self.assertEqual(action.profile_storage, "csv_file")
        self.assertEqual(action.time_series[-1].target_hrr, 300_000)

    def test_action_rejects_surface_burner_without_patch(self) -> None:
        with self.assertRaisesRegex(ValidationError, "patch_name"):
            AddBurnerSourceAction(
                name="missing_patch",
                start_time=0,
                duration=30,
                target_hrr=22_500,
                fuel_species="CH4",
                heat_of_combustion=46_400_000,
                inlet_temperature=293.15,
            )

    def test_action_defaults_to_a_creatable_temporary_surface_inlet(self) -> None:
        action = AddBurnerSourceAction(
            name="rack_pilot",
            patch_name="RackPilot_Inlet",
            patch_creation={
                "parent_patch": "Floor",
                "center": [1.0, 2.0, 0.0],
                "normal": [0.0, 0.0, 1.0],
                "radius": 0.0127,
                "half_thickness": 0.01,
            },
            start_time=0,
            duration=30,
            target_hrr=22_500,
            fuel_species="CH4",
            heat_of_combustion=46_400_000,
            inlet_temperature=293.15,
        )

        self.assertEqual(action.delivery_mode, "surface_patch")
        self.assertEqual(action.pilot_power, 0)
        self.assertEqual(action.patch_creation.parent_patch, "Floor")

    def test_action_rejects_duplicate_profile_times(self) -> None:
        with self.assertRaisesRegex(ValidationError, "strictly increasing"):
            AddBurnerSourceAction(
                name="duplicate_time",
                delivery_mode="surface_patch",
                patch_name="Burner_Inlet",
                start_time=0,
                duration=2,
                fuel_species="CH4",
                inlet_temperature=293.15,
                pilot_power=0,
                time_series=[
                    {"time": 1, "target_hrr": 0},
                    {"time": 1, "target_hrr": 100_000},
                ],
            )

    def test_copilot_burner_examples_match_the_action_schema(self) -> None:
        adapter = TypeAdapter(Action)
        examples = [
            row["example"]
            for row in ACTION_GUIDE
            if row["example"]["kind"] == "add_burner_source"
        ]
        self.assertEqual(len(examples), 1)
        for example in examples:
            adapter.validate_python(example)
        self.assertEqual(SECTION_OF_KIND["add_burner_source"], "geometry")


if __name__ == "__main__":
    unittest.main()
