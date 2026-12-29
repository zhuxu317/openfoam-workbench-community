from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.benchmark_rank_scheduler import RankLease, locked_state, rank_limit


class RankSchedulerTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.environment = patch.dict(os.environ, {
            "PREPFOAM_RANK_STATE": self.temporary.name,
            "PREPFOAM_PHYSICAL_CORES": "8",
            "PREPFOAM_RANK_LIMIT": "6",
        })
        self.environment.start()
        self.external_mpi = patch(
            "scripts.benchmark_rank_scheduler.external_mpi_processes",
            return_value=[],
        )
        self.external_mpi.start()

    def tearDown(self):
        self.external_mpi.stop()
        self.environment.stop()
        self.temporary.cleanup()

    def test_global_limit_is_minimum_of_configured_and_physical(self):
        self.assertEqual(rank_limit(), 6)

    def test_multiple_leases_share_one_global_capacity(self):
        first = RankLease(4, "first", Path.cwd()).acquire()
        second = RankLease(2, "second", Path.cwd()).acquire()
        with self.assertRaises(TimeoutError):
            RankLease(1, "overflow", Path.cwd()).acquire()
        with locked_state() as (_, state):
            self.assertEqual(sum(row["ranks"] for row in state["leases"]), 6)
        second.release()
        first.release()
        with locked_state() as (_, state):
            self.assertEqual(state["leases"], [])

    def test_context_manager_releases_after_failure(self):
        with self.assertRaisesRegex(RuntimeError, "deliberate"):
            with RankLease(3, "failure", Path.cwd()):
                raise RuntimeError("deliberate")
        state = json.loads((Path(self.temporary.name) / "state.json").read_text())
        self.assertEqual(state["leases"], [])
        self.assertEqual(state["events"][-1]["event"], "failed")

    def test_invalid_rank_request_is_rejected(self):
        with self.assertRaises(ValueError):
            RankLease(7, "too-large", Path.cwd()).acquire()

    def test_adoption_counts_external_pid_alongside_an_existing_lease(self):
        tracked = RankLease(2, "tracked", Path.cwd()).acquire()
        processes = [
            {"pid": 456, "ppid": 1, "command": "mpirun", "args": "mpirun -np 2 solver"},
            {"pid": 789, "ppid": 1, "command": "mpirun", "args": "mpirun -np 2 solver"},
        ]

        def matches(process, lease):
            return int(lease["ranks"]) == 2 and (
                process["pid"] == 456 or lease.get("label") == "tracked"
            )

        with patch(
            "scripts.benchmark_rank_scheduler.external_mpi_processes",
            return_value=processes,
        ), patch(
            "scripts.benchmark_rank_scheduler.external_process_matches_lease",
            side_effect=matches,
        ), patch("scripts.benchmark_rank_scheduler.new_process_guard", return_value={}):
            adopted = RankLease(
                2,
                "adopted",
                Path.cwd(),
                adopt_external_pid=456,
            ).acquire()
        with locked_state() as (_, state):
            self.assertEqual(sum(row["ranks"] for row in state["leases"]), 4)
            self.assertEqual(state["leases"][-1]["adopted_external_pid"], 456)
        adopted.release()
        tracked.release()

    @patch("scripts.benchmark_rank_scheduler.external_mpi_processes")
    def test_untracked_external_mpi_is_rejected_before_first_lease(self, external):
        external.return_value = [{
            "pid": 456,
            "ppid": 1,
            "command": "mpirun",
            "args": "mpirun -np 32 unrelatedSolver",
        }]
        with self.assertRaisesRegex(RuntimeError, "untracked MPI"):
            RankLease(1, "must-not-oversubscribe", Path.cwd()).acquire()
        with locked_state() as (_, state):
            self.assertEqual(state["leases"], [])


if __name__ == "__main__":
    unittest.main()
