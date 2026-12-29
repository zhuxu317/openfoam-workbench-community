from __future__ import annotations

import tempfile
import unittest
import sys
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from backend.api import case as case_api


class CaseTreeTests(unittest.TestCase):
    def test_case_tree_is_bounded_and_reports_openfoam_layout(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            case = Path(temporary) / "rack_case"
            (case / "0").mkdir(parents=True)
            (case / "constant" / "polyMesh").mkdir(parents=True)
            (case / "system").mkdir()
            (case / "system" / "controlDict").write_text("application fireFoam;\n")
            (case / "constant" / "polyMesh" / "points").write_text("points\n")
            with patch.object(case_api, "_validate_case", return_value=case.resolve()):
                response = case_api.case_tree(case_api.CaseTreeRequest(
                    case_path=str(case), max_depth=3, max_entries=100,
                ))

        self.assertEqual(response["case_path"], str(case.resolve()))
        names = [child["name"] for child in response["tree"]["children"]]
        self.assertEqual(names, ["0", "constant", "system"])
        system = next(child for child in response["tree"]["children"] if child["name"] == "system")
        self.assertEqual(system["children"][0]["relative_path"], "system/controlDict")
        self.assertEqual(system["children"][0]["type"], "file")

    def test_case_tree_does_not_bypass_case_path_validation(self) -> None:
        with patch.object(case_api, "_validate_case", side_effect=HTTPException(400, "outside case root")):
            with self.assertRaises(HTTPException):
                case_api.case_tree(case_api.CaseTreeRequest(case_path="/etc"))


if __name__ == "__main__":
    unittest.main()
