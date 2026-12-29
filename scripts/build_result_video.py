#!/usr/bin/env python3
from __future__ import annotations

import argparse
import fcntl
import json
import os
import shlex
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "backend"))
from vtk_export import export_vtk

if __package__:
    from . import tool_locations
else:
    import tool_locations

FOAM_BASHRC = str(tool_locations.openfoam_bashrc())
RANK_SCHEDULER = PROJECT_ROOT / "scripts" / "benchmark_rank_scheduler.py"
RENDERER = PROJECT_ROOT / "scripts" / "render_openfoam_video.py"
VIZ_PYTHON = tool_locations.viz_python()


def vtk_export_root(cache_case: Path, region: str) -> Path:
    base = cache_case / ("VTK" if region == "region0" else f"VTK__{region}")
    return base if region == "region0" else base / region


def event(path: Path, phase: str, progress: float, message: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as stream:
        stream.write(json.dumps({
            "at": datetime.now(timezone.utc).isoformat(),
            "phase": phase,
            "progress": progress,
            "message": message,
        }, separators=(",", ":")) + "\n")


def ensure_vtk(args: argparse.Namespace, progress_log: Path) -> None:
    vtk_root = vtk_export_root(args.cache_case, args.region)
    if any(vtk_root.glob("*.vtm.series")) and not args.force_export:
        event(progress_log, "export", 1.0, "reusing existing foamToVTK cache")
        return
    export_base = vtk_root if args.region == "region0" else vtk_root.parent
    ranks = len(list(args.cache_case.glob("processor[0-9]*"))) or 1
    if ranks > 64:
        raise RuntimeError(f"result export needs {ranks} ranks, exceeding the global limit of 64")
    parallel = ranks > 1
    fields = (
        "(T U Qdot CO2 CH4 C3H6 C3H8)"
        if args.region == "region0"
        else "(T rho chemistryQdot PMMA PMMA_INT PMMA_CHAR)"
    )
    region_flag = "" if args.region == "region0" else f"-region {args.region} "
    foam_command = (
        f"source {shlex.quote(FOAM_BASHRC)} >/dev/null 2>&1 && "
        f"OMP_NUM_THREADS=1 "
        f"{'mpirun -np ' + str(ranks) + ' ' if parallel else ''}"
        f"foamToVTK {'-parallel ' if parallel else ''}{region_flag}"
        f"-fields '{fields}'"
    )
    event(
        progress_log,
        "export",
        0.0,
        f"exporting {fields} from {args.region} with {ranks} MPI ranks",
    )
    export_vtk(
        args.cache_case, args.region, export_base.name, scheduler=RANK_SCHEDULER,
        label=f"video-export-{args.case_id}-{args.variant}", ranks=ranks, conversion=foam_command,
        log=args.output_dir / "log.foamToVTK", timeout=args.export_timeout, cwd=PROJECT_ROOT,
    )
    event(progress_log, "export", 1.0, "foamToVTK export complete")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-case", required=True, type=Path)
    parser.add_argument("--source-manifest", required=True, type=Path)
    parser.add_argument("--cache-case", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--media-run-id", required=True)
    parser.add_argument("--case-id", required=True)
    parser.add_argument("--variant", required=True)
    parser.add_argument("--region", default="region0")
    parser.add_argument(
        "--field",
        required=True,
        choices=[
            "T", "U", "Qdot", "CO2", "C3H6", "chemistryQdot", "solidMassLossRate",
            "rho", "PMMA", "PMMA_INT", "PMMA_CHAR",
        ],
    )
    parser.add_argument("--color-min", required=True, type=float)
    parser.add_argument("--color-max", required=True, type=float)
    parser.add_argument("--fps", type=int, default=15)
    parser.add_argument("--snapshot-hold-seconds", type=float, default=0.0)
    parser.add_argument("--width", type=int, default=1920)
    parser.add_argument("--height", type=int, default=1080)
    parser.add_argument("--export-timeout", type=int, default=3600)
    parser.add_argument("--force-export", action="store_true")
    parser.add_argument("--keep-frames", action="store_true")
    args = parser.parse_args()
    args.source_case = args.source_case.resolve()
    args.source_manifest = args.source_manifest.resolve()
    args.cache_case = args.cache_case.resolve()
    args.output_dir = args.output_dir.resolve()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    progress_log = args.output_dir / "progress.jsonl"
    progress_log.unlink(missing_ok=True)
    try:
        ensure_vtk(args, progress_log)
        vtk_root = vtk_export_root(args.cache_case, args.region)
        command = [
            str(VIZ_PYTHON),
            str(RENDERER),
            "--source-case", str(args.source_case),
            "--source-manifest", str(args.source_manifest),
            "--vtk-root", str(vtk_root),
            "--output-dir", str(args.output_dir),
            "--run-id", args.run_id,
            "--media-run-id", args.media_run_id,
            "--case-id", args.case_id,
            "--variant", args.variant,
            "--region", args.region,
            "--field", args.field,
            "--color-min", str(args.color_min),
            "--color-max", str(args.color_max),
            "--fps", str(args.fps),
            "--snapshot-hold-seconds", str(args.snapshot_hold_seconds),
            "--width", str(args.width),
            "--height", str(args.height),
        ]
        if args.keep_frames:
            command.append("--keep-frames")
        environment = os.environ.copy()
        environment.update({
            "OMP_NUM_THREADS": "1",
            "OPENBLAS_NUM_THREADS": "1",
            "MKL_NUM_THREADS": "1",
            "PYVISTA_OFF_SCREEN": "true",
        })
        render_lock = PROJECT_ROOT / "benchmark_runs" / ".video-render.lock"
        render_lock.parent.mkdir(parents=True, exist_ok=True)
        event(progress_log, "render_queue", 0.0, "waiting for the deterministic renderer")
        with render_lock.open("a+") as lock:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
            event(progress_log, "render_queue", 1.0, "deterministic renderer acquired")
            process = subprocess.run(command, cwd=PROJECT_ROOT, env=environment)
            fcntl.flock(lock.fileno(), fcntl.LOCK_UN)
        return process.returncode
    except Exception as error:
        event(progress_log, "failed", 1.0, str(error))
        print(json.dumps({"error": str(error)}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
