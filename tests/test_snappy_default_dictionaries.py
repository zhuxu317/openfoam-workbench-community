from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from scripts.snappy_run import (
    DECOMPOSE_PAR_DICT_TEMPLATE,
    MIN_CONTROL_DICT,
    MIN_FV_SCHEMES,
    ensure_min_dicts,
    write_decompose_par_dict,
)


class SnappyDefaultDictionaryTests(unittest.TestCase):
    def test_defaults_use_readable_openfoam_block_format(self) -> None:
        self.assertTrue(MIN_CONTROL_DICT.startswith("/*--------------------------------*- C++ -*"))
        self.assertIn("FoamFile\n{\n", MIN_CONTROL_DICT)
        self.assertIn("    object      controlDict;", MIN_CONTROL_DICT)
        self.assertNotIn("FoamFile {", MIN_CONTROL_DICT)
        self.assertTrue(MIN_CONTROL_DICT.endswith("// ************************************************************************* //\n"))
        self.assertIn("ddtSchemes\n{\n", MIN_FV_SCHEMES)
        self.assertIn("numberOfSubdomains      8;", DECOMPOSE_PAR_DICT_TEMPLATE.format(nproc=8))

    def test_generated_case_dictionaries_are_formatted_and_existing_files_are_preserved(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            case = Path(temporary)
            ensure_min_dicts(case)
            control = case / "system" / "controlDict"
            self.assertEqual(control.read_text(), MIN_CONTROL_DICT)
            write_decompose_par_dict(case, 4)
            decompose = (case / "system" / "decomposeParDict").read_text()
            self.assertIn("    object      decomposeParDict;", decompose)
            self.assertIn("numberOfSubdomains      4;", decompose)
            self.assertTrue(decompose.startswith("/*--------------------------------*- C++ -*"))
            control.write_text("user custom controlDict\n")
            ensure_min_dicts(case)
            self.assertEqual(control.read_text(), "user custom controlDict\n")


if __name__ == "__main__":
    unittest.main()
