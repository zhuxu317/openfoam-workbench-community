from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from api.monitor import (  # noqa: E402
    ApplyRequest,
    MonitorSetIn,
    ProbeIn,
    _same_point,
    apply_monitors,
)
from core.case_paths import DEFAULT_CASES_ROOT  # noqa: E402


class ProbeValidationTests(unittest.TestCase):
    def test_coordinate_matching_tolerates_openfoam_roundoff_only(self) -> None:
        self.assertTrue(_same_point((1.0, 2.0, 3.0), (1.0 + 1e-11, 2.0, 3.0)))
        self.assertFalse(_same_point((1.0, 2.0, 3.0), (1.0 + 1e-5, 2.0, 3.0)))

    def test_apply_refuses_an_outside_probe_before_writing_control_dict(self) -> None:
        DEFAULT_CASES_ROOT.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=DEFAULT_CASES_ROOT) as directory:
            case = Path(directory)
            (case / "system").mkdir()
            control = case / "system/controlDict"
            control.write_text("original control dictionary")
            request = ApplyRequest(
                case_path=str(case),
                monitors=MonitorSetIn(
                    probes=[ProbeIn(name="outside", position=(99, 99, 99))]
                ),
            )
            validation = {
                "all_valid": False,
                "valid_count": 0,
                "invalid_count": 1,
                "probes": [{"name": "outside", "valid": False}],
            }
            with patch("api.monitor._validate_probe_locations", return_value=validation):
                with self.assertRaises(HTTPException) as raised:
                    apply_monitors(request)
            self.assertEqual(raised.exception.status_code, 422)
            self.assertEqual(control.read_text(), "original control dictionary")


if __name__ == "__main__":
    unittest.main()
