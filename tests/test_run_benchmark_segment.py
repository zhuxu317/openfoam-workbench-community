from __future__ import annotations

import sys
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

from run_benchmark_segment import segment_reached_target, segment_target


class BenchmarkSegmentCompletionTests(unittest.TestCase):
    def test_end_time_and_delta_t_define_target_gate(self) -> None:
        target, tolerance = segment_target({
            "control_dict": {"end_time": 60, "delta_t": 0.005}
        })

        self.assertEqual(target, 60.0)
        self.assertAlmostEqual(tolerance, 0.0075)
        self.assertTrue(segment_reached_target([0.0, 59.995], target, tolerance))

    def test_normal_process_exit_before_target_is_incomplete(self) -> None:
        target, tolerance = segment_target({
            "control_dict": {"end_time": 60, "delta_t": 0.005}
        })

        self.assertFalse(segment_reached_target([0.0, 7.645], target, tolerance))

    def test_missing_target_preserves_generic_runner_compatibility(self) -> None:
        target, tolerance = segment_target({})

        self.assertIsNone(target)
        self.assertTrue(segment_reached_target([], target, tolerance))


if __name__ == "__main__":
    unittest.main()
