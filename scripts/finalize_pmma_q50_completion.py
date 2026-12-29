#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import shlex
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

if __package__:
    from . import tool_locations
else:
    import tool_locations

try:
    from scripts.audit_completed_firefoam_run import parse_solver_log
except ModuleNotFoundError:
    from audit_completed_firefoam_run import parse_solver_log


PROJECT_ROOT = Path(__file__).resolve().parents[1]
CASE = (
    PROJECT_ROOT
    / "benchmark_runs/20260811-completion-phase/pmma_solid_pyrolysis/q50_450s"
)
CASE_ROOT = CASE.parent
RESULTS = CASE / "results"
FOAM_BASHRC = tool_locations.openfoam_bashrc()
VIZ_PYTHON = tool_locations.viz_python()
RANK_SCHEDULER = PROJECT_ROOT / "scripts/benchmark_rank_scheduler.py"
CONTINUATION_LABEL = "pmma-q50-continuation-302p6535-to450-v2"
CONTINUATION_LOG = RESULTS / "log.solver.continuation-302p6535-to450-v2.txt"
CONTINUATION_MANIFEST = RESULTS / "scheduler-continuation-302p6535-to450-v2.json"
AUDIT = RESULTS / "g4-450s-audit.json"
COMPARISON_PLAN = CASE_ROOT / "results/comparison/comparison-plan.json"
COMPARISON_DIR = CASE_ROOT / "results/comparison"
COMPARISON = COMPARISON_DIR / "comparison.json"
PARENT_MANIFEST = CASE_ROOT / "manifest.json"
VARIANT_MANIFEST = CASE / ".prepfoam/benchmark_input/manifest.json"
VIDEO_PLAN = PROJECT_ROOT / "benchmark_runs/20260811-result-media-v1/completion-render-plan.json"
VIDEO_SUMMARY = PROJECT_ROOT / "benchmark_runs/20260811-result-media-v1/pmma-completion-render-result.json"
VIDEO_VERIFICATION = PROJECT_ROOT / "benchmark_runs/20260811-result-media-v1/video-verification.json"
FINALIZER_LOG = RESULTS / "log.finalize-q50-450-v2.txt"
FINALIZER_STATUS = RESULTS / "finalize-q50-450-v2.json"
TARGET_TIME = 450.0


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def atomic_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + f".{os.getpid()}.tmp")
    temporary.write_text(json.dumps(payload, indent=2) + "\n")
    temporary.replace(path)


def process_start_ticks(pid: int) -> int | None:
    try:
        return int(Path(f"/proc/{pid}/stat").read_text().split()[21])
    except (FileNotFoundError, ProcessLookupError, PermissionError, OSError, IndexError, ValueError):
        return None


def wait_for_original_process(
    pid: int,
    expected_start_ticks: int,
    poll_seconds: float,
    on_wait,
) -> None:
    while True:
        observed = process_start_ticks(pid)
        if observed is None or observed != expected_start_ticks:
            return
        on_wait(pid)
        time.sleep(poll_seconds)


def continuation_record(path: Path, label: str) -> dict:
    payload = json.loads(path.read_text())
    matches = [row for row in payload.get("runs", []) if row.get("label") == label]
    if len(matches) != 1:
        raise RuntimeError(
            f"expected exactly one scheduler record for {label!r}; found {len(matches)}"
        )
    record = matches[0]
    if record.get("exit_code") != 0:
        raise RuntimeError(f"continuation scheduler exit code is {record.get('exit_code')}")
    if int(record.get("ranks") or 0) != 16 or int(record.get("omp_num_threads") or 0) != 1:
        raise RuntimeError("continuation scheduler did not preserve 16 ranks and OMP_NUM_THREADS=1")
    if Path(str(record.get("workdir") or "")).resolve() != CASE:
        raise RuntimeError("continuation scheduler workdir does not match the PMMA q50 case")
    return record


