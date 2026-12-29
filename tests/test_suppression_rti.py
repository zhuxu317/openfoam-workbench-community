from __future__ import annotations

import sys
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from core.suppression_rti import predict_activation


class SuppressionRtiTests(unittest.TestCase):
    def test_prediction_returns_trace_and_interpolated_activation(self):
        result = predict_activation(
            [(10.0, 500.0, 2.0), (0.0, 500.0, 2.0)],
            response_time_index=50.0,
            activation_temperature=341.15,
            ambient_temperature=293.15,
            conduction_factor=0.0,
        )
        self.assertTrue(result["activated"])
        self.assertGreater(result["activation_time"], 0.0)
        self.assertLess(result["activation_time"], 10.0)
        self.assertEqual([0.0, 10.0], [row["time"] for row in result["trace"]])
        self.assertFalse(result["closed_loop"])

    def test_prediction_can_report_no_activation(self):
        result = predict_activation(
            [(0.0, 300.0, 0.5), (10.0, 300.0, 0.5)],
            response_time_index=50.0,
            activation_temperature=341.15,
            ambient_temperature=293.15,
            conduction_factor=0.0,
        )
        self.assertFalse(result["activated"])
        self.assertIsNone(result["activation_time"])
        self.assertLess(result["last_element_temperature"], 341.15)

    def test_duplicate_times_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "strictly increasing"):
            predict_activation(
                [(0.0, 400.0, 1.0), (0.0, 410.0, 1.0)],
                response_time_index=50.0,
                activation_temperature=341.15,
                ambient_temperature=293.15,
                conduction_factor=0.0,
            )


if __name__ == "__main__":
    unittest.main()
