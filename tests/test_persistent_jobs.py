from __future__ import annotations

import sqlite3
import subprocess
import tempfile
import unittest
from pathlib import Path

from backend.core import jobs
from backend.core.jobs import JobRegistry


class PersistentJobRegistryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_directory.name)
        self.case = self.root / "case"
        self.case.mkdir()
        self.log = self.case / "log.solver.txt"
        self.log.write_text("")
        self.db = self.root / "jobs.sqlite3"
        self.processes: list[subprocess.Popen] = []

    def tearDown(self) -> None:
        for process in self.processes:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=5)
        self.temporary_directory.cleanup()

    def test_finished_job_survives_registry_recreation(self) -> None:
        first_registry = JobRegistry(self.db)
        created = first_registry.new(
            str(self.case), str(self.log), kind="solver", application="fireFoam"
        )
        first_registry.finish(created.id, 0)

        recovered = JobRegistry(self.db).get(created.id)

        self.assertIsNotNone(recovered)
        self.assertEqual(recovered.status, "done")
        self.assertEqual(recovered.return_code, 0)
        self.assertEqual(recovered.extra["application"], "fireFoam")

    def test_runtime_result_metadata_survives_registry_recreation(self) -> None:
        registry = JobRegistry(self.db)
        created = registry.new(str(self.case), str(self.log), kind="mesh", stage="queued")

        registry.update_extra(
            created.id,
            stage="done",
            result={"case_path": str(self.case), "tets": 168425},
        )
        registry.finish(created.id, 0)
        recovered = JobRegistry(self.db).get(created.id)

        self.assertEqual(recovered.status, "done")
        self.assertEqual(recovered.extra["stage"], "done")
        self.assertEqual(recovered.extra["result"]["tets"], 168425)

    def test_latest_solver_job_for_case_ignores_newer_prepare_job(self) -> None:
        registry = JobRegistry(self.db)
        solver = registry.new(
            str(self.case), str(self.log), kind="solver", application="fireFoam"
        )
        registry.finish(solver.id, 0)
        prepare = registry.new(
            str(self.case), str(self.case / "log.prepareValidate.txt"),
            kind="prepare_validate", application="fireFoam",
        )
        registry.finish(prepare.id, 0)

        recovered = registry.latest_for_case(self.case, kinds={"solver"})

        self.assertIsNotNone(recovered)
        self.assertEqual(solver.id, recovered.id)

    def test_running_case_process_is_adopted_after_owner_restart(self) -> None:
        first_registry = JobRegistry(self.db)
        created = first_registry.new(
            str(self.case),
            str(self.log),
            kind="solver",
            application="fireFoam",
            n_procs=4,
        )
        process = subprocess.Popen(
            ["bash", "-c", "exec -a fireFoam sleep 30"], cwd=self.case,
        )
        self.processes.append(process)
        self._replace_owner_with_dead_process(created.id)

        recovered = JobRegistry(self.db).get(created.id)

        self.assertIsNotNone(recovered)
        self.assertEqual(recovered.status, "running")
        self.assertEqual(recovered.process_pid, process.pid)
        self.assertEqual(recovered.process_cwd, str(self.case.resolve()))
        self.assertEqual(recovered.mpi_ranks, 4)
        self.assertIsNotNone(recovered.recovered_at)

    def test_attached_mpi_metadata_survives_registry_recreation(self) -> None:
        first_registry = JobRegistry(self.db)
        created = first_registry.new(
            str(self.case), str(self.log), kind="solver", application="fireFoam"
        )
        process = subprocess.Popen(
            ["bash", "-c", "exec -a fireFoam sleep 30"], cwd=self.case,
        )
        self.processes.append(process)
        first_registry.attach_process(
            created.id,
            process.pid,
            cwd=self.case,
            command="mpirun -np 12 fireFoam -parallel -case .",
            mpi_ranks=12,
        )
        self._replace_owner_with_dead_process(created.id)

        recovered = JobRegistry(self.db).get(created.id)

        self.assertEqual(recovered.process_pid, process.pid)
        self.assertEqual(recovered.mpi_ranks, 12)
        self.assertIn("fireFoam", recovered.process_command)
        self.assertIsNotNone(recovered.recovered_at)

    def test_thread_bound_process_is_attached_by_shell_hook(self) -> None:
        registry = JobRegistry(self.db)
        created = registry.new(
            str(self.case), str(self.log), kind="solver", application="fireFoam"
        )
        process = subprocess.Popen(
            ["bash", "-c", "exec -a fireFoam sleep 30"], cwd=self.case,
        )
        self.processes.append(process)

        original_registry = jobs._REGISTRY
        try:
            jobs._REGISTRY = registry
            jobs.bind_current(created.id)
            attached = jobs.attach_current_process(
                process.pid,
                cwd=self.case,
                command="mpirun -np 6 fireFoam -parallel -case .",
            )
        finally:
            jobs.unbind_current()
            jobs._REGISTRY = original_registry

        self.assertIsNotNone(attached)
        self.assertEqual(attached.process_pid, process.pid)
        self.assertEqual(attached.mpi_ranks, 6)

    def test_missing_owner_and_process_marks_job_failed(self) -> None:
        registry = JobRegistry(self.db)
        created = registry.new(
            str(self.case), str(self.log), kind="solver", application="fireFoam"
        )
        self._replace_owner_with_dead_process(created.id)

        recovered = JobRegistry(self.db).get(created.id)

        self.assertEqual(recovered.status, "failed")
        self.assertIn("no matching OpenFOAM process", recovered.error)

    def test_successful_or_failed_log_is_reconciled(self) -> None:
        registry = JobRegistry(self.db)
        completed = registry.new(str(self.case), str(self.log), kind="solver")
        self._replace_owner_with_dead_process(completed.id)
        self.log.write_text(
            "Time = 1\nEnd\n\nFinalising parallel run\n"
            "[ready] solver completed and parallel results reconstructed\n"
        )
        self.assertEqual(JobRegistry(self.db).get(completed.id).status, "done")

        failed_log = self.case / "log.failed.txt"
        failed_log.write_text("FOAM FATAL ERROR\n")
        failed = registry.new(str(self.case), str(failed_log), kind="solver")
        self._replace_owner_with_dead_process(failed.id)
        failed_record = JobRegistry(self.db).get(failed.id)
        self.assertEqual(failed_record.status, "failed")
        self.assertIn("inspect the job log", failed_record.error)

    def test_solver_end_without_ready_requires_postprocess_recovery(self) -> None:
        registry = JobRegistry(self.db)
        interrupted = registry.new(
            str(self.case), str(self.log), kind="solver", n_procs=8
        )
        self._replace_owner_with_dead_process(interrupted.id)
        self.log.write_text("Time = 41\nEnd\n\nFinalising parallel run\n")

        recovered = JobRegistry(self.db).get(interrupted.id)

        self.assertEqual(recovered.status, "failed")
        self.assertIn("did not complete reconstruction", recovered.error)
        self.assertIn("parallel-results recovery", recovered.error)

    def test_serial_solver_end_after_owner_restart_is_complete(self) -> None:
        registry = JobRegistry(self.db)
        interrupted = registry.new(
            str(self.case), str(self.log), kind="solver", n_procs=1
        )
        self._replace_owner_with_dead_process(interrupted.id)
        self.log.write_text("Time = 5\nEnd\n")

        recovered = JobRegistry(self.db).get(interrupted.id)

        self.assertEqual("done", recovered.status)
        self.assertEqual(0, recovered.return_code)

    def _replace_owner_with_dead_process(self, job_id: str) -> None:
        with sqlite3.connect(self.db) as connection:
            connection.execute(
                "UPDATE jobs SET owner_pid = ?, owner_start_ticks = ? WHERE id = ?",
                (2_000_000_000, 1, job_id),
            )


if __name__ == "__main__":
    unittest.main()
