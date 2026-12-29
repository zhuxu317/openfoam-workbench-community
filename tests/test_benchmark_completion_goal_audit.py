from __future__ import annotations

import unittest

from scripts.audit_benchmark_completion_goal import (
    EXPECTED_LEVELS,
    EXPECTED_RUN_IDS,
    SCIENTIFIC_INPUT_BLOCKED,
    build_audit,
)


class BenchmarkCompletionGoalAuditTests(unittest.TestCase):
    def passing_inputs(self):
        cases = []
        video_counts = {
            "steckler_compartment_fire": 3,
            "mccaffrey_buoyant_plume": 2,
            "pmma_solid_pyrolysis": 3,
            "nist_parallel_panel_flame_spread": 3,
            "fm_global_rack_storage_suppression": 0,
            "fm_datacenter_smoke_transport": 3,
            "iso_9705_room_corner_fire": 3,
            "lithium_ion_battery_fire": 0,
        }
        for case_id, level in EXPECTED_LEVELS.items():
            blocked = case_id in SCIENTIFIC_INPUT_BLOCKED
            cases.append({
                "run_id": EXPECTED_RUN_IDS[case_id],
                "case_id": case_id,
                "highest_level": level,
                "validation": "Not Assessable",
                "state": (
                    "stopped_at_scientific_input_blocker"
                    if blocked else "completed_bounded_target"
                ),
                "target_reached_from_log": not blocked,
                "latest_solver_time_s": 10.0,
                "target_time_s": None if blocked else 10.0,
                "experiment": "Not Assessable" if blocked else "G5 mapping",
                "videos": [
                    {"video": f"result-{index}.mp4"}
                    for index in range(video_counts[case_id])
                ],
            })
        report = {
            "cases": cases,
            "counts": {"active": 0, "G4_or_higher": 6, "G5_or_higher": 4, "videos": 17},
            "rank_policy": {
                "limit": 64, "physical_cores": 64,
                "completed_interval_peak_ranks": 64, "omp_num_threads": 1,
            },
        }
        videos = {"passed": True, "failed_count": 0, "manifest_count": 17, "passed_count": 17}
        scheduler = {"active_ranks": 0, "leases": [], "external_mpi_launchers": []}
        csv_ids = list(EXPECTED_LEVELS)
        markdown = "\n".join(EXPECTED_LEVELS) + "\nIllustrative Rack/Battery runs are not Benchmark validation."
        return report, videos, scheduler, csv_ids, markdown

    def test_complete_evidence_passes(self) -> None:
        report, videos, scheduler, csv_ids, markdown = self.passing_inputs()
        audit = build_audit(report, videos, scheduler, [], csv_ids, markdown)
        self.assertTrue(audit["passed"])
        self.assertEqual(audit["failed_count"], 0)

    def test_active_rank_or_promoted_battery_is_rejected(self) -> None:
        report, videos, scheduler, csv_ids, markdown = self.passing_inputs()
        scheduler["active_ranks"] = 8
        scheduler["leases"] = [{"ranks": 8}]
        battery = next(
            row for row in report["cases"] if row["case_id"] == "lithium_ion_battery_fire"
        )
        battery["highest_level"] = "G4"
        audit = build_audit(report, videos, scheduler, [], csv_ids, markdown)
        self.assertFalse(audit["passed"])
        failed = {row["name"] for row in audit["checks"] if not row["passed"]}
        self.assertIn("scheduler-idle", failed)
        self.assertIn("lithium_ion_battery_fire-highest-level", failed)


if __name__ == "__main__":
    unittest.main()
