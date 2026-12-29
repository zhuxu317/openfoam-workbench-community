"""Run bounded OpenFOAM startup checks for the four independent launch Cases."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import subprocess
import time

from seed_launch_teaching_cases import CASES, OPENFOAM, SEEDS


def run_stage(case: Path, command: str, log: Path, seconds: int) -> dict:
    started = time.monotonic()
    script = f'source "{OPENFOAM}/etc/bashrc" >/dev/null 2>&1 && {command} -case "{case}"'
    try:
        result = subprocess.run(
            ["bash", "-c", script], text=True, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, timeout=seconds,
        )
        output = result.stdout
        exit_code = result.returncode
    except subprocess.TimeoutExpired as error:
        output = (error.stdout or b"").decode(errors="replace") if isinstance(error.stdout, bytes) else (error.stdout or "")
        exit_code = 124
    log.write_text(output)
    return {"exit_code": exit_code, "elapsed_s": round(time.monotonic() - started, 2),
            "log": str(log.relative_to(case)), "ended": bool(re.search(r"(?m)^End\s*$", output))}


def validate(case: Path, name: str) -> dict:
    logs = case / ".prepfoam/launch-checks"
    logs.mkdir(parents=True, exist_ok=True)
    remaining = 120
    report = {"case": name, "solver": SEEDS[name]["solver"], "wall_limit_s": 120,
              "parallel_ranks": 1, "stages": {}}
    for stage, command in (("blockMesh", "blockMesh"),
                           ("checkMesh", "checkMesh"),
                           ("strictCheckMesh", "checkMesh -allGeometry -allTopology"),
                           ("solver", SEEDS[name]["solver"])):
        if remaining <= 0:
            report["stages"][stage] = {"exit_code": 124, "skipped": "wall limit reached"}
            break
        result = run_stage(case, command, logs / f"{stage}.log", remaining)
        report["stages"][stage] = result
        remaining -= max(1, int(result["elapsed_s"] + 0.999))
        if result["exit_code"] != 0:
            break
        if stage == "checkMesh" and not re.search(r"(?m)^Mesh OK\.\s*$", (logs / "checkMesh.log").read_text(errors="replace")):
            report["stages"]["solver"] = {"skipped": "Ordinary checkMesh did not report Mesh OK."}
            break
    mesh_log = logs / "checkMesh.log"
    if mesh_log.exists():
        content = mesh_log.read_text(errors="replace")
        count = re.search(r"(?m)^\s*cells:\s+([0-9]+)", content)
        report["cells"] = int(count.group(1)) if count else None
        report["mesh_ok"] = bool(re.search(r"(?m)^Mesh OK\.\s*$", content))
    strict_log = logs / "strictCheckMesh.log"
    if strict_log.exists():
        content = strict_log.read_text(errors="replace")
        report["strict_mesh_ok"] = bool(re.search(r"(?m)^Mesh OK\.\s*$", content))
        failed = re.search(r"(?m)^Failed (\d+) mesh checks?\.\s*$", content)
        report["strict_failed_checks"] = int(failed.group(1)) if failed else 0
    solver_log = logs / "solver.log"
    if solver_log.exists():
        content = solver_log.read_text(errors="replace")
        report["solver_times"] = re.findall(r"(?m)^Time =\s*([^\s]+)", content)
    report["passed"] = bool(report.get("mesh_ok") and report["stages"].get("solver", {}).get("exit_code") == 0
                            and report["stages"]["solver"].get("ended") and report.get("solver_times"))
    (logs / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    return report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("names", nargs="*")
    names = parser.parse_args().names or list(SEEDS)
    all_passed = True
    for name in names:
        if name not in SEEDS:
            parser.error(f"Unknown launch Case: {name}")
        report = validate(CASES / name, name)
        print(json.dumps(report, sort_keys=True))
        all_passed = all_passed and report["passed"]
    if not all_passed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
