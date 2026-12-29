"""Read-only projections for solver job status, logs and residuals.

The FastAPI route keeps HTTP response models and case validation. This module
owns filesystem/job-registry reads so those views can be tested without
importing the route module.
"""
from __future__ import annotations

from pathlib import Path

from core import jobs
from core.compute_queue import job_execution
from core.solver_runtime import case_log_status, latest_solver_log, residual_payload


def tail_log(path: Path, n_bytes: int) -> str:
    if not path.exists():
        return ""
    size = path.stat().st_size
    with path.open("rb") as handle:
        if size > n_bytes:
            handle.seek(size - n_bytes)
        return handle.read().decode("utf-8", errors="replace")


def job_status_payload(job_id: str) -> dict:
    record = jobs.get(job_id)
    if record is None:
        return {"job_id": job_id, "status": "not_found"}
    return {
        "job_id": record.id,
        "status": record.status,
        "execution": job_execution(record),
        "return_code": record.return_code,
        "log_tail": tail_log(Path(record.log_path), 4_000),
        "error": record.error,
    }


def job_log_payload(job_id: str) -> dict | None:
    record = jobs.get(job_id)
    if record is None:
        return None
    return {"job_id": record.id, "log": tail_log(Path(record.log_path), 50_000)}


def job_residual_payload(job_id: str, max_points: int = 2_000) -> dict | None:
    record = jobs.get(job_id)
    if record is None:
        return None
    log_path = Path(record.log_path)
    log_text = log_path.read_text() if log_path.exists() else ""
    return {
        "job_id": record.id,
        "status": record.status,
        **residual_payload(log_text, max_points),
    }


def case_residuals_payload(case: Path, max_points: int = 2_000) -> dict:
    record = jobs.latest_for_case(case, kinds={"solver"})
    registered_log = Path(record.log_path) if record else None
    log_path = (
        registered_log
        if registered_log and registered_log.is_file()
        else latest_solver_log(case)
    )
    if not log_path.exists():
        return {
            "case_path": str(case),
            "job_id": record.id if record else None,
            "status": record.status if record else "no_log",
            "execution": job_execution(record) if record else None,
            "return_code": record.return_code if record else None,
            "error": record.error if record else None,
            "timesteps": [],
            "current_time": 0.0,
            "n_steps": 0,
        }
    log_text = log_path.read_text()
    payload = residual_payload(log_text, max_points)
    return {
        "case_path": str(case),
        "job_id": record.id if record else None,
        "status": case_log_status(log_text, record.status if record else None),
        "execution": job_execution(record) if record else None,
        "return_code": record.return_code if record else None,
        "error": record.error if record else None,
        "started_at": record.started_at if record else None,
        "application": record.extra.get("application") if record else None,
        "n_procs": record.extra.get("n_procs") if record else None,
        "recovered_at": record.recovered_at if record else None,
        **payload,
        "log_tail": log_text[-4_000:],
    }


def all_jobs_payload(case: Path | None = None) -> dict:
    return {"jobs": [
        {key: value for key, value in record.__dict__.items() if key not in {"native_execution", "managed_admission"}}
        for record in jobs.all_jobs() if case is None or Path(record.case_path).resolve() == case
    ]}
