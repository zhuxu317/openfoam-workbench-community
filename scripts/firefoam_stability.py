#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
from pathlib import Path


BEGIN = "// PREPFOAM GAS THERMO BOUNDS BEGIN"
END = "// PREPFOAM GAS THERMO BOUNDS END"
POST_THERMO_BEGIN = "// PREPFOAM POST-THERMO BOUNDS BEGIN"
POST_THERMO_END = "// PREPFOAM POST-THERMO BOUNDS END"


def apply_gas_temperature_bounds(
    case: Path,
    minimum: float = 200.0,
    maximum: float = 4000.0,
) -> dict:
    case = case.resolve()
    if not minimum < maximum:
        raise ValueError("minimum temperature must be below maximum temperature")
    thermo = case / "constant" / "thermo.compressibleGas"
    if not thermo.is_file():
        raise FileNotFoundError(f"gas thermo dictionary is missing: {thermo}")

    ranges = [
        (float(low), float(high))
        for low, high in re.findall(
            r"Tlow\s+([-+0-9.eE]+)\s*;.*?Thigh\s+([-+0-9.eE]+)\s*;",
            thermo.read_text(),
            re.DOTALL,
        )
    ]
    if not ranges:
        raise ValueError(f"no JANAF Tlow/Thigh ranges found in {thermo}")
    valid_low = max(low for low, _ in ranges)
    valid_high = min(high for _, high in ranges)
    if minimum < valid_low or maximum > valid_high:
        raise ValueError(
            f"requested bounds [{minimum:g}, {maximum:g}] K exceed the common "
            f"JANAF range [{valid_low:g}, {valid_high:g}] K"
        )

    path = case / "constant" / "fvOptions"
    text = path.read_text() if path.is_file() else ""
    block = f"""{BEGIN}
prepFoamGasThermoBounds
{{
    type            limitTemperature;
    active          yes;
    selectionMode   all;
    min             {minimum:g};
    max             {maximum:g};
}}
{END}"""
    if BEGIN in text and END in text:
        prefix, remainder = text.split(BEGIN, 1)
        _, suffix = remainder.split(END, 1)
        text = prefix.rstrip() + "\n\n" + block + "\n" + suffix.lstrip("\n")
    else:
        text = text.rstrip() + "\n\n" + block + "\n"
    path.write_text(text)
    return {
        "fv_options": str(path),
        "minimum_K": minimum,
        "maximum_K": maximum,
        "common_janaf_range_K": [valid_low, valid_high],
        "purpose": "thermophysical validity guard; not an experimental calibration",
    }


def apply_bounded_enthalpy_transport(case: Path, relaxation: float = 0.7) -> dict:
    case = case.resolve()
    if not 0 < relaxation <= 1:
        raise ValueError("enthalpy relaxation must be in (0, 1]")
    schemes_path = case / "system" / "fvSchemes"
    solution_path = case / "system" / "fvSolution"
    schemes = schemes_path.read_text()
    schemes, count = re.subn(
        r"(?m)^(\s*h\s+)(?:limitedLinear\s+1|linearUpwind\s+grad\(h\))\s*;",
        r"\1upwind;",
        schemes,
        count=1,
    )
    if count != 1 and not re.search(r"(?m)^\s*h\s+upwind\s*;", schemes):
        raise ValueError(f"gas enthalpy convection scheme was not found in {schemes_path}")
    schemes_path.write_text(schemes)

    solution = solution_path.read_text()
    solution, count = re.subn(
        r'(?m)^(\s*"\([^"\n]*h[^"\n]*\)\.\*"\s+)[-+0-9.eE]+\s*;',
        rf"\g<1>{relaxation:g};",
        solution,
        count=1,
    )
    if count != 1:
        raise ValueError(f"gas enthalpy relaxation entry was not found in {solution_path}")
    solution_path.write_text(solution)
    return {
        "enthalpy_convection": "upwind",
        "enthalpy_relaxation": relaxation,
        "purpose": "bounded numerical transport; not an experimental calibration",
    }


def apply_pimple_outer_correctors(case: Path, count: int = 2) -> dict:
    case = case.resolve()
    if count < 1:
        raise ValueError("PIMPLE outer corrector count must be positive")
    path = case / "system" / "fvSolution"
    text = path.read_text()
    updated, replacements = re.subn(
        r"(\bPIMPLE\s*\{.*?\bnOuterCorrectors\s+)\d+(\s*;)",
        rf"\g<1>{count}\g<2>",
        text,
        count=1,
        flags=re.DOTALL,
    )
    if replacements != 1:
        raise ValueError(f"PIMPLE nOuterCorrectors entry was not found in {path}")
    path.write_text(updated)
    return {
        "n_outer_correctors": count,
        "purpose": (
            "repeat thermo/pressure coupling within each time step; "
            "not an experimental calibration"
        ),
    }


