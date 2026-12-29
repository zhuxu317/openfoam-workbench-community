#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

import psutil


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + f".{os.getpid()}.tmp")
    temporary.write_text(json.dumps(payload, indent=2) + "\n")
    temporary.replace(path)


def vm_hwm_kib(pid: int) -> int:
    try:
        lines = Path(f"/proc/{pid}/status").read_text().splitlines()
    except (FileNotFoundError, PermissionError, OSError):
        return 0
    for line in lines:
        if line.startswith("VmHWM:"):
            return int(line.split()[1])
    return 0


def omp_num_threads(pid: int) -> str | None:
    try:
        values = Path(f"/proc/{pid}/environ").read_bytes().split(b"\0")
    except (FileNotFoundError, PermissionError, OSError):
        return None
    for value in values:
        if value.startswith(b"OMP_NUM_THREADS="):
            return value.split(b"=", 1)[1].decode(errors="replace")
    return None


def process_tree_snapshot(root_pid: int) -> dict | None:
    try:
        root = psutil.Process(root_pid)
        processes = [root, *root.children(recursive=True)]
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        return None
    rss = read_bytes = write_bytes = 0
    hwm = 0
    omp = set()
    pids = []
    for process in processes:
        try:
            pid = process.pid
            pids.append(pid)
            rss += process.memory_info().rss
            io = process.io_counters()
            read_bytes += io.read_bytes
            write_bytes += io.write_bytes
            hwm += vm_hwm_kib(pid)
            value = omp_num_threads(pid)
            if value is not None:
                omp.add(value)
        except (psutil.NoSuchProcess, psutil.AccessDenied, OSError):
            continue
    return {
        "sampled_at": utc_now(),
        "process_count": len(pids),
        "pids": sorted(pids),
        "rss_kib": rss // 1024,
        "sum_process_vm_hwm_kib_upper_bound": hwm,
        "read_bytes": read_bytes,
        "write_bytes": write_bytes,
        "omp_num_threads": sorted(omp),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pid", type=int, required=True)
    parser.add_argument("--ranks", type=int, required=True)
    parser.add_argument("--label", required=True)
    parser.add_argument("--workdir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--poll", type=float, default=1.0)
    parser.add_argument("--checkpoint", type=float, default=30.0)
    parser.add_argument("--process-started-at")
    args = parser.parse_args()
    workdir = args.workdir.resolve()
    try:
        actual_cwd = Path(f"/proc/{args.pid}/cwd").resolve()
    except OSError as error:
        raise RuntimeError(f"process {args.pid} is unavailable") from error
    if actual_cwd != workdir:
        raise ValueError(f"pid {args.pid} cwd {actual_cwd} does not match {workdir}")
    coverage_started_at = utc_now()
    started = time.monotonic()
    last_checkpoint = -args.checkpoint
    peak = {
        "max_rss_kib": 0,
        "max_process_count": 0,
        "max_sum_process_vm_hwm_kib_upper_bound": 0,
        "max_read_bytes": 0,
        "max_write_bytes": 0,
    }
    omp = set()
    sample_count = 0
    last_sample = None
    payload = {
        "schema": "prepfoam-external-process-resource-monitor-v1",
        "status": "active",
        "label": args.label,
        "root_pid": args.pid,
        "ranks": args.ranks,
        "workdir": str(workdir),
        "process_started_at": args.process_started_at,
        "coverage_started_at": coverage_started_at,
        "partial_lifetime_coverage": True,
        "elapsed_coverage_seconds": 0.0,
        "sample_count": 0,
        "observed_omp_num_threads": [],
        "last_sample": None,
        **peak,
    }
    while True:
        sample = process_tree_snapshot(args.pid)
        if sample is None:
            break
        last_sample = sample
        sample_count += 1
        peak["max_rss_kib"] = max(peak["max_rss_kib"], sample["rss_kib"])
        peak["max_process_count"] = max(peak["max_process_count"], sample["process_count"])
        peak["max_sum_process_vm_hwm_kib_upper_bound"] = max(
            peak["max_sum_process_vm_hwm_kib_upper_bound"],
            sample["sum_process_vm_hwm_kib_upper_bound"],
        )
        peak["max_read_bytes"] = max(peak["max_read_bytes"], sample["read_bytes"])
        peak["max_write_bytes"] = max(peak["max_write_bytes"], sample["write_bytes"])
        omp.update(sample["omp_num_threads"])
        elapsed = time.monotonic() - started
        payload = {
            "schema": "prepfoam-external-process-resource-monitor-v1",
            "status": "active",
            "label": args.label,
            "root_pid": args.pid,
            "ranks": args.ranks,
            "workdir": str(workdir),
            "process_started_at": args.process_started_at,
            "coverage_started_at": coverage_started_at,
            "partial_lifetime_coverage": True,
            "elapsed_coverage_seconds": round(elapsed, 3),
            "sample_count": sample_count,
            "observed_omp_num_threads": sorted(omp),
            "last_sample": last_sample,
            **peak,
        }
        if elapsed - last_checkpoint >= args.checkpoint:
            write_json(args.output, payload)
            last_checkpoint = elapsed
        time.sleep(args.poll)
    ended_at = utc_now()
    payload.update({
        "status": "process_exit_observed",
        "ended_at": ended_at,
        "elapsed_coverage_seconds": round(time.monotonic() - started, 3),
        "exit_code": None,
        "note": "The adopted MPI process was not a child, so its exit code is unknowable; solver completion must be established from its log and reconstructed fields.",
    })
    write_json(args.output, payload)
    print(json.dumps(payload, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