def validate_solver_completion(path: Path) -> dict:
    evidence = parse_solver_log(path)
    if evidence["latest_time_s"] is None or evidence["latest_time_s"] < TARGET_TIME - 1e-6:
        raise RuntimeError(
            f"continuation stopped at {evidence['latest_time_s']}; target is {TARGET_TIME}"
        )
    if not evidence["finalising_parallel_run"] or not evidence["end_marker"]:
        raise RuntimeError("continuation lacks a normal parallel completion marker")
    if evidence["fatal_markers"]:
        raise RuntimeError(f"continuation contains fatal markers: {evidence['fatal_markers']}")
    return evidence


def command_text(command: list[str]) -> str:
    return shlex.join(str(part) for part in command)


class Finalizer:
    def __init__(self, dry_run: bool = False, resume_from: str | None = None):
        self.dry_run = dry_run
        self.resume_from = resume_from
        if resume_from:
            if not FINALIZER_STATUS.is_file():
                raise RuntimeError("cannot resume without an existing finalizer status")
            self.status = json.loads(FINALIZER_STATUS.read_text())
            stages = self.status.get("stages") or []
            prerequisites = {
                "audit-g4": {"reconstruct-gas", "reconstruct-pmmaRegion"},
                "compare": {
                    "reconstruct-gas",
                    "reconstruct-pmmaRegion",
                    "audit-g4",
                    "foamToVTK-gas",
                    "foamToVTK-pmmaRegion",
                },
                "promote": {"compare"},
                "render": {"promote"},
                "verify-videos": {"render"},
                "report": {"verify-videos"},
                "completion-audit": {"report"},
            }
            if resume_from not in prerequisites:
                raise RuntimeError(f"unsupported resume stage: {resume_from}")
            required = prerequisites[resume_from]
            completed = {
                row.get("name") for row in stages
                if row.get("status") == "completed" and row.get("return_code") == 0
            }
            if not required.issubset(completed):
                missing = ", ".join(sorted(required - completed))
                raise RuntimeError(
                    f"cannot resume at {resume_from}; incomplete prerequisite stages: {missing}"
                )
            for row in reversed(stages):
                if row.get("status") == "failed":
                    row["superseded_by_resume"] = True
                    break
            self.status.setdefault("resume_attempts", []).append({
                "resumed_at": now(),
                "from_stage": resume_from,
            })
            self.status.update({"status": "running", "dry_run": False})
            self.status.pop("ended_at", None)
            self.status.pop("error", None)
        else:
            self.status = {
                "schema": "prepfoam-pmma-q50-finalizer-v1",
                "case_path": str(CASE),
                "target_time_s": TARGET_TIME,
                "started_at": now(),
                "dry_run": dry_run,
                "status": "running",
                "stages": [],
            }
        RESULTS.mkdir(parents=True, exist_ok=True)

    def save(self) -> None:
        if self.dry_run:
            return
        atomic_json(FINALIZER_STATUS, self.status)

    def note(self, message: str) -> None:
        if self.dry_run:
            return
        with FINALIZER_LOG.open("a", buffering=1) as stream:
            stream.write(f"[{now()}] {message}\n")

    def stage(self, name: str, command: list[str], timeout: float | None = None) -> None:
        row = {
            "name": name,
            "started_at": now(),
            "command": command,
            "status": "dry_run" if self.dry_run else "running",
        }
        self.status["stages"].append(row)
        self.save()
        self.note(f"{name}: $ {command_text(command)}")
        if self.dry_run:
            row["ended_at"] = now()
            self.save()
            return
        with FINALIZER_LOG.open("a", buffering=1) as stream:
            process = subprocess.run(
                command,
                cwd=PROJECT_ROOT,
                stdout=stream,
                stderr=subprocess.STDOUT,
                text=True,
                timeout=timeout,
                env={
                    **os.environ,
                    "OMP_NUM_THREADS": "1",
                    "OPENBLAS_NUM_THREADS": "1",
                    "MKL_NUM_THREADS": "1",
                    "PYVISTA_OFF_SCREEN": "true",
                },
            )
        row.update({
            "ended_at": now(),
            "return_code": process.returncode,
            "status": "completed" if process.returncode == 0 else "failed",
        })
        self.save()
        if process.returncode != 0:
            raise RuntimeError(f"stage {name!r} failed with return code {process.returncode}")

    def foam_serial(self, name: str, foam_command: str, timeout: float) -> None:
        shell = (
            f"cd {shlex.quote(str(CASE))} || exit 91; "
            f"source {shlex.quote(str(FOAM_BASHRC))} >/dev/null 2>&1 || exit 90; "
            f"exec {foam_command}"
        )
        self.stage(name, ["bash", "-c", shell], timeout=timeout)

    def vtk(self, region: str | None, fields: str) -> None:
        suffix = region or "gas"
        output_name = "VTK" if region is None else f"VTK__{region}"
        region_flag = "" if region is None else f" -region {shlex.quote(region)}"
        shell = (
            f"cd {shlex.quote(str(CASE))} || exit 91; "
            f"source {shlex.quote(str(FOAM_BASHRC))} >/dev/null 2>&1 || exit 90; "
            "export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1; "
            f"exec mpirun -np 16 foamToVTK -parallel{region_flag} "
            f"-fields {shlex.quote(fields)} -name {shlex.quote(output_name)} -overwrite"
        )
        log = RESULTS / f"log.foamToVTK.{suffix}.completion.txt"
        manifest = RESULTS / f"scheduler-vtk-{suffix}-completion.json"
        command = [
            str(VIZ_PYTHON), str(RANK_SCHEDULER), "run",
            "--ranks", "16",
            "--label", f"pmma-q50-vtk-{suffix}-completion",
            "--workdir", str(CASE),
            "--log", str(log),
            "--manifest", str(manifest),
            "--wait", "3600",
            "--timeout", "7200",
            "--", "bash", "-c", shell,
        ]
        self.stage(f"foamToVTK-{suffix}", command, timeout=10800)


