from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from core import solver_job_views


LOG = """Time = 0.1
Solving for Ux, Initial residual = 0.1, Final residual = 0.01, No Iterations 2
Time = 0.2
Solving for Ux, Initial residual = 0.05, Final residual = 0.005, No Iterations 2
End
"""


class FakeJobs:
    def __init__(self, record):
        self.record = record

    def get(self, job_id):
        return self.record if self.record and self.record.id == job_id else None

    def latest_for_case(self, case, *, kinds=None):
        return self.record

    def all_jobs(self):
        return [self.record] if self.record else []


class SolverJobViewTests(unittest.TestCase):
    def test_job_status_and_log_views_keep_registry_shape(self):
        with tempfile.TemporaryDirectory(prefix="solver-job-view-") as raw:
            log_path = Path(raw) / "log.solver.txt"
            log_path.write_text("short log")
            record = SimpleNamespace(
                id="job-1", status="running", return_code=None,
                error=None, log_path=str(log_path),
            )
            with patch.object(solver_job_views, "jobs", FakeJobs(record)):
                status = solver_job_views.job_status_payload("job-1")
                execution = status.pop("execution")
                self.assertEqual(execution["state"], "running")
                self.assertEqual(execution["log_path"], str(log_path))
                self.assertIsNone(execution["enforced_limits"])
                self.assertEqual(
                    status,
                    {
                        "job_id": "job-1",
                        "status": "running",
                        "return_code": None,
                        "log_tail": "short log",
                        "error": None,
                    },
                )
                self.assertEqual(
                    solver_job_views.job_log_payload("job-1"),
                    {"job_id": "job-1", "log": "short log"},
                )
                self.assertIsNone(solver_job_views.job_log_payload("missing"))

    def test_residual_views_project_case_log_without_route_dependencies(self):
        with tempfile.TemporaryDirectory(prefix="solver-job-view-") as raw:
            case = Path(raw) / "case"
            case.mkdir()
            log_path = case / "log.solver.txt"
            log_path.write_text(LOG)
            record = SimpleNamespace(
                id="job-2", status="done", return_code=0,
                error=None, log_path=str(log_path), started_at=1.0,
                recovered_at=None, extra={"application": "pimpleFoam", "n_procs": 2},
            )
            with patch.object(solver_job_views, "jobs", FakeJobs(record)):
                payload = solver_job_views.job_residual_payload("job-2", 10)
                self.assertEqual(payload["n_steps"], 2)
                self.assertEqual(payload["status"], "done")
                case_payload = solver_job_views.case_residuals_payload(case, 10)
                self.assertEqual(case_payload["job_id"], "job-2")
                self.assertEqual(case_payload["application"], "pimpleFoam")
                self.assertEqual(case_payload["n_procs"], 2)
                self.assertEqual(case_payload["n_steps"], 2)
                self.assertEqual(case_payload["execution"]["return_code"], 0)
                self.assertEqual(case_payload["execution"]["mpi_ranks"], 2)
                self.assertIn("log_tail", case_payload)

    def test_tail_log_reads_only_the_requested_suffix(self):
        with tempfile.TemporaryDirectory(prefix="solver-job-view-") as raw:
            path = Path(raw) / "log.txt"
            path.write_text("0123456789")
            self.assertEqual(solver_job_views.tail_log(path, 4), "6789")
            self.assertEqual(solver_job_views.tail_log(path.with_name("missing"), 4), "")


if __name__ == "__main__":
    unittest.main()
