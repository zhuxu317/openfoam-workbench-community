"""Wait for a solver process, then run reconstruction and result export.

This is intentionally outside the FastAPI in-memory job registry. If the
backend reloads while a long OpenFOAM process keeps running, this watcher can
still finish the overnight post-processing chain.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

if __package__:
    from . import tool_locations
else:
    import tool_locations


FOAM_BASHRC = str(tool_locations.openfoam_bashrc())
PROJECT_ROOT = Path(__file__).resolve().parents[1]
VIZ_PYTHON = tool_locations.viz_python()
EXTRACT_FLAME_SCRIPT = PROJECT_ROOT / "scripts" / "extract_flame.py"
RENDER_VIDEO_SCRIPT = PROJECT_ROOT / "scripts" / "render_ignition_video.py"
RESULT_SURFACE_SCRIPT = PROJECT_ROOT / "scripts" / "cache_result_surfaces.py"


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def _run(log, cmd: list[str], cwd: Path | None = None, timeout: int | None = None) -> None:
    log.write(f"\n[watcher] $ {' '.join(cmd)}\n")
    log.flush()
    proc = subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        stdout=log,
        stderr=subprocess.STDOUT,
        text=True,
        timeout=timeout,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"command failed rc={proc.returncode}: {' '.join(cmd)}")


def _run_foam(log, case: Path, command: str, timeout: int | None = None) -> None:
    full = f"cd '{case}' && source {FOAM_BASHRC} >/dev/null 2>&1 && {command}"
    _run(log, ["bash", "-c", full], timeout=timeout)


def _solid_regions(case: Path) -> list[str]:
    constant = case / "constant"
    return sorted(
        child.name
        for child in constant.iterdir()
        if child.is_dir() and (child / "polyMesh" / "points").is_file()
    )


def _solver_completed(log_path: Path) -> bool:
    if not log_path.is_file():
        return False
    text = log_path.read_text(errors="replace")
    return "Finalising parallel run" in text and "FOAM FATAL" not in text


def _wait_for_ready(log, solver_log: Path, marker: str, poll_seconds: int) -> None:
    while True:
        text = solver_log.read_text(errors="replace") if solver_log.is_file() else ""
        if marker in text:
            return
        if "[error]" in text or "FOAM FATAL" in text:
            raise RuntimeError(f"solver failed; inspect {solver_log}")
        log.write(f"[watcher] waiting for solver marker: {marker}\n")
        time.sleep(poll_seconds)


def _post_json(log, url: str, payload: dict, timeout: int = 900) -> dict:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    log.write(f"\n[watcher] POST {url}\n")
    log.flush()
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            result = json.loads(response.read())
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace")
        raise RuntimeError(f"POST {url} failed ({exc.code}): {detail}") from exc
    log.write(json.dumps(result, ensure_ascii=False) + "\n")
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", required=True, type=Path)
    parser.add_argument("--wait-pid", action="append", type=int, default=[])
    parser.add_argument("--poll-seconds", type=int, default=60)
    parser.add_argument("--solver-log", default="log.long-p1.txt")
    parser.add_argument("--ready-marker", default="")
    parser.add_argument("--solver-reconstructs", action="store_true")
    parser.add_argument("--profile-id", default="")
    parser.add_argument("--api-base", default="http://127.0.0.1:8000")
    parser.add_argument("--field", default="Qdot")
    parser.add_argument("--levels", nargs="+", type=float, default=[5e3, 2e4, 5e4])
    parser.add_argument("--video-name", default="ignition_32core.mp4")
    parser.add_argument("--fps", type=int, default=15)
    parser.add_argument("--max-frames", type=int, default=80)
    parser.add_argument("--inbetween-frames", type=int, default=6)
    args = parser.parse_args()

    case = args.case.resolve()
    log_path = case / "postprocess_watcher.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("w", buffering=1) as log:
        log.write(json.dumps({
            "case": str(case),
            "wait_pids": args.wait_pid,
            "field": args.field,
            "levels": args.levels,
            "video_name": args.video_name,
        }) + "\n")
        try:
            while args.wait_pid and any(_pid_alive(pid) for pid in args.wait_pid):
                alive = [pid for pid in args.wait_pid if _pid_alive(pid)]
                log.write(f"[watcher] waiting for pids: {alive}\n")
                time.sleep(args.poll_seconds)

            solver_log = case / args.solver_log
            if args.ready_marker:
                _wait_for_ready(log, solver_log, args.ready_marker, args.poll_seconds)
            elif not _solver_completed(solver_log):
                raise RuntimeError(f"solver did not finish cleanly; inspect {solver_log}")

            log.write("[watcher] solver pids finished; starting post-processing\n")
            solid_regions = _solid_regions(case)
            if not args.solver_reconstructs:
                _run_foam(log, case, "reconstructPar -newTimes", timeout=7200)
                for region in solid_regions:
                    _run_foam(log, case, f"reconstructPar -region {region}", timeout=7200)
            _post_json(
                log,
                f"{args.api_base.rstrip('/')}/monitor/collect",
                {"case_path": str(case)},
            )
            if args.profile_id:
                _post_json(
                    log,
                    f"{args.api_base.rstrip('/')}/paper/compare",
                    {"case_path": str(case), "profile_id": args.profile_id},
                )
            vtk = case / "VTK"
            if vtk.exists():
                shutil.rmtree(vtk)
            _run_foam(log, case, "foamToVTK -case . > log.foamToVTK 2>&1", timeout=7200)
            for region in solid_regions:
                region_vtk = case / f"VTK_{region}"
                if region_vtk.exists():
                    shutil.rmtree(region_vtk)
                _run_foam(
                    log,
                    case,
                    (
                        f"foamToVTK -case . -region {region} -name VTK_{region} "
                        f"> log.foamToVTK.{region} 2>&1"
                    ),
                    timeout=7200,
                )
            _run(log, [
                str(VIZ_PYTHON), str(RESULT_SURFACE_SCRIPT),
                "--case", str(case),
                "--max-points", "160000",
                "--force",
            ], timeout=7200)
            _run(log, [
                str(VIZ_PYTHON), str(EXTRACT_FLAME_SCRIPT),
                "--case", str(case),
                "--field", args.field,
                "--workers", "16",
                "--levels", *[str(level) for level in args.levels],
            ], timeout=7200)
            _run(log, [
                str(VIZ_PYTHON), str(RENDER_VIDEO_SCRIPT),
                "--case", str(case),
                "--field", args.field,
                "--fps", str(args.fps),
                "--max-frames", str(args.max_frames),
                "--inbetween-frames", str(args.inbetween_frames),
                "--output", str(case / "postProcessing" / "videos" / args.video_name),
                "--levels", *[str(level) for level in args.levels],
            ], timeout=7200)
            log.write("[watcher] complete\n")
        except Exception as exc:
            log.write(f"[watcher][error] {type(exc).__name__}: {exc}\n")
            return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