def finalizer_commands() -> list[tuple[str, list[str]]]:
    compare = [
        str(VIZ_PYTHON), str(PROJECT_ROOT / "scripts/compare_completion_fire_cases.py"),
        "--case", "pmma_solid_pyrolysis",
        "--source-case", str(CASE),
        "--plan", str(COMPARISON_PLAN),
        "--vtk-solid", str(CASE / "VTK__pmmaRegion/pmmaRegion"),
        "--solver-log-segment", str(CASE / "log.solver.txt"), "302.6535",
        "--solver-log-segment", str(CONTINUATION_LOG), "450",
        "--output-dir", str(COMPARISON_DIR),
    ]
    promote = [
        sys.executable, str(PROJECT_ROOT / "scripts/promote_completed_benchmark.py"),
        "--parent", str(PARENT_MANIFEST),
        "--variant", "q50_450s",
        "--audit", str(AUDIT),
        "--comparison", str(COMPARISON),
        "--variant-manifest", str(VARIANT_MANIFEST),
    ]
    render = [
        str(VIZ_PYTHON), str(PROJECT_ROOT / "scripts/run_completion_video_plan.py"),
        "--plan", str(VIDEO_PLAN),
        "--case-id", "pmma_solid_pyrolysis",
        "--summary", str(VIDEO_SUMMARY),
    ]
    verify_videos = [
        str(VIZ_PYTHON), str(PROJECT_ROOT / "scripts/verify_benchmark_videos.py"),
        "--media-root", str(VIDEO_PLAN.parent),
        "--output", str(VIDEO_VERIFICATION),
    ]
    report = [
        str(VIZ_PYTHON), str(PROJECT_ROOT / "scripts/generate_benchmark_completion_report.py"),
    ]
    completion_audit = [
        str(VIZ_PYTHON), str(PROJECT_ROOT / "scripts/audit_benchmark_completion_goal.py"),
        "--output", str(PROJECT_ROOT / "docs/benchmark-completion-audit.json"),
    ]
    return [
        ("compare", compare),
        ("promote", promote),
        ("render", render),
        ("verify-videos", verify_videos),
        ("report", report),
        ("completion-audit", completion_audit),
    ]


