from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.audit_completed_firefoam_run import (
    build_audit,
    combine_solver_segments,
    parse_solver_log,
)


class CompletedFireFoamAuditTests(unittest.TestCase):
    def test_parser_distinguishes_target_and_normal_parallel_end(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            log = Path(temporary) / "log.fireFoam"
            log.write_text(
                "trapFpe: Floating point exception trapping enabled (FOAM_SIGFPE).\n"
                "Courant Number mean: 0.1 max: 0.7\n"
                "Time = 10\n"
                "pyrolysis min/max(T) = 300, 700\n"
                "min/max(T) = 290, 1200\n"
                "limitTemperature x Lower limited 0 (0%) of cells\n"
                "Finalising parallel run\nEnd\n"
            )
            parsed = parse_solver_log(log)
            self.assertEqual(parsed["latest_time_s"], 10.0)
            self.assertEqual(parsed["max_courant"], 0.7)
            self.assertTrue(parsed["finalising_parallel_run"])
            self.assertTrue(parsed["end_marker"])
            self.assertEqual(parsed["fatal_markers"], [])

    def test_g4_requires_all_regions_reconstructed_to_latest_partition_time(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            case = Path(temporary)
            log = case / "log.fireFoam"
            log.write_text("Time = 10\nFinalising parallel run\nEnd\n")
            for root in (case, case / "processor0"):
                time = root / "10"
                (time / "solidRegion").mkdir(parents=True)
                (time / "T").write_text("gas")
                (time / "solidRegion" / "T").write_text("solid")
            with patch(
                "scripts.audit_completed_firefoam_run.active_case_processes",
                return_value=[],
            ):
                audit = build_audit(case, log, 10.0, ["solidRegion"], 1e-6)
            self.assertTrue(audit["g4_runtime_gate"])

            (case / "10" / "solidRegion" / "T").unlink()
            (case / "10" / "solidRegion").rmdir()
            with patch(
                "scripts.audit_completed_firefoam_run.active_case_processes",
                return_value=[],
            ):
                audit = build_audit(case, log, 10.0, ["solidRegion"], 1e-6)
            self.assertFalse(audit["g4_runtime_gate"])

    def test_fatal_marker_refuses_clean_completion(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            case = Path(temporary)
            log = case / "log.fireFoam"
            log.write_text(
                "Time = 10\nFOAM FATAL ERROR: bad field\nFinalising parallel run\nEnd\n"
            )
            for root in (case, case / "processor0"):
                time = root / "10"
                time.mkdir(parents=True)
                (time / "T").write_text("gas")
            with patch(
                "scripts.audit_completed_firefoam_run.active_case_processes",
                return_value=[],
            ):
                audit = build_audit(case, log, 10.0, [], 1e-6)
            self.assertFalse(audit["clean_solver_completion"])
            self.assertFalse(audit["g4_runtime_gate"])

    def test_segmented_stability_uses_persisted_cutoffs_and_final_end_marker(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            original = root / "original.log"
            continuation = root / "continuation.log"
            original.write_text(
                "Courant Number mean: 0.1 max: 0.8\nTime = 300\n"
                "pyrolysis min/max(T) = 300, 800\n"
                "Courant Number mean: 0.1 max: 9.0\nTime = 311\n"
                "pyrolysis min/max(T) = 100, 2000\n"
            )
            continuation.write_text(
                "Courant Number mean: 0.1 max: 0.7\nTime = 450.0004\n"
                "pyrolysis min/max(T) = 600, 900\n"
                "Finalising parallel run\nEnd\n"
            )

            combined, evidence = combine_solver_segments([
                (original, 302.0),
                (continuation, None),
            ])

            self.assertEqual(combined["latest_time_s"], 450.0004)
            self.assertEqual(combined["max_courant"], 0.8)
            self.assertEqual(combined["solid_temperature_min_K"], 300.0)
            self.assertEqual(combined["solid_temperature_max_K"], 900.0)
            self.assertTrue(combined["finalising_parallel_run"])
            self.assertEqual(evidence[0]["cutoff_time_s"], 302.0)
            self.assertIsNone(evidence[1]["cutoff_time_s"])


if __name__ == "__main__":
    unittest.main()
