#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
from datetime import datetime, timezone
from pathlib import Path


TIME = re.compile(r"^Time =\s*([0-9.eE+-]+)\s*$")
COURANT = re.compile(r"Courant Number mean:\s*([0-9.eE+-]+)\s+max:\s*([0-9.eE+-]+)")
GAS_T = re.compile(r"^min/max\(T\) =\s*([0-9.eE+-]+),\s*([0-9.eE+-]+)")
SOLID_T = re.compile(r"^pyrolysis min/max\(T\) =\s*([0-9.eE+-]+),\s*([0-9.eE+-]+)")
LIMITED = re.compile(r"(?:Lower|Upper) limited\s+(\d+)\s+\(")
FATAL_MARKERS = ("FOAM FATAL", "Floating point exception", "Segmentation fault")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def parse_solver_log(path: Path, cutoff_time: float | None = None) -> dict:
    result = {
        "latest_time_s": None,
        "time_step_count": 0,
        "max_courant": None,
        "gas_temperature_min_K": None,
        "gas_temperature_max_K": None,
        "solid_temperature_min_K": None,
        "solid_temperature_max_K": None,
        "temperature_limited_cell_reports_nonzero": 0,
        "finalising_parallel_run": False,
        "end_marker": False,
        "fatal_markers": [],
    }
    current_time = None
    pending_courant = None
    with path.open(errors="replace") as stream:
        for raw_line in stream:
            line = raw_line.strip()
            courant_match = COURANT.search(line)
            if courant_match:
                pending_courant = float(courant_match.group(2))
                continue
            match = TIME.match(line)
            if match:
                current_time = float(match.group(1))
                if cutoff_time is None or current_time <= cutoff_time + 1e-6:
                    result["latest_time_s"] = current_time
                    result["time_step_count"] += 1
                    if pending_courant is not None:
                        current = result["max_courant"]
                        result["max_courant"] = (
                            pending_courant
                            if current is None else max(current, pending_courant)
                        )
                pending_courant = None
                continue
            in_scope = (
                cutoff_time is None
                or current_time is None
                or current_time <= cutoff_time + 1e-6
            )
            if not in_scope:
                continue
            for pattern, minimum_key, maximum_key in (
                (GAS_T, "gas_temperature_min_K", "gas_temperature_max_K"),
                (SOLID_T, "solid_temperature_min_K", "solid_temperature_max_K"),
            ):
                match = pattern.match(line)
                if not match:
                    continue
                minimum, maximum = map(float, match.groups())
                old_minimum = result[minimum_key]
                old_maximum = result[maximum_key]
                result[minimum_key] = minimum if old_minimum is None else min(old_minimum, minimum)
                result[maximum_key] = maximum if old_maximum is None else max(old_maximum, maximum)
                break
            match = LIMITED.search(line)
            if match and int(match.group(1)) > 0:
                result["temperature_limited_cell_reports_nonzero"] += 1
            if "Finalising parallel run" in line:
                result["finalising_parallel_run"] = True
            if line == "End":
                result["end_marker"] = True
            for marker in FATAL_MARKERS:
                startup_notice = (
                    marker == "Floating point exception"
                    and "trapping enabled" in line
                )
                if marker in line and not startup_notice and line not in result["fatal_markers"]:
                    result["fatal_markers"].append(line[:500])
    return result


def combine_solver_segments(segments: list[tuple[Path, float | None]]) -> tuple[dict, list[dict]]:
    if not segments:
        raise ValueError("at least one solver-log segment is required")
    summaries = []
    evidence = []
    previous_cutoff = -math.inf
    for path, cutoff in segments:
        if cutoff is not None:
            if not math.isfinite(cutoff) or cutoff <= previous_cutoff:
                raise ValueError("solver-log segment cutoffs must be finite and increasing")
            previous_cutoff = cutoff
        summary = parse_solver_log(path, cutoff)
        summaries.append(summary)
        evidence.append({
            "path": str(path),
            "sha256": sha256(path),
            "cutoff_time_s": cutoff,
            "summary": summary,
        })
    final = summaries[-1]
    combined = {
        "latest_time_s": final["latest_time_s"],
        "time_step_count": sum(row["time_step_count"] for row in summaries),
        "max_courant": max(
            (row["max_courant"] for row in summaries if row["max_courant"] is not None),
            default=None,
        ),
        "gas_temperature_min_K": min(
            (row["gas_temperature_min_K"] for row in summaries if row["gas_temperature_min_K"] is not None),
            default=None,
        ),
        "gas_temperature_max_K": max(
            (row["gas_temperature_max_K"] for row in summaries if row["gas_temperature_max_K"] is not None),
            default=None,
        ),
        "solid_temperature_min_K": min(
            (row["solid_temperature_min_K"] for row in summaries if row["solid_temperature_min_K"] is not None),
            default=None,
        ),
        "solid_temperature_max_K": max(
            (row["solid_temperature_max_K"] for row in summaries if row["solid_temperature_max_K"] is not None),
            default=None,
        ),
        "temperature_limited_cell_reports_nonzero": sum(
            row["temperature_limited_cell_reports_nonzero"] for row in summaries
        ),
        "finalising_parallel_run": final["finalising_parallel_run"],
        "end_marker": final["end_marker"],
        "fatal_markers": list(dict.fromkeys(
            marker for row in summaries for marker in row["fatal_markers"]
        )),
    }
    return combined, evidence


def numeric_directories(root: Path) -> list[tuple[float, Path]]:
    if not root.is_dir():
        return []
    values = []
    for child in root.iterdir():
        if not child.is_dir():
            continue
        try:
            values.append((float(child.name), child))
        except ValueError:
            pass
    return sorted(values)