def g4_audit_command() -> list[str]:
    return [
        sys.executable, str(PROJECT_ROOT / "scripts/audit_completed_firefoam_run.py"),
        "--case", str(CASE),
        "--solver-log", str(CONTINUATION_LOG),
        "--solver-log-segment", str(CASE / "log.solver.txt"), "302.6535",
        "--solver-log-segment", str(CONTINUATION_LOG), "end",
        "--target", "450",
        "--region", "pmmaRegion",
        "--output", str(AUDIT),
    ]


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Wait for and evidence-gate the unique PMMA q50 continuation, then finalize it."
    )
    parser.add_argument("--wait-pid", type=int)
    parser.add_argument("--wait-start-ticks", type=int)
    parser.add_argument("--poll-seconds", type=float, default=30.0)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--resume-after-reconstruction",
        action="store_true",
        help="Resume a failed evidence chain at audit-g4 without rerunning solver/reconstruction.",
    )
    parser.add_argument(
        "--resume-from",
        choices=("audit-g4", "compare", "promote", "render", "verify-videos", "report", "completion-audit"),
        help="Resume at an exact completed-chain checkpoint without rerunning earlier stages.",
    )
    args = parser.parse_args()
    resume_from = args.resume_from or (
        "audit-g4" if args.resume_after_reconstruction else None
    )
    if not args.dry_run and not resume_from:
        if args.wait_pid is None or args.wait_start_ticks is None:
            parser.error("--wait-pid and --wait-start-ticks are required for a fresh finalizer")
    finalizer = Finalizer(args.dry_run, resume_from)
    if not args.dry_run and not resume_from:
        FINALIZER_LOG.unlink(missing_ok=True)
    if resume_from:
        finalizer.note(
            f"resuming evidence chain at {resume_from}; prior successful stages are not rerun"
        )
    else:
        finalizer.note(
            f"waiting for original scheduler pid={args.wait_pid} start_ticks={args.wait_start_ticks}"
        )
    finalizer.save()
    try:
        if not args.dry_run:
            if not resume_from:
                initial_ticks = process_start_ticks(args.wait_pid)
                if initial_ticks != args.wait_start_ticks:
                    raise RuntimeError(
                        f"wait PID identity mismatch before monitoring: expected "
                        f"{args.wait_start_ticks}, observed {initial_ticks}"
                    )

                def waiting(pid: int) -> None:
                    finalizer.status["waiting_for_pid"] = pid
                    finalizer.status["last_wait_check_at"] = now()
                    finalizer.save()

                wait_for_original_process(
                    args.wait_pid, args.wait_start_ticks, args.poll_seconds, waiting
                )
                finalizer.status.pop("waiting_for_pid", None)
                finalizer.status["wait_completed_at"] = now()
                finalizer.save()
            record = continuation_record(CONTINUATION_MANIFEST, CONTINUATION_LABEL)
            evidence = validate_solver_completion(CONTINUATION_LOG)
            finalizer.status["continuation_scheduler_record"] = record
            finalizer.status["solver_completion"] = evidence
            finalizer.save()

        if not resume_from:
            finalizer.foam_serial("reconstruct-gas", "reconstructPar -newTimes", 7200)
            finalizer.foam_serial(
                "reconstruct-pmmaRegion",
                "reconstructPar -region pmmaRegion -time '302.6535:'",
                7200,
            )
        if resume_from in (None, "audit-g4"):
            finalizer.stage("audit-g4", g4_audit_command(), timeout=300)
            finalizer.vtk(None, "(T U Qdot CH4)")
            finalizer.vtk(
                "pmmaRegion", "(T rho chemistryQdot PMMA PMMA_INT PMMA_CHAR)"
            )
        downstream = finalizer_commands()
        if resume_from and resume_from != "audit-g4":
            start = [name for name, _command in downstream].index(resume_from)
            downstream = downstream[start:]
        for name, command in downstream:
            timeout = 14400 if name == "render" else 3600
            finalizer.stage(name, command, timeout=timeout)
        finalizer.status.update({"status": "completed", "ended_at": now()})
        finalizer.save()
        finalizer.note("all PMMA completion stages finished")
        if args.dry_run:
            print(json.dumps(finalizer.status, indent=2))
        return 0
    except Exception as error:
        finalizer.status.update({
            "status": "failed",
            "ended_at": now(),
            "error": f"{type(error).__name__}: {error}",
        })
        finalizer.save()
        finalizer.note(finalizer.status["error"])
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
