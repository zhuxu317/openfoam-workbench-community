from __future__ import annotations

import tempfile
import unittest
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from api.case import _control_dict_state


class CaseControlDictTests(unittest.TestCase):
    def test_case_load_controls_preserve_authored_tutorial_horizon(self) -> None:
        with tempfile.TemporaryDirectory(prefix="prepfoam-control-state-") as raw:
            control = Path(raw) / "controlDict"
            control.write_text(
                "application fireFoam;\n"
                "startFrom startTime;\n"
                "startTime 0;\n"
                "endTime 3.0;\n"
                "deltaT 0.001;\n"
                "writeControl adjustable;\n"
                "writeInterval 0.1;\n"
                "purgeWrite 0;\n"
                "writeFormat binary;\n"
                "writePrecision 6;\n"
                "adjustTimeStep yes;\n"
                "maxCo 0.5;\n"
                "maxDeltaT 0.1;\n"
                "functions { monitor { writeControl timeStep; writeInterval 1; } }\n"
            )

            state = _control_dict_state(control)

            self.assertEqual(3.0, state["end_time"])
            self.assertEqual(0.1, state["write_interval"])
            self.assertEqual("adjustable", state["write_control"])
            self.assertTrue(state["adjust_time_step"])
