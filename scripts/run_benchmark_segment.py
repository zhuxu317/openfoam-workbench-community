#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

import httpx

from benchmark_rank_scheduler import RankLease


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + f".{os.getpid()}.tmp")
    temporary.write_text(json.dumps(payload, indent=2) + "\n")
    temporary.replace(path)


def append_jsonl(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as stream:
        stream.write(json.dumps(payload, separators=(",", ":")) + "\n")


def case_headers(case: Path) -> dict[str, str]:
    return {"X-PrepFoam-Case-Root": quote(str(case.resolve()), safe="")}


def numeric_times(case: Path) -> list[float]:
    values = []
    for child in case.iterdir():
        if not child.is_dir():
            continue
        try:
            values.append(float(child.name))
        except ValueError:
            pass
    return sorted(values)


def segment_target(request: dict) -> tuple[float | None, float]:
    controls = request.get("control_dict") or {}
    raw_target = controls.get("end_time")
    if raw_target is None:
        return None, 1e-9
    target = float(raw_target)
    delta_t = abs(float(controls.get("delta_t") or 0.0))
    return target, max(1e-9, 1.5 * delta_t)


def segment_reached_target(
    times: list[float], target: float | None, tolerance: float
) -> bool:
    return target is None or bool(times and times[-1] >= target - tolerance)


def case_resources(case: Path) -> dict:
    rss_kib = 0
    read_bytes = 0
    write_bytes = 0
    processes = 0
    omp_num_threads = set()
    for process in Path("/proc").iterdir():
        if not process.name.isdigit():
            continue
        try:
            if (process / "cwd").resolve() != case:
                continue
            status = (process / "status").read_text(errors="replace")
            io = (process / "io").read_text(errors="replace")
            environment = (process / "environ").read_bytes().split(b"\0")
        except (FileNotFoundError, PermissionError, ProcessLookupError, OSError):
            continue
        processes += 1
        for item in environment:
            if item.startswith(b"OMP_NUM_THREADS="):
                omp_num_threads.add(item.split(b"=", 1)[1].decode(errors="replace"))
        for line in status.splitlines():
            if line.startswith("VmRSS:"):
                rss_kib += int(line.split()[1])
        for line in io.splitlines():
            if line.startswith("read_bytes:"):
                read_bytes += int(line.split()[1])
            elif line.startswith("write_bytes:"):
                write_bytes += int(line.split()[1])
    return {
        "processes": processes,
        "rss_kib": rss_kib,
        "read_bytes": read_bytes,
        "write_bytes": write_bytes,
        "omp_num_threads": sorted(omp_num_threads),
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run one auditable PrepFOAM solver segment under the global rank lease"
    )
    parser.add_argument("--case", type=Path, required=True)
    parser.add_argument("--request", type=Path, required=True)
    parser.add_argument("--evidence-prefix", type=Path, required=True)
    parser.add_argument("--ranks", type=int, required=True)
    parser.add_argument("--label", required=True)
    parser.add_argument("--backend", default="http://127.0.0.1:8000")
    parser.add_argument("--poll-seconds", type=float, default=5.0)
    parser.add_argument("--timeout-seconds", type=float, default=86400.0)
    args = parser.parse_args()

    case = args.case.resolve()
    request_path = args.request.resolve()
    prefix = args.evidence_prefix.resolve()
    request = json.loads(request_path.read_text())
    if Path(request.get("case_path", "")).resolve() != case:
        raise ValueError("request case_path does not match --case")
    if int(request.get("n_procs", 1)) != args.ranks:
        raise ValueError("request n_procs does not match --ranks")
    if not (case / "system" / "controlDict").is_file():
        raise ValueError("case is missing system/controlDict")

    events_path = Path(f"{prefix}-events.jsonl")
    response_path = Path(f"{prefix}-response.json")
    events_path.unlink(missing_ok=True)
    started_at = utc_now()
    started = time.monotonic()
    peak = {"rss_kib": 0, "processes": 0, "read_bytes": 0, "write_bytes": 0}
    observed_omp_num_threads = set()
    final = None
    timed_out = False

    with RankLease(args.ranks, args.label, case, wait_seconds=0) as lease:
        headers = case_headers(case)
        with httpx.Client(trust_env=False, timeout=120) as client:
            response = client.post(
                args.backend.rstrip("/") + "/solver/run",
                json=request,
                headers=headers,
            )
            response.raise_for_status()
            job = response.json()
            job_id = job["job_id"]
            while True:
                elapsed = time.monotonic() - started
                status_response = client.get(
                    args.backend.rstrip("/") + f"/solver/status/{job_id}",
                    headers=headers,
                )
                status_response.raise_for_status()
                status = status_response.json()
                residual_response = client.get(
                    args.backend.rstrip("/") + f"/solver/residuals/{job_id}",
                    headers=headers,
                )
                residuals = residual_response.json() if residual_response.is_success else {}
                resources = case_resources(case)
                for key in peak:
                    peak[key] = max(peak[key], int(resources[key]))
                observed_omp_num_threads.update(resources["omp_num_threads"])
                event = {
                    "at": utc_now(),
                    "elapsed_seconds": round(elapsed, 3),
                    "status": status.get("status"),
                    "current_time": residuals.get("current_time"),
                    "n_steps": residuals.get("n_steps"),
                    "resources": resources,
                }
                append_jsonl(events_path, event)
                print(json.dumps(event, separators=(",", ":")), flush=True)
                if status.get("status") in {"done", "failed", "not_found"}:
                    final = status
                    break
                if elapsed > args.timeout_seconds and not timed_out:
                    timed_out = True
                    pause = client.post(
                        args.backend.rstrip("/") + "/solver/pause",
                        json={"case_path": str(case), "mode": "nextWrite"},
                        headers=headers,
                    )
                    pause.raise_for_status()
                    append_jsonl(
                        events_path,
                        {"at": utc_now(), "event": "timeout_pause_requested", "response": pause.json()},
                    )
                time.sleep(args.poll_seconds)

    reconstructed_times = numeric_times(case)
    target_time, target_tolerance = segment_target(request)
    target_reached = segment_reached_target(
        reconstructed_times, target_time, target_tolerance
    )
    process_completed = bool(final and final.get("status") == "done")
    record = {
        "schema": "prepfoam-benchmark-segment-v1",
        "label": args.label,
        "case_path": str(case),
        "request_path": str(request_path),
        "started_at": started_at,
        "ended_at": utc_now(),
        "wall_seconds": round(time.monotonic() - started, 3),
        "ranks": args.ranks,
        "required_omp_num_threads": 1,
        "observed_omp_num_threads": sorted(observed_omp_num_threads),
        "scheduler_lease_id": lease.lease_id,
        "lease_resources": lease.resources,
        "job_status": final,
        "timed_out_and_paused": timed_out,
        "reconstructed_times": reconstructed_times,
        "requested_target_time": target_time,
        "latest_reconstructed_time": (
            reconstructed_times[-1] if reconstructed_times else None
        ),
        "target_tolerance": target_tolerance,
        "process_completed": process_completed,
        "target_reached": target_reached,
        "segment_completed": process_completed and target_reached,
        "peak_case_resources": peak,
        "events": str(events_path),
    }
    write_json(response_path, record)
    print(json.dumps(record, indent=2), flush=True)
    return 0 if process_completed and target_reached else 1


if __name__ == "__main__":
    raise SystemExit(main())