def install_post_thermo_temperature_guard(
    case: Path,
    solver_source: Path,
    minimum: float = 200.0,
    maximum: float = 4000.0,
) -> dict:
    case = case.resolve()
    solver_source = solver_source.resolve()
    if not minimum < maximum or minimum < 0:
        raise ValueError("post-thermo bounds require 0 <= minimum < maximum")
    required = (
        "boundedFireFoam.C",
        "YEEqn.H",
        "README.md",
        "Make/files",
        "Make/options",
    )
    missing = [name for name in required if not (solver_source / name).is_file()]
    if missing:
        raise FileNotFoundError(
            "boundedFireFoam source is incomplete: " + ", ".join(missing)
        )

    control_path = case / "system" / "controlDict"
    control = control_path.read_text()
    control, count = re.subn(
        r"(?m)^\s*application\s+[^;]+;",
        "application     boundedFireFoam;",
        control,
        count=1,
    )
    if count != 1:
        raise ValueError(f"application entry was not found in {control_path}")
    block = f"""{POST_THERMO_BEGIN}
boundedThermo
{{
    min         {minimum:g};
    max         {maximum:g};
}}
{POST_THERMO_END}"""
    if POST_THERMO_BEGIN in control and POST_THERMO_END in control:
        prefix, remainder = control.split(POST_THERMO_BEGIN, 1)
        _, suffix = remainder.split(POST_THERMO_END, 1)
        control = prefix.rstrip() + "\n\n" + block + "\n" + suffix.lstrip("\n")
    else:
        control = control.rstrip() + "\n\n" + block + "\n"
    control_path.write_text(control)

    destination = case / ".prepfoam" / "openfoam" / "boundedFireFoam"
    if destination.exists():
        shutil.rmtree(destination)
    for relative in required:
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(solver_source / relative, target)
    digest = hashlib.sha256()
    for relative in required:
        digest.update(relative.encode())
        digest.update((destination / relative).read_bytes())
    return {
        "application": "boundedFireFoam",
        "minimum_K": minimum,
        "maximum_K": maximum,
        "source": str(destination),
        "source_sha256": digest.hexdigest(),
        "purpose": (
            "post-thermodynamic-inversion coupled-boundary validity guard; "
            "not an experimental calibration"
        ),
    }


def audit_bounded_temperature_log(
    path: Path,
    *,
    start_time: float | None = None,
    end_time: float | None = None,
) -> dict:
    current_time: float | None = None
    correction_count = 0
    first_correction_time: float | None = None
    last_correction_time: float | None = None
    minimum_raw = float("inf")
    minimum_corrected = float("inf")
    minimum_reported = float("inf")
    maximum_reported = float("-inf")
    time_steps: set[float] = set()

    def selected(time_value: float | None) -> bool:
        return (
            time_value is not None
            and (start_time is None or time_value >= start_time)
            and (end_time is None or time_value <= end_time)
        )

    for line in path.read_text(errors="replace").splitlines():
        time_match = re.match(r"^Time = ([-+0-9.eE]+)$", line)
        if time_match:
            current_time = float(time_match.group(1))
            if selected(current_time):
                time_steps.add(current_time)
            continue
        correction = re.match(
            r"^boundedFireFoam corrected thermo T from \[([-+0-9.eE]+), "
            r"([-+0-9.eE]+)\] to \[([-+0-9.eE]+), ([-+0-9.eE]+)\]$",
            line,
        )
        if correction and selected(current_time):
            correction_count += 1
            first_correction_time = (
                current_time if first_correction_time is None else first_correction_time
            )
            last_correction_time = current_time
            minimum_raw = min(minimum_raw, float(correction.group(1)))
            minimum_corrected = min(minimum_corrected, float(correction.group(3)))
            continue
        extrema = re.match(
            r"^min/max\(T\) = ([-+0-9.eE]+), ([-+0-9.eE]+)$",
            line,
        )
        if extrema and selected(current_time):
            minimum_reported = min(minimum_reported, float(extrema.group(1)))
            maximum_reported = max(maximum_reported, float(extrema.group(2)))

    def finite_or_none(value: float) -> float | None:
        return value if value not in {float("inf"), float("-inf")} else None

    return {
        "log": str(path.resolve()),
        "requested_time_range_s": [start_time, end_time],
        "observed_time_range_s": (
            [min(time_steps), max(time_steps)] if time_steps else None
        ),
        "time_step_count": len(time_steps),
        "correction_count": correction_count,
        "first_correction_time_s": first_correction_time,
        "last_correction_time_s": last_correction_time,
        "minimum_raw_temperature_K": finite_or_none(minimum_raw),
        "minimum_corrected_temperature_K": finite_or_none(minimum_corrected),
        "minimum_reported_temperature_K": finite_or_none(minimum_reported),
        "maximum_reported_temperature_K": finite_or_none(maximum_reported),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("case", type=Path)
    parser.add_argument("--minimum", type=float, default=200.0)
    parser.add_argument("--maximum", type=float, default=4000.0)
    parser.add_argument("--bounded-enthalpy", action="store_true")
    parser.add_argument("--pimple-outer-correctors", type=int)
    parser.add_argument("--post-thermo-guard", action="store_true")
    parser.add_argument(
        "--solver-source",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "openfoam" / "boundedFireFoam",
    )
    args = parser.parse_args()
    result = apply_gas_temperature_bounds(args.case, args.minimum, args.maximum)
    if args.bounded_enthalpy:
        result["bounded_enthalpy"] = apply_bounded_enthalpy_transport(args.case)
    if args.pimple_outer_correctors is not None:
        result["pimple"] = apply_pimple_outer_correctors(
            args.case, args.pimple_outer_correctors
        )
    if args.post_thermo_guard:
        result["post_thermo_guard"] = install_post_thermo_temperature_guard(
            args.case,
            args.solver_source,
            args.minimum,
            args.maximum,
        )
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
