from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.finalize_pmma_q50_completion import (
    CASE,
    Finalizer,
    continuation_record,
    finalizer_commands,
    validate_solver_completion,
    wait_for_original_process,
)


class PmmaCompletionFinalizerTests(unittest.TestCase):
    def test_dry_run_does_not_touch_live_status_or_log(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            status = Path(temporary) / "status.json"
            log = Path(temporary) / "finalizer.log"
            status.write_text("live status\n")
            log.write_text("live log\n")
            with patch(
                "scripts.finalize_pmma_q50_completion.FINALIZER_STATUS", status
            ), patch(
                "scripts.finalize_pmma_q50_completion.FINALIZER_LOG", log
            ):
                finalizer = Finalizer(dry_run=True)
                finalizer.save()
                finalizer.note("must remain in memory")
                finalizer.stage("example", ["true"])
            self.assertEqual(status.read_text(), "live status\n")
            self.assertEqual(log.read_text(), "live log\n")
            self.assertEqual(finalizer.status["stages"][0]["status"], "dry_run")

    def test_scheduler_record_requires_unique_success_and_resource_invariants(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "scheduler.json"
            path.write_text(json.dumps({"runs": [{
                "label": "wanted",
                "exit_code": 0,
                "ranks": 16,
                "omp_num_threads": 1,
                "workdir": str(CASE),
            }]}))
            record = continuation_record(path, "wanted")
            self.assertEqual(record["exit_code"], 0)
            record["exit_code"] = 124
            path.write_text(json.dumps({"runs": [record]}))
            with self.assertRaisesRegex(RuntimeError, "exit code"):
                continuation_record(path, "wanted")

    def test_resume_requires_completed_reconstruction_and_preserves_failure(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            status = Path(temporary) / "status.json"
            status.write_text(json.dumps({
                "schema": "prepfoam-pmma-q50-finalizer-v1",
                "status": "failed",
                "error": "audit failed",
                "ended_at": "then",
                "stages": [
                    {"name": "reconstruct-gas", "status": "completed", "return_code": 0},
                    {"name": "reconstruct-pmmaRegion", "status": "completed", "return_code": 0},
                    {"name": "audit-g4", "status": "failed", "return_code": 2},
                ],
            }))
            with patch(
                "scripts.finalize_pmma_q50_completion.FINALIZER_STATUS", status
            ):
                finalizer = Finalizer(resume_from="audit-g4")
            self.assertEqual(finalizer.status["status"], "running")
            self.assertNotIn("error", finalizer.status)
            self.assertTrue(finalizer.status["stages"][-1]["superseded_by_resume"])
            self.assertEqual(finalizer.status["resume_attempts"][-1]["from_stage"], "audit-g4")

    def test_compare_resume_requires_vtk_and_skips_all_prior_expensive_stages(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            status = Path(temporary) / "status.json"
            status.write_text(json.dumps({
                "schema": "prepfoam-pmma-q50-finalizer-v1",
                "status": "failed",
                "stages": [
                    {"name": name, "status": "completed", "return_code": 0}
                    for name in (
                        "reconstruct-gas",
                        "reconstruct-pmmaRegion",
                        "audit-g4",
                        "foamToVTK-gas",
                        "foamToVTK-pmmaRegion",
                    )
                ] + [{"name": "compare", "status": "failed", "return_code": 1}],
            }))
            with patch(
                "scripts.finalize_pmma_q50_completion.FINALIZER_STATUS", status
            ):
                finalizer = Finalizer(resume_from="compare")
            self.assertEqual(finalizer.resume_from, "compare")
            self.assertEqual(finalizer.status["resume_attempts"][-1]["from_stage"], "compare")
            self.assertTrue(finalizer.status["stages"][-1]["superseded_by_resume"])

            payload = json.loads(status.read_text())
            payload["stages"] = [
                row for row in payload["stages"] if row["name"] != "foamToVTK-pmmaRegion"
            ]
            status.write_text(json.dumps(payload))
            with patch(
                "scripts.finalize_pmma_q50_completion.FINALIZER_STATUS", status
            ), self.assertRaisesRegex(RuntimeError, "foamToVTK-pmmaRegion"):
                Finalizer(resume_from="compare")

    def test_solver_completion_requires_target_and_clean_parallel_end(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "solver.log"
            path.write_text("Time = 450\nFinalising parallel run\nEnd\n")
            self.assertEqual(validate_solver_completion(path)["latest_time_s"], 450.0)
            path.write_text("Time = 449\nFinalising parallel run\nEnd\n")
            with self.assertRaisesRegex(RuntimeError, "target"):
                validate_solver_completion(path)

    def test_wait_stops_on_original_pid_exit_or_reuse(self) -> None:
        checks = iter([101, 101, None])
        observed = []
        with patch(
            "scripts.finalize_pmma_q50_completion.process_start_ticks",
            side_effect=lambda _pid: next(checks),
        ), patch("scripts.finalize_pmma_q50_completion.time.sleep"):
            wait_for_original_process(12, 101, 0.01, observed.append)
        self.assertEqual(observed, [12, 12])

    def test_comparison_uses_only_persisted_pre_restart_tail_and_new_segment(self) -> None:
        compare = dict(finalizer_commands())["compare"]
        joined = " ".join(compare)
        self.assertIn("log.solver.txt 302.6535", joined)
        self.assertIn("log.solver.continuation-302p6535-to450-v2.txt 450", joined)

    def test_video_verification_runs_after_render_and_before_report(self) -> None:
        names = [name for name, _command in finalizer_commands()]
        self.assertLess(names.index("render"), names.index("verify-videos"))
        self.assertLess(names.index("verify-videos"), names.index("report"))
        self.assertLess(names.index("report"), names.index("completion-audit"))

    def test_g4_audit_uses_persisted_restart_cutoff_and_complete_final_segment(self) -> None:
        from scripts.finalize_pmma_q50_completion import g4_audit_command

        joined = " ".join(g4_audit_command())
        self.assertIn("log.solver.txt 302.6535", joined)
        self.assertIn("continuation-302p6535-to450-v2.txt end", joined)


if __name__ == "__main__":
    unittest.main()
