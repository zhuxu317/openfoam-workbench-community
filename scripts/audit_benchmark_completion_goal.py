#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
import json
import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path

if __package__:
    from . import tool_locations
else:
    import tool_locations


PROJECT_ROOT = Path(__file__).resolve().parents[1]
REPORT_JSON = PROJECT_ROOT / "docs/benchmark-completion-report.json"
REPORT_CSV = PROJECT_ROOT / "docs/benchmark-completion-report.csv"
REPORT_MD = PROJECT_ROOT / "docs/benchmark-completion-report.md"
VIDEO_VERIFICATION = PROJECT_ROOT / "benchmark_runs/20260811-result-media-v1/video-verification.json"
RANK_SCHEDULER = PROJECT_ROOT / "scripts/benchmark_rank_scheduler.py"
VIZ_PYTHON = tool_locations.viz_python()

EXPECTED_LEVELS = {
    "steckler_compartment_fire": "G5",
    "mccaffrey_buoyant_plume": "G5",
    "pmma_solid_pyrolysis": "G5",
    "nist_parallel_panel_flame_spread": "G5",
    "fm_global_rack_storage_suppression": "G3",
    "fm_datacenter_smoke_transport": "G4",
    "iso_9705_room_corner_fire": "G4",
    "lithium_ion_battery_fire": "G3",
}
SCIENTIFIC_INPUT_BLOCKED = {
    "fm_global_rack_storage_suppression",
    "lithium_ion_battery_fire",
}
EXPECTED_RUN_IDS = {
    case_id: (
        "20260811-final-phase"
        if case_id == "mccaffrey_buoyant_plume"
        else "20260811-completion-phase"
    )
    for case_id in EXPECTED_LEVELS
}


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def active_benchmark_processes(project_root: Path) -> list[dict]:
    targets = (
        "fireFoam", "boundedFireFoam", "mpirun", "mpiexec", "foamToVTK",
        "render_openfoam_video.py", "build_result_video.py", "ffmpeg",
    )
    rows = []
    for proc in Path("/proc").iterdir():
        if not proc.name.isdigit() or int(proc.name) == os.getpid():
            continue
        try:
            command = (proc / "cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace")
            cwd = (proc / "cwd").resolve()
        except (FileNotFoundError, PermissionError, ProcessLookupError, OSError):
            continue
        if cwd.is_relative_to(project_root) and any(target in command for target in targets):
            rows.append({"pid": int(proc.name), "cwd": str(cwd), "command": command.strip()})
    return sorted(rows, key=lambda row: row["pid"])


def scheduler_status() -> dict:
    process = subprocess.run(
        [str(VIZ_PYTHON), str(RANK_SCHEDULER), "status"],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
    )
    if process.returncode != 0:
        raise RuntimeError(f"rank scheduler status failed: {process.stderr[-1000:]}")
    return json.loads(process.stdout)


def csv_case_ids(path: Path) -> list[str]:
    with path.open(newline="") as stream:
        return [row["case_id"] for row in csv.DictReader(stream)]


