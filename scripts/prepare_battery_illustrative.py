#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SOURCE = (
    PROJECT_ROOT / "benchmark_runs" / "20260811-final-phase"
    / "lithium_ion_battery_fire" / "medium"
)
DEFAULT_OUTPUT = (
    PROJECT_ROOT / "benchmark_runs" / "20260811-completion-phase"
    / "lithium_ion_battery_fire" / "illustrative_vent_medium_v3"
)
PHYSICS_TEMPLATE = (
    PROJECT_ROOT / "benchmark_runs" / "20260811-completion-phase"
    / "pmma_solid_pyrolysis" / "q50_450s"
)
REFERENCE_XML = PROJECT_ROOT / "database" / "lithium_ion_battery_fire" / "raw" / "PMC10332131.xml"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def input_copy_ignore(directory: str, names: list[str]) -> set[str]:
    return {
        name for name in names
        if name.startswith("processor")
        or name in {"VTK", "postProcessing", "dynamicCode"}
        or re.fullmatch(r"\d+(?:\.\d+)?", name)
    }


def copy_primary_physics(case: Path) -> None:
    shutil.rmtree(case / "0", ignore_errors=True)
    (case / "0").mkdir()
    for source in (PHYSICS_TEMPLATE / "0").iterdir():
        if source.is_file():
            shutil.copy2(source, case / "0" / source.name)
    for name in (
        "additionalControls", "boundaryRadiationProperties",
        "chemistryProperties", "combustionProperties", "fvOptions", "g",
        "hRef", "pRef", "radiationProperties", "reactingCloud1Properties",
        "reactions", "surfaceFilmProperties", "thermo.compressibleGas",
        "thermophysicalProperties", "turbulenceProperties",
    ):
        shutil.copy2(PHYSICS_TEMPLATE / "constant" / name, case / "constant" / name)
    for name in ("controlDict", "decomposeParDict", "fvSchemes", "fvSolution"):
        shutil.copy2(PHYSICS_TEMPLATE / "system" / name, case / "system" / name)
    (case / "constant" / "pyrolysisZones").write_text(
        """FoamFile
{
    version 2.0;
    format ascii;
    class dictionary;
    object pyrolysisZones;
}

pyrolysis
{
    active          false;
    pyrolysisModel  none;
    region          unusedSolidRegion;
    infoOutput      false;
}
"""
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    source = args.source.resolve()
    case = args.output.resolve()
    if case.exists():
        raise SystemExit(f"refusing to overwrite existing run: {case}")
    shutil.copytree(source, case, ignore=input_copy_ignore, symlinks=True)
    copy_primary_physics(case)
    logs = case.parent / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    request_path = logs / "illustrative-vent-medium-v3-8r-t60-request.json"
    request = {
        "case_path": str(case),
        "bootstrap_template": False,
        "n_procs": 8,
        "resume": False,
        "control_dict": {
            "application": "fireFoam",
            "start_from": "startTime",
            "start_time": 0,
            "end_time": 60,
            "delta_t": 0.001,
            "write_control": "adjustableRunTime",
            "write_interval": 1,
            "write_format": "binary",
            "adjust_time_step": False,
            "max_co": 0.4,
            "max_di": 0.25,
            "max_delta_t": 0.02,
        },
        "physical_model": {
            "gravity": [0, 0, -9.81],
            "radiative_fraction": 0.35,
            "provenance": (
                "ILLUSTRATIVE vent-source envelope only; PMC10332131 reports "
                "consequences but does not provide a complete vent boundary history."
            ),
        },
        "patch_types": {
            "Floor": "wall",
            "Ceiling": "wall",
            "Atmosphere_Open": "patch",
            "Solid_Steel_OpenContainerShell": "wall",
            "Solid_Steel_TestTableFrame": "wall",
            "Solid_Steel_HeatingPlate": "wall",
            "Fuel_Nmc_BatteryModule": "wall",
            "Solid_Steel_ExtractionHoodOutlet": "wall",
        },
        "initial": {
            "uniform_defaults": [
                {"field": "T", "value": "298.15"},
                {"field": "U", "value": "(0 0 0)"},
                {"field": "CH4", "value": "0"},
                {"field": "O2", "value": "0.23301"},
                {"field": "N2", "value": "0.76699"},
            ],
            "regions": [],
        },
        "sources": [{
            "name": "illustrative_battery_vent",
            "delivery_mode": "surface_patch",
            "patch_name": "Battery_Vent_Inlet",
            "patch_creation": {
                "parent_patch": "Fuel_Nmc_BatteryModule",
                "center": [0, 0, 0.894],
                "normal": [0, 0, 1],
                "radius": 0.055,
                "half_thickness": 0.012,
            },
            "fuel_species": "CH4",
            "pilot_power": 0,
            "time_series": [
                {"time": 0, "fuel_mass_flow_rate": 0, "temperature": 298.15},
                {"time": 1, "fuel_mass_flow_rate": 0, "temperature": 298.15},
                {"time": 2, "fuel_mass_flow_rate": 0.005, "temperature": 600},
                {"time": 5, "fuel_mass_flow_rate": 0.015, "temperature": 850},
                {"time": 20, "fuel_mass_flow_rate": 0.01, "temperature": 800},
                {"time": 60, "fuel_mass_flow_rate": 0, "temperature": 600},
            ],
            "note": (
                "ILLUSTRATIVE CH4-equivalent vent. Values lie within the broad "
                "5-30 g/s contextual range but are not an experimental time history."
            ),
        }],
        "suppression": None,
        "bc_overrides": [],
    }
    request_path.write_text(json.dumps(request, indent=2) + "\n")
    manifest = {
        "schema": "prepfoam-benchmark-run-v1",
        "run_id": "20260811-completion-phase",
        "case_id": "lithium_ion_battery_fire",
        "variant": "illustrative_vent_medium_v3",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "validation_class": "illustrative_not_benchmark_validation",
        "source_variant": str(source),
        "source_reference": {
            "path": str(REFERENCE_XML.relative_to(PROJECT_ROOT)),
            "sha256": sha256(REFERENCE_XML),
        },
        "physics": {
            "vent": request["sources"][0],
            "missing_authoritative_inputs": [
                "time-dependent vent mass flow",
                "vent temperature/enthalpy",
                "vent direction and area evolution",
                "complete H2/CO/hydrocarbon/HF species history",
            ],
            "not_modelled": [
                "cell electrochemistry",
                "thermal-runaway propagation",
                "HF chemistry",
            ],
            "numerics": (
                "Fixed time step is required for this gas-only illustrative case. "
                "FireFOAM v2206 computes maxDiff=0 for an empty pyrolysis collection, "
                "so adjustTimeStep would collapse deltaT to zero."
            ),
        },
        "gate": {"highest_level": "G2-Illustrative", "next": "8-rank startup then 60 s"},
        "mpi": {"planned_ranks": 8, "global_limit": 64, "omp_num_threads": 1},
        "target_time_s": 60,
        "request": str(request_path),
    }
    (case / "run-manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(json.dumps({"case": str(case), "request": str(request_path)}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
