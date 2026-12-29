from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

from pydantic import TypeAdapter, ValidationError


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from api.materials import remove_material_targets
from api.openscad import _parse_modules, _remove_scad_module
from core.actions import (
    ACTION_GUIDE,
    Action,
    EditOpenScadGeometryAction,
    RemoveOpenScadModuleAction,
    SECTION_OF_KIND,
)


SCAD = """$fn=32;
HEIGHT = 2;

module Solid_Steel_LinerArray() {
  cube([1, 1, HEIGHT]);
}

module Fuel_Cardboard_BoxArray() {
  translate([2, 0, 0]) cube([1, 1, HEIGHT]);
}

Solid_Steel_LinerArray();
Fuel_Cardboard_BoxArray();
"""


class OpenScadModuleRemovalTests(unittest.TestCase):
    def test_removes_only_the_exact_module_definition_and_call(self) -> None:
        updated = _remove_scad_module(SCAD, "Solid_Steel_LinerArray")

        self.assertEqual(_parse_modules(updated), ["Fuel_Cardboard_BoxArray"])
        self.assertNotIn("Solid_Steel_LinerArray", updated)
        self.assertIn("HEIGHT = 2;", updated)
        self.assertIn("Fuel_Cardboard_BoxArray();", updated)

    def test_rejects_unknown_or_only_module(self) -> None:
        with self.assertRaisesRegex(ValueError, "does not exist"):
            _remove_scad_module(SCAD, "Solid_Steel_Missing")
        one_module = "module Solid_Steel_Only() { cube(1); }\nSolid_Steel_Only();\n"
        with self.assertRaisesRegex(ValueError, "only OpenSCAD geometry module"):
            _remove_scad_module(one_module, "Solid_Steel_Only")

    def test_removes_matching_material_assignment_from_both_sidecars(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            case = Path(directory)
            rows = [
                {"target": "Solid_Steel_LinerArray", "material_id": "steel_demo"},
                {"target": "Fuel_Cardboard_BoxArray", "material_id": "corrugated_cardboard_demo"},
            ]
            (case / ".prepfoam_materials.json").write_text(json.dumps({"assignments": rows}))
            (case / ".viscfd_metadata.json").write_text(json.dumps({
                "workflow": {"materials": {"assignments": rows, "library_schema": 5}},
            }))

            removed, kept = remove_material_targets(case, {"Solid_Steel_LinerArray"})

            self.assertEqual([row["target"] for row in removed], ["Solid_Steel_LinerArray"])
            self.assertEqual([row["target"] for row in kept], ["Fuel_Cardboard_BoxArray"])
            persisted = json.loads((case / ".prepfoam_materials.json").read_text())
            metadata = json.loads((case / ".viscfd_metadata.json").read_text())
            self.assertEqual(persisted["assignments"], kept)
            self.assertEqual(metadata["workflow"]["materials"]["assignments"], kept)

    def test_typed_action_requires_a_stable_module_name(self) -> None:
        action = RemoveOpenScadModuleAction(module_name="Solid_Steel_LinerArray")
        self.assertEqual(action.kind, "remove_openscad_module")
        with self.assertRaises(ValidationError):
            RemoveOpenScadModuleAction(module_name="Solid Steel Liner")

    def test_conversational_source_edit_is_a_typed_geometry_action(self) -> None:
        instruction = (
            "Keep each box pair joined only along x; restore the y-direction "
            "flue and preserve all other geometry."
        )
        action = EditOpenScadGeometryAction(instruction=instruction)

        self.assertEqual(action.kind, "edit_openscad_geometry")
        self.assertEqual(action.instruction, instruction)
        self.assertEqual(SECTION_OF_KIND[action.kind], "geometry")
        examples = [
            row["example"] for row in ACTION_GUIDE
            if row["example"]["kind"] == "edit_openscad_geometry"
        ]
        self.assertEqual(len(examples), 1)
        TypeAdapter(Action).validate_python(examples[0])
        with self.assertRaises(ValidationError):
            EditOpenScadGeometryAction(instruction="")


if __name__ == "__main__":
    unittest.main()
