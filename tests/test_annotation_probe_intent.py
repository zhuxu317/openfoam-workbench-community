from __future__ import annotations

import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from api.vision import _probe_advice_only  # noqa: E402


class AnnotationProbeIntentTests(unittest.TestCase):
    def test_thermocouple_selection_report_does_not_request_a_probe(self) -> None:
        self.assertTrue(_probe_advice_only(
            "Finally, provide a report about how to choose the thermocouple according to the result."
        ))
        self.assertTrue(_probe_advice_only("请根据结果给出热电偶选型建议"))

    def test_explicit_thermocouple_placement_remains_actionable(self) -> None:
        self.assertFalse(_probe_advice_only("Add a thermocouple here and recommend its range."))
        self.assertFalse(_probe_advice_only("请在这里布置一个热电偶并给出选型建议"))


if __name__ == "__main__":
    unittest.main()
