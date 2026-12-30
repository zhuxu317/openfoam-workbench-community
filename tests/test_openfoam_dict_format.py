from __future__ import annotations

import unittest

from backend.openfoam_dict import format_generated_foam, format_openfoam_dictionary


COMPACT_CONTROL = """FoamFile { version 2.0; format ascii; class dictionary; object controlDict; }
application     blockMesh;
startFrom       startTime;
endTime         1;
"""


class OpenFoamDictionaryFormatTests(unittest.TestCase):
    def test_generated_literals_keep_selectors_and_grouping(self):
        source = 'FoamFile { object U; } boundaryField { "(in|out);{test}" { type fixedValue; value uniform (1 2 3); } }'
        result = format_generated_foam(source)
        self.assertIn('    "(in|out);{test}"\n    {\n        type fixedValue;\n        value uniform (1 2 3);', result)
        self.assertEqual(result, format_generated_foam(result))
        for opaque in ('#include "file"', '/* custom */', '// comment', '${other}', '\x00'):
            self.assertEqual(format_generated_foam(source + opaque), source + opaque)

    def test_compact_header_becomes_tutorial_style(self) -> None:
        formatted = format_openfoam_dictionary(COMPACT_CONTROL)

        self.assertTrue(formatted.startswith("/*--------------------------------*- C++ -*"))
        self.assertIn("|   \\\\  /    A nd", formatted)
        self.assertIn("FoamFile\n{\n", formatted)
        self.assertIn("    version     2.0;", formatted)
        self.assertIn("    object      controlDict;", formatted)
        self.assertIn("\napplication     blockMesh;\n", formatted)
        self.assertTrue(formatted.endswith("// ************************************************************************* //\n"))

    def test_formatting_is_idempotent_and_preserves_body(self) -> None:
        once = format_openfoam_dictionary(COMPACT_CONTROL)
        twice = format_openfoam_dictionary(once)

        self.assertEqual(twice, once)
        self.assertIn("startFrom       startTime;", twice)
        self.assertIn("endTime         1;", twice)


if __name__ == "__main__":
    unittest.main()