def field_names(time_path: Path, region: str | None = None) -> list[str]:
    root = time_path / region if region else time_path
    if not root.is_dir():
        return []
    return sorted(child.name for child in root.iterdir() if child.is_file())


def active_case_processes(case: Path) -> list[dict]:
    processes = []
    for proc in Path("/proc").iterdir():
        if not proc.name.isdigit() or int(proc.name) == os.getpid():
            continue
        try:
            cwd = (proc / "cwd").resolve()
            command = (proc / "cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace")
        except (FileNotFoundError, PermissionError, ProcessLookupError, OSError):
            continue
        if cwd == case and any(name in command for name in ("fireFoam", "reactingFoam", "mpirun", "mpiexec")):
            processes.append({"pid": int(proc.name), "command": command.strip()})
    return sorted(processes, key=lambda row: row["pid"])


def build_audit(
    case: Path,
    log: Path,
    target: float,
    regions: list[str],
    tolerance: float,
    solver_log_segments: list[tuple[Path, float | None]] | None = None,
) -> dict:
    if not log.is_file():
        raise FileNotFoundError(log)
    active = active_case_processes(case)
    if active:
        raise RuntimeError(f"refusing completion audit while solver/MPI processes are active: {active}")
    solver, segment_evidence = combine_solver_segments(
        solver_log_segments or [(log, None)]
    )
    root_times = numeric_directories(case)
    processor_times = numeric_directories(case / "processor0")
    root_latest = root_times[-1] if root_times else None
    processor_latest = processor_times[-1] if processor_times else None
    persisted_latest = processor_latest or root_latest
    region_rows = []
    for region in regions:
        reconstructed = [
            (time_value, path)
            for time_value, path in root_times
            if (path / region).is_dir()
        ]
        decomposed = [
            (time_value, path)
            for time_value, path in processor_times
            if (path / region).is_dir()
        ]
        region_latest = reconstructed[-1] if reconstructed else None
        region_decomposed_latest = decomposed[-1] if decomposed else None
        expected_time = region_decomposed_latest[0] if region_decomposed_latest else None
        complete = bool(
            region_latest
            and expected_time is not None
            and math.isclose(region_latest[0], expected_time, abs_tol=tolerance)
        )
        region_rows.append({
            "region": region,
            "latest_reconstructed_time_s": region_latest[0] if region_latest else None,
            "latest_decomposed_time_s": expected_time,
            "latest_fields": field_names(region_latest[1], region) if region_latest else [],
            "reconstruction_complete": complete,
        })
    target_reached = bool(
        solver["latest_time_s"] is not None
        and solver["latest_time_s"] >= target - tolerance
    )
    gas_reconstruction_complete = bool(
        root_latest
        and persisted_latest
        and math.isclose(root_latest[0], persisted_latest[0], abs_tol=tolerance)
    )
    clean = bool(
        target_reached
        and solver["finalising_parallel_run"]
        and solver["end_marker"]
        and not solver["fatal_markers"]
    )
    reconstruction_complete = gas_reconstruction_complete and all(
        row["reconstruction_complete"] for row in region_rows
    )
    return {
        "schema": "prepfoam-completed-runtime-audit-v1",
        "generated_at": utc_now(),
        "case_path": str(case),
        "solver_log": str(log),
        "solver_log_sha256": sha256(log),
        "solver_log_segments": segment_evidence,
        "target_time_s": target,
        "target_tolerance_s": tolerance,
        "solver": solver,
        "target_reached": target_reached,
        "clean_solver_completion": clean,
        "latest_reconstructed_time_s": root_latest[0] if root_latest else None,
        "latest_decomposed_time_s": processor_latest[0] if processor_latest else None,
        "latest_gas_fields": field_names(root_latest[1]) if root_latest else [],
        "gas_reconstruction_complete": gas_reconstruction_complete,
        "regions": region_rows,
        "reconstruction_complete": reconstruction_complete,
        "g4_runtime_gate": clean and reconstruction_complete,
        "active_case_processes": active,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", type=Path, required=True)
    parser.add_argument("--solver-log", type=Path, required=True)
    parser.add_argument(
        "--solver-log-segment",
        action="append",
        nargs=2,
        metavar=("PATH", "CUTOFF_TIME"),
        help=(
            "Stable log segment and inclusive physical-time cutoff; use 'end' for the "
            "terminal segment so a normal adjustable-step overshoot and End markers are kept."
        ),
    )
    parser.add_argument("--target", type=float, required=True)
    parser.add_argument("--tolerance", type=float, default=1e-6)
    parser.add_argument("--region", action="append", default=[])
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    case = args.case.resolve()
    final_log = args.solver_log.resolve()
    segments = None
    if args.solver_log_segment:
        segments = []
        for raw_path, raw_cutoff in args.solver_log_segment:
            path = Path(raw_path).resolve()
            if not path.is_file() or not path.is_relative_to(case):
                raise RuntimeError(f"solver-log segment is outside the audited case: {path}")
            cutoff = None if raw_cutoff.casefold() in {"end", "none"} else float(raw_cutoff)
            segments.append((path, cutoff))
        if segments[-1][0] != final_log:
            raise RuntimeError("the final solver-log segment must match --solver-log")
    payload = build_audit(
        case,
        final_log,
        args.target,
        args.region,
        args.tolerance,
        segments,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, indent=2) + "\n")
    print(json.dumps(payload, indent=2))
    return 0 if payload["g4_runtime_gate"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
