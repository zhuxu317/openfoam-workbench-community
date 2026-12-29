from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from core.solver_runtime import case_log_status, latest_solver_log, residual_payload


LOG = """Time = 0.1
deltaT = 0.01
Courant Number mean: 0.2 max: 0.4
Solving for Ux, Initial residual = 0.1, Final residual = 0.01, No Iterations 2
ExecutionTime = 1 s  ClockTime = 2 s
Time = 0.2
Solving for Ux, Initial residual = 0.05, Final residual = 0.005, No Iterations 2
End
"""


class SolverRuntimeTests(unittest.TestCase):
    def test_residual_payload_preserves_parser_summary_and_sampling(self) -> None:
        payload = residual_payload(LOG, 10)
        self.assertEqual(2, payload["n_steps"])
        self.assertEqual(0.2, payload["current_time"])
        self.assertEqual(2, payload["returned_steps"])
        self.assertEqual(0.1, payload["timesteps"][0]["residuals"]["Ux"]["initial"])

    def test_case_status_honours_registered_status_and_log_heuristics(self) -> None:
        self.assertEqual("running", case_log_status(LOG))
        self.assertEqual("failed", case_log_status(LOG + "\nFOAM FATAL ERROR"))
        self.assertEqual("done", case_log_status("[ready] solver complete"))
        self.assertEqual("paused", case_log_status(LOG, "paused"))

    def test_latest_solver_log_prefers_the_most_recent_known_log(self) -> None:
        with tempfile.TemporaryDirectory(prefix="prepfoam-runtime-") as raw:
            case = Path(raw)
            old = case / "log.solver.txt"
            new = case / "log.fireFoam"
            old.write_text("old")
            new.write_text("new")
            os.utime(old, (1, 1))
            os.utime(new, (2, 2))
            self.assertEqual(new, latest_solver_log(case))


if __name__ == "__main__":
    unittest.main()