def build_audit(
    report: dict,
    video_verification: dict,
    scheduler: dict,
    active_processes: list[dict],
    csv_ids: list[str],
    markdown: str,
) -> dict:
    checks = []

    def check(name: str, passed: bool, evidence) -> None:
        checks.append({"name": name, "passed": bool(passed), "evidence": evidence})

    cases = {row["case_id"]: row for row in report.get("cases", [])}
    check("exact-eight-case-inventory", set(cases) == set(EXPECTED_LEVELS), sorted(cases))
    for case_id, expected_level in EXPECTED_LEVELS.items():
        row = cases.get(case_id, {})
        check(
            f"{case_id}-highest-level",
            row.get("highest_level") == expected_level,
            row.get("highest_level"),
        )
        check(
            f"{case_id}-validation-boundary",
            row.get("validation") == "Not Assessable",
            row.get("validation"),
        )
        check(
            f"{case_id}-run-provenance",
            row.get("run_id") == EXPECTED_RUN_IDS[case_id],
            row.get("run_id"),
        )
        if int(expected_level[1]) >= 4:
            check(
                f"{case_id}-completed-target",
                row.get("state") == "completed_bounded_target"
                and row.get("target_reached_from_log") is True,
                {
                    "state": row.get("state"),
                    "latest": row.get("latest_solver_time_s"),
                    "target": row.get("target_time_s"),
                },
            )
            check(
                f"{case_id}-simulation-video",
                len(row.get("videos") or []) > 0,
                len(row.get("videos") or []),
            )
    for case_id in SCIENTIFIC_INPUT_BLOCKED:
        row = cases.get(case_id, {})
        check(
            f"{case_id}-scientific-input-stop",
            row.get("state") == "stopped_at_scientific_input_blocker"
            and not row.get("videos")
            and "Not Assessable" in str(row.get("experiment")),
            {
                "state": row.get("state"),
                "experiment": row.get("experiment"),
                "videos": len(row.get("videos") or []),
            },
        )
    counts = report.get("counts") or {}
    discovered_video_count = sum(len(row.get("videos") or []) for row in cases.values())
    check("no-active-benchmark", counts.get("active") == 0, counts.get("active"))
    check("six-cases-at-g4-or-higher", counts.get("G4_or_higher") == 6, counts.get("G4_or_higher"))
    check("four-cases-at-g5", counts.get("G5_or_higher") == 4, counts.get("G5_or_higher"))
    check("seventeen-result-videos", counts.get("videos") == 17, counts.get("videos"))
    check(
        "report-video-count-consistency",
        discovered_video_count == counts.get("videos"),
        discovered_video_count,
    )
    check(
        "video-stream-verification",
        video_verification.get("passed") is True
        and video_verification.get("failed_count") == 0
        and video_verification.get("manifest_count") == counts.get("videos"),
        {
            key: video_verification.get(key)
            for key in ("manifest_count", "passed_count", "failed_count", "passed")
        },
    )
    rank_policy = report.get("rank_policy") or {}
    check(
        "report-rank-limit",
        int(rank_policy.get("limit") or 0) <= 64
        and int(rank_policy.get("limit") or 0) <= int(rank_policy.get("physical_cores") or 0)
        and int(rank_policy.get("completed_interval_peak_ranks") or 0) <= int(rank_policy.get("limit") or 0),
        rank_policy,
    )
    check("report-omp-one", rank_policy.get("omp_num_threads") == 1, rank_policy.get("omp_num_threads"))
    check(
        "scheduler-idle",
        scheduler.get("active_ranks") == 0
        and not scheduler.get("leases"),
        scheduler,
    )
    check("no-openfoam-or-render-process", not active_processes, active_processes)
    check("csv-eight-case-consistency", set(csv_ids) == set(EXPECTED_LEVELS), csv_ids)
    check(
        "markdown-case-consistency",
        all(case_id in markdown for case_id in EXPECTED_LEVELS)
        and "Illustrative Rack/Battery runs are not Benchmark validation." in markdown,
        {"characters": len(markdown)},
    )
    return {
        "schema": "prepfoam-benchmark-completion-goal-audit-v1",
        "generated_at": now(),
        "passed": all(row["passed"] for row in checks),
        "passed_count": sum(row["passed"] for row in checks),
        "failed_count": sum(not row["passed"] for row in checks),
        "checks": checks,
    }


def atomic_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + f".{os.getpid()}.tmp")
    temporary.write_text(json.dumps(payload, indent=2) + "\n")
    temporary.replace(path)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=PROJECT_ROOT / "docs/benchmark-completion-audit.json")
    args = parser.parse_args()
    for path in (REPORT_JSON, REPORT_CSV, REPORT_MD, VIDEO_VERIFICATION):
        if not path.is_file():
            raise FileNotFoundError(path)
    payload = build_audit(
        json.loads(REPORT_JSON.read_text()),
        json.loads(VIDEO_VERIFICATION.read_text()),
        scheduler_status(),
        active_benchmark_processes(PROJECT_ROOT),
        csv_case_ids(REPORT_CSV),
        REPORT_MD.read_text(),
    )
    atomic_json(args.output, payload)
    print(json.dumps(payload, indent=2))
    return 0 if payload["passed"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
