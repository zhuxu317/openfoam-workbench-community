#!/usr/bin/env python3
"""Try adapting simple MaCFP fire-validation cases onto a fireFoam template."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import shutil
import signal
import subprocess
from pathlib import Path
from typing import Any

if __package__:
    from . import tool_locations
else:
    import tool_locations


PROJECT_ROOT = Path(__file__).resolve().parents[1]
REGISTRY_PATH = PROJECT_ROOT / "backend/core/fire_validation_registry.json"
RUN_ROOT = PROJECT_ROOT / "data/cases/Validation/Runs"
BASE_TEMPLATE_KEY = "combustion_firefoam_les_smallpoolfire2d"
BASE_TEMPLATE_DIR = PROJECT_ROOT / "data/cases/Templates/OpenFOAM" / BASE_TEMPLATE_KEY
OPENFOAM_BASHRC = tool_locations.openfoam_bashrc()
TARGET_CASE_IDS = [
    "macfp_nist_pool_fires",
    "macfp_liquid_pool_fires_waterloo_methanol",
]

FUEL_PROPERTIES = {
    "methane": {
        "foam_species": "CH4",
        "lhv_kj_kg": 50000.0,
        "density_kg_m3": 0.656,
    },
    "ch4": {
        "foam_species": "CH4",
        "lhv_kj_kg": 50000.0,
        "density_kg_m3": 0.656,
    },
}

KNOWN_LHV_KJ_KG = {
    "methanol": 19940.0,
    "acetone": 29100.0,
    "ethanol": 26800.0,
    "heptane": 44600.0,
    "propane": 46350.0,
    "hydrogen": 120000.0,
}


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def project_relative(path: Path) -> str:
    return path.relative_to(PROJECT_ROOT).as_posix()


def slugify(value: str) -> str:
    value = value.lower()
    value = re.sub(r"[^a-z0-9]+", "_", value)
    return re.sub(r"_+", "_", value).strip("_")


def normalize_fuel(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(item).strip().lower() for item in value if str(item).strip()]
    return [str(value).strip().lower()]


def first_number(value: Any) -> float | None:
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, list):
        for item in value:
            number = first_number(item)
            if number is not None:
                return number
    if isinstance(value, str):
        match = re.search(r"\d+(?:\.\d+)?", value)
        if match:
            return float(match.group(0))
    return None


def parse_diameter_m(setup: dict[str, Any]) -> float | None:
    matrix = setup.get("test_matrix")
    if isinstance(matrix, list):
        for row in matrix:
            if isinstance(row, dict) and isinstance(row.get("diameter_cm"), (int, float)):
                return float(row["diameter_cm"]) / 100.0

    text = str(setup.get("burner_size", ""))
    cm_values = [float(value) for value in re.findall(r"(\d+(?:\.\d+)?)\s*cm", text, re.I)]
    m_values = [float(value) for value in re.findall(r"(\d+(?:\.\d+)?)\s*m\b", text, re.I)]
    if cm_values:
        return cm_values[0] / 100.0
    if m_values:
        return m_values[0]
    return None


def select_subcase(case: dict[str, Any]) -> dict[str, Any]:
    setup = case.get("experimental_setup", {})
    matrix = setup.get("test_matrix")
    if isinstance(matrix, list):
        methane_rows = [
            row
            for row in matrix
            if isinstance(row, dict) and str(row.get("fuel", "")).lower() in {"methane", "ch4"}
        ]
        rows = methane_rows or [row for row in matrix if isinstance(row, dict)]
        for row in rows:
            hrr = first_number(row.get("heat_release_rate_kW"))
            diameter = first_number(row.get("diameter_cm"))
            fuel = row.get("fuel") or setup.get("fuel")
            if hrr is not None and diameter is not None:
                return {
                    "fuel": str(fuel),
                    "heat_release_rate_kW": hrr,
                    "diameter_m": diameter / 100.0,
                    "selection_note": "selected concrete test-matrix row",
                    "source_row": row,
                }

    fuels = normalize_fuel(setup.get("fuel"))
    fuel = fuels[0] if fuels else "unknown"
    return {
        "fuel": fuel,
        "heat_release_rate_kW": first_number(setup.get("heat_release_rate_kW")),
        "diameter_m": parse_diameter_m(setup),
        "selection_note": "selected first available setup values",
        "source_row": None,
    }


def select_validation_cases(registry: dict[str, Any]) -> list[dict[str, Any]]:
    cases_by_id = {case["case_id"]: case for case in registry.get("cases", [])}
    return [cases_by_id[case_id] for case_id in TARGET_CASE_IDS if case_id in cases_by_id]


def read_base_template() -> dict[str, Any]:
    template_json = BASE_TEMPLATE_DIR / "template.json"
    metadata = load_json(template_json)
    source = Path(metadata.get("source", ""))
    if source.is_dir() and (source / "Allrun").is_file():
        metadata["copy_source"] = str(source)
        metadata["copy_source_kind"] = "openfoam_tutorial_source"
    else:
        metadata["copy_source"] = str(BASE_TEMPLATE_DIR)
        metadata["copy_source_kind"] = "seeded_template_copy_without_results"
    return metadata


def ignore_seed_outputs(dir_path: str, names: list[str]) -> set[str]:
    ignored = {
        name
        for name in names
        if name.startswith("processor")
        or name in {"VTK", "postProcessing", "preview", "__pycache__"}
        or name.startswith("log.")
        or re.fullmatch(r"\d+(?:\.\d+)?", name)
    }
    return ignored


def copy_base_case(base_metadata: dict[str, Any], destination: Path) -> None:
    source = Path(base_metadata["copy_source"])
    if destination.exists():
        shutil.rmtree(destination)
    if base_metadata["copy_source_kind"] == "openfoam_tutorial_source":
        shutil.copytree(source, destination)
    else:
        shutil.copytree(source, destination, ignore=ignore_seed_outputs)
    allrun = destination / "Allrun"
    if allrun.exists():
        allrun.chmod(allrun.stat().st_mode | 0o111)


def replace_regex(path: Path, pattern: str, replacement: str) -> bool:
    text = path.read_text(encoding="utf-8")
    new_text, count = re.subn(pattern, replacement, text, flags=re.MULTILINE | re.DOTALL)
    if count:
        path.write_text(new_text, encoding="utf-8")
    return bool(count)


def patch_control_dict(case_dir: Path) -> dict[str, Any]:
    path = case_dir / "system/controlDict"
    changed = {}
    replacements = {
        r"endTime\s+[^;]+;": "endTime         0.003;",
        r"writeInterval\s+[^;]+;": "writeInterval   0.001;",
        r"writeControl\s+[^;]+;": "writeControl    runTime;",
        r"purgeWrite\s+[^;]+;": "purgeWrite      0;",
    }
    for pattern, replacement in replacements.items():
        changed[pattern] = replace_regex(path, pattern, replacement)
    return changed


def patch_toposet(case_dir: Path, diameter_m: float | None) -> dict[str, Any]:
    path = case_dir / "system/topoSetDict"
    if diameter_m is None:
        return {"patched": False, "reason": "no burner diameter available"}
    half_width = diameter_m / 2.0
    if half_width >= 0.49:
        return {
            "patched": False,
            "reason": f"burner half-width {half_width:.3f} m exceeds 2D domain half-width",
            "diameter_m": diameter_m,
        }
    box = f"box     (-{half_width:.5f} -0.001 -0.1)({half_width:.5f} 0.002 0.1);"
    patched = replace_regex(path, r"box\s+\([^\n;]+;", box)
    return {
        "patched": patched,
        "diameter_m": diameter_m,
        "half_width_m": half_width,
        "mapped_to": "system/topoSetDict actions[0].box",
    }


def patch_inlet_velocity(case_dir: Path, subcase: dict[str, Any]) -> dict[str, Any]:
    fuel_key = str(subcase.get("fuel", "")).lower()
    fuel = FUEL_PROPERTIES.get(fuel_key)
    hrr_kw = subcase.get("heat_release_rate_kW")
    diameter_m = subcase.get("diameter_m")
    if fuel is None:
        lhv = KNOWN_LHV_KJ_KG.get(fuel_key)
        return {
            "patched": False,
            "reason": f"fuel '{subcase.get('fuel')}' is not available in smallPoolFire2D CH4 chemistry",
            "known_lhv_kj_kg": lhv,
        }
    if hrr_kw is None or diameter_m is None:
        return {
            "patched": False,
            "reason": "HRR or burner diameter missing; cannot compute inlet velocity",
        }

    thickness_m = 0.02
    area_m2 = diameter_m * thickness_m
    mdot_kg_s = float(hrr_kw) / fuel["lhv_kj_kg"]
    velocity_m_s = mdot_kg_s / (fuel["density_kg_m3"] * area_m2)
    u_file = case_dir / "0.orig/U"
    patched = replace_regex(
        u_file,
        r"value\s+uniform\s+\(0\s+0\.05\s+0\);",
        f"value           uniform (0 {velocity_m_s:.6g} 0);",
    )
    return {
        "patched": patched,
        "fuel": subcase.get("fuel"),
        "foam_species": fuel["foam_species"],
        "hrr_kW": hrr_kw,
        "lhv_kj_kg": fuel["lhv_kj_kg"],
        "density_kg_m3": fuel["density_kg_m3"],
        "assumed_2d_patch_thickness_m": thickness_m,
        "patch_area_m2": area_m2,
        "mass_flow_kg_s": mdot_kg_s,
        "velocity_m_s": velocity_m_s,
        "mapped_to": "0.orig/U inlet value",
    }


def patch_species(case_dir: Path, subcase: dict[str, Any]) -> dict[str, Any]:
    fuel_key = str(subcase.get("fuel", "")).lower()
    fuel = FUEL_PROPERTIES.get(fuel_key)
    if fuel is None:
        return {
            "patched": False,
            "reason": "base case exposes CH4/O2/N2 fields only; no automated species replacement",
        }
    ch4_file = case_dir / "0.orig/CH4"
    patched = ch4_file.exists()
    return {
        "patched": patched,
        "foam_species": fuel["foam_species"],
        "mapped_to": "0.orig/CH4 inlet fixedValue uniform 1.0",
    }


def run_command(command: str, cwd: Path, timeout_seconds: int) -> dict[str, Any]:
    started = dt.datetime.now(dt.timezone.utc)
    process = subprocess.Popen(
        ["bash", "-c", command],
        cwd=str(cwd),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        preexec_fn=os.setsid,
    )
    timed_out = False
    try:
        stdout, stderr = process.communicate(timeout=timeout_seconds)
    except subprocess.TimeoutExpired:
        timed_out = True
        os.killpg(process.pid, signal.SIGTERM)
        stdout, stderr = process.communicate(timeout=10)
    ended = dt.datetime.now(dt.timezone.utc)
    return {
        "command": command,
        "cwd": str(cwd),
        "return_code": process.returncode,
        "timed_out": timed_out,
        "elapsed_seconds": round((ended - started).total_seconds(), 3),
        "stdout_tail": stdout[-6000:],
        "stderr_tail": stderr[-6000:],
    }


def attempt_run(case_dir: Path, timeout_seconds: int, execute: bool) -> dict[str, Any]:
    if not execute:
        return {"skipped": True, "reason": "--no-run was passed"}
    if not OPENFOAM_BASHRC.is_file():
        return {"skipped": True, "reason": f"missing OpenFOAM bashrc: {OPENFOAM_BASHRC}"}
    command = (
        f"source '{OPENFOAM_BASHRC}' && "
        f"cd '{case_dir}' && "
        "./Allrun"
    )
    result = run_command(command, cwd=case_dir, timeout_seconds=timeout_seconds)
    (case_dir / "sandbox_run_stdout_tail.log").write_text(
        result.get("stdout_tail", ""), encoding="utf-8"
    )
    (case_dir / "sandbox_run_stderr_tail.log").write_text(
        result.get("stderr_tail", ""), encoding="utf-8"
    )
    return result


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def write_trial_readme(path: Path, summary: dict[str, Any]) -> None:
    lines = [
        f"# {summary['case_id']} sandbox trial",
        "",
        f"- Validation case: {summary['title']}",
        f"- Base template: {summary['base_template_key']}",
        f"- Run status: {summary['run_result'].get('return_code')}",
        f"- Timed out: {summary['run_result'].get('timed_out', False)}",
        "",
        "## Mapping",
        "",
        "```json",
        json.dumps(summary["mapping"], indent=2, ensure_ascii=False),
        "```",
        "",
        "## Gaps",
        "",
    ]
    lines.extend(f"- {gap}" for gap in summary["gaps"])
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def gap_list(case: dict[str, Any], subcase: dict[str, Any], mapping: dict[str, Any]) -> list[str]:
    gaps = [
        "The registry does not yet describe an OpenFOAM-ready patch name, patch type, or coordinate frame.",
        "Burner geometry was approximated by a 2D rectangular faceSet; no automated circular 3D burner generation exists.",
        "No MaCFP thermocouple/PIV measurement coordinates were converted into OpenFOAM probes or sampled lines.",
    ]
    if not mapping["inlet_velocity"].get("patched"):
        gaps.append(mapping["inlet_velocity"].get("reason", "inlet velocity mapping failed"))
    if not mapping["species"].get("patched"):
        gaps.append(mapping["species"].get("reason", "species mapping failed"))
    if isinstance(case.get("experimental_setup", {}).get("test_matrix"), list):
        gaps.append("The case is a test matrix; trial logic selected one row manually instead of preserving all variants.")
    if str(subcase.get("fuel", "")).lower() not in FUEL_PROPERTIES:
        gaps.append("Fuel chemistry/thermophysical data are missing for this fuel in the current fireFoam template.")
    return gaps


def run_trial(
    case: dict[str, Any],
    base_metadata: dict[str, Any],
    batch_dir: Path,
    timeout_seconds: int,
    execute: bool,
) -> dict[str, Any]:
    subcase = select_subcase(case)
    run_dir = batch_dir / f"{slugify(case['case_id'])}__{BASE_TEMPLATE_KEY}"
    copy_base_case(base_metadata, run_dir)

    mapping = {
        "subcase": subcase,
        "controlDict": patch_control_dict(run_dir),
        "topoSetDict": patch_toposet(run_dir, subcase.get("diameter_m")),
        "inlet_velocity": patch_inlet_velocity(run_dir, subcase),
        "species": patch_species(run_dir, subcase),
    }
    run_result = attempt_run(run_dir, timeout_seconds=timeout_seconds, execute=execute)
    summary = {
        "case_id": case["case_id"],
        "title": case["title"],
        "category": case.get("category"),
        "base_template_key": BASE_TEMPLATE_KEY,
        "base_template_source": base_metadata.get("source"),
        "base_copy_source": base_metadata.get("copy_source"),
        "run_dir": project_relative(run_dir),
        "mapping": mapping,
        "run_result": run_result,
        "gaps": gap_list(case, subcase, mapping),
    }
    write_json(run_dir / "sandbox_summary.json", summary)
    write_trial_readme(run_dir / "README.md", summary)
    return summary


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registry", type=Path, default=REGISTRY_PATH)
    parser.add_argument("--run-root", type=Path, default=RUN_ROOT)
    parser.add_argument("--timeout-seconds", type=int, default=90)
    parser.add_argument("--no-run", action="store_true")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    registry = load_json(args.registry)
    selected = select_validation_cases(registry)
    if not selected:
        raise SystemExit("No target validation cases found in registry.")

    base_metadata = read_base_template()
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    batch_dir = args.run_root / f"macfp_sandbox_{stamp}"
    batch_dir.mkdir(parents=True, exist_ok=False)

    summaries = [
        run_trial(
            case,
            base_metadata=base_metadata,
            batch_dir=batch_dir,
            timeout_seconds=args.timeout_seconds,
            execute=not args.no_run,
        )
        for case in selected
    ]
    batch_summary = {
        "created_at": dt.datetime.now(dt.timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z"),
        "registry": project_relative(args.registry),
        "base_template": {
            "key": BASE_TEMPLATE_KEY,
            "metadata": project_relative(BASE_TEMPLATE_DIR / "template.json"),
            "source": base_metadata.get("source"),
            "copy_source": base_metadata.get("copy_source"),
            "copy_source_kind": base_metadata.get("copy_source_kind"),
        },
        "run_dir": project_relative(batch_dir),
        "trial_count": len(summaries),
        "trials": summaries,
    }
    write_json(batch_dir / "trial_summary.json", batch_summary)
    print(f"Wrote sandbox trial summary: {batch_dir / 'trial_summary.json'}")
    for summary in summaries:
        result = summary["run_result"]
        print(
            f"{summary['case_id']}: rc={result.get('return_code')} "
            f"timeout={result.get('timed_out', False)} dir={summary['run_dir']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
