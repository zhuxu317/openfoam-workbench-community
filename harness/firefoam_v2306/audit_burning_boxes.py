#!/usr/bin/env python3
"""Audit the FM FireFOAM v2306 burningBoxesSuppression regression Case."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path


HERE = Path(__file__).resolve().parent


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def last_number(text: str, pattern: str) -> float | None:
    matches = re.findall(pattern, text, flags=re.MULTILINE)
    return float(matches[-1]) if matches else None


def in_range(value: float | None, bounds: list[float]) -> bool:
    return value is not None and bounds[0] <= value <= bounds[1]


def add_check(checks: list[dict], name: str, passed: bool, detail: object) -> None:
    checks.append({"name": name, "passed": passed, "detail": detail})


def audit(case: Path, contract: dict, static_only: bool) -> dict:
    checks: list[dict] = []
    metrics: dict[str, object] = {}

    for relative, tokens in contract["required_tokens"].items():
        path = case / relative
        if not path.is_file():
            add_check(checks, f"file:{relative}", False, "missing")
            continue
        text = read_text(path)
        missing = [token for token in tokens if token not in text]
        add_check(
            checks,
            f"tokens:{relative}",
            not missing,
            {"missing": missing},
        )

    missing_fields = [
        field
        for field in contract["required_film_fields"]
        if not (case / "0" / "filmRegion" / field).is_file()
    ]
    add_check(
        checks,
        "film_initial_fields",
        not missing_fields,
        {"missing": missing_fields},
    )

    if not static_only:
        mesh_cells: dict[str, int | None] = {}
        for relative, expected_cells in contract["mesh_logs"].items():
            path = case / relative
            if not path.is_file():
                add_check(checks, f"mesh:{relative}", False, "missing")
                mesh_cells[relative] = None
                continue
            text = read_text(path)
            cells = last_number(text, r"^\s*cells:\s+(\d+)\s*$")
            cells_int = int(cells) if cells is not None else None
            mesh_cells[relative] = cells_int
            passed = "Mesh OK." in text and cells_int == expected_cells
            add_check(
                checks,
                f"mesh:{relative}",
                passed,
                {"cells": cells_int, "expected_cells": expected_cells, "mesh_ok": "Mesh OK." in text},
            )
        metrics["mesh_cells"] = mesh_cells

        run_path = case / "log.fireFoam"
        if not run_path.is_file():
            add_check(checks, "runtime_log", False, "log.fireFoam missing")
        else:
            run = read_text(run_path)
            provenance = contract["provenance"]
            version_ok = (
                f"OPENFOAM={provenance['openfoam_version']}" in run
                and provenance["firefoam_commit"] in run
            )
            end_time = last_number(run, r"^Time =\s+([0-9.eE+-]+)\s*$")
            end_ok = end_time is not None and end_time >= contract["runtime"]["end_time"]
            clean_end = re.search(r"^End$", run, flags=re.MULTILINE) is not None
            fatal = (
                "FOAM FATAL" in run
                or "Floating point exception (core dumped)" in run
                or re.search(r"^Foam::sigFpe", run, flags=re.MULTILINE) is not None
            )
            add_check(
                checks,
                "runtime_completion",
                version_ok and end_ok and clean_end and not fatal,
                {
                    "version_and_commit": version_ok,
                    "last_time": end_time,
                    "clean_end": clean_end,
                    "fatal": fatal,
                },
            )
            spray_mass = last_number(run, r"^\s*- mass introduced\s+=\s+([0-9.eE+-]+)\s*$")
            film_added = last_number(run, r"^\s*added mass\s+=\s+([0-9.eE+-]+)\s*$")
            pyrolysate = last_number(run, r"^\s*Total pyr mass produced\s+\[kg\]\s+=\s+([0-9.eE+-]+)\s*$")
            metrics.update(
                spray_mass_introduced_kg=spray_mass,
                film_mass_added_kg=film_added,
                pyrolysate_kg=pyrolysate,
            )
            runtime = contract["runtime"]
            add_check(checks, "spray_transfer", spray_mass is not None and spray_mass >= runtime["minimum_spray_mass_introduced_kg"], spray_mass)
            add_check(checks, "film_transfer", film_added is not None and film_added >= runtime["minimum_film_mass_added_kg"], film_added)
            add_check(checks, "pyrolysis_transfer", pyrolysate is not None and pyrolysate >= runtime["minimum_pyrolysate_kg"], pyrolysate)

        hrr_path = case / "postProcessing" / "HRR" / "0" / "volFieldValue.dat"
        values: list[tuple[float, float]] = []
        if hrr_path.is_file():
            for line in read_text(hrr_path).splitlines():
                if not line.strip() or line.lstrip().startswith("#"):
                    continue
                columns = line.split()
                if len(columns) >= 2:
                    try:
                        values.append((float(columns[0]), float(columns[1])))
                    except ValueError:
                        pass
        if values:
            peak_time, peak_hrr = max(values, key=lambda item: item[1])
            final_time, final_hrr = values[-1]
            metrics.update(
                hrr_peak_w=peak_hrr,
                hrr_peak_time_s=peak_time,
                hrr_final_w=final_hrr,
                hrr_final_time_s=final_time,
            )
            runtime = contract["runtime"]
            passed = in_range(peak_hrr, runtime["hrr_peak_w_range"]) and in_range(final_hrr, runtime["hrr_final_w_range"])
            add_check(checks, "hrr_envelope", passed, {"peak_w": peak_hrr, "final_w": final_hrr})
        else:
            add_check(checks, "hrr_envelope", False, "HRR data missing or empty")

    failures = [check["name"] for check in checks if not check["passed"]]
    return {
        "case": str(case.resolve()),
        "contract": contract["name"],
        "mode": "static" if static_only else "complete",
        "passed": not failures,
        "failures": failures,
        "metrics": metrics,
        "checks": checks,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", type=Path, required=True)
    parser.add_argument("--contract", type=Path, default=HERE / "burning_boxes_contract.json")
    parser.add_argument("--static-only", action="store_true")
    args = parser.parse_args()

    if not args.case.is_dir():
        parser.error(f"Case directory does not exist: {args.case}")
    contract = json.loads(read_text(args.contract))
    result = audit(args.case, contract, args.static_only)
    json.dump(result, sys.stdout, indent=2, sort_keys=True)
    print()
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
