from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from core.foam_boundary import (
    _boundary_patch_type_map,
    _field_patch_entries,
    _field_patch_selectors,
    _foam_top_blocks,
    _ui_boundary_type,
)


BOUNDARY = """FoamFile
{
    class polyBoundaryMesh;
}
2
(
    inlet
    {
        type patch;
        nFaces 2;
        startFace 0;
    }
    frontAndBack
    {
        type empty;
        nFaces 4;
        startFace 2;
    }
)
"""

FIELD = """FoamFile
{
    class volScalarField;
}
boundaryField
{
    inlet
    {
        type fixedValue;
    }
    "wall.*"
    {
        type zeroGradient;
    }
}
"""


class FoamBoundaryUtilityTests(unittest.TestCase):
    def test_patch_type_map_and_ui_semantics_are_stable(self) -> None:
        with tempfile.TemporaryDirectory(prefix="prepfoam-boundary-") as raw:
            case = Path(raw)
            boundary = case / "constant/polyMesh/boundary"
            boundary.parent.mkdir(parents=True)
            boundary.write_text(BOUNDARY)
            self.assertEqual(
                {"inlet": "patch", "frontAndBack": "empty"},
                _boundary_patch_type_map(case),
            )
        self.assertEqual("patch", _ui_boundary_type("patch"))
        self.assertEqual("symmetry", _ui_boundary_type("symmetryPlane"))
        self.assertEqual("wall", _ui_boundary_type("mappedWall"))

    def test_field_parser_supports_literal_and_regex_patch_selectors(self) -> None:
        with tempfile.TemporaryDirectory(prefix="prepfoam-field-") as raw:
            field = Path(raw) / "0" / "T"
            field.parent.mkdir()
            field.write_text(FIELD)
            self.assertEqual(["inlet", "wall.*"], _field_patch_selectors(field))
        entries = _field_patch_entries(FIELD)
        self.assertEqual(["inlet", "wall.*"], [name for name, _ in entries])
        self.assertIn("type fixedValue;", entries[0][1])

    def test_top_level_blocks_ignores_foam_file_header(self) -> None:
        self.assertEqual(["inlet", "outlet"], _foam_top_blocks(
            "FoamFile\n{ class dictionary; }\n"
            "inlet\n{ type wall; }\n"
            "outlet\n{ type patch; }\n"
        ))


if __name__ == "__main__":
    unittest.main()