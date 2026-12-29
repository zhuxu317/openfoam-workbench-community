#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "backend"))
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

from core.airflow import AirflowConfig, ForcedFlowBoundary, apply_airflow_config
from core.fds_sources import extract_fds_surface_sources
from core.gas_chemistry import install_single_step_gas_chemistry
from core.source_boundaries import apply_surface_fuel_sources
from _rewrite_bcs import rewrite

if __package__:
    from . import tool_locations
else:
    import tool_locations


DEFAULT_SOURCE = (
    PROJECT_ROOT / "benchmark_runs" / "20260811-completion-phase"
    / "fm_datacenter_smoke_transport" / "medium_enclosed_hot_aisle_v2"
)
DEFAULT_OUTPUT = (
    PROJECT_ROOT / "benchmark_runs" / "20260811-completion-phase"
    / "fm_datacenter_smoke_transport" / "medium_enclosed_hot_aisle_propylene_v4"
)
PHYSICS_TEMPLATE = (
    PROJECT_ROOT / "benchmark_runs" / "20260811-completion-phase"
    / "pmma_solid_pyrolysis" / "q50_450s"
)
REFERENCE_FDS = (
    PROJECT_ROOT / "database" / "fm_datacenter_smoke_transport"
    / "model_reference" / "fds" / "FDS_Input_Files"
    / "FM_Datacenter_Low_C3H6_HA.fds"
)
INACTIVE_PYROLYSIS_TEMPLATE = tool_locations.openfoam_root() / (
    "tutorials/combustion/fireFoam/"
    "LES/smallPoolFire3D/constant/pyrolysisZones"
)
SOURCE_AREA_M2 = 0.1016 * 0.1016
FAN_FLOW_M3_S = 3.769538618


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def input_copy_ignore(directory: str, names: list[str]) -> set[str]:
    return {
        name
        for name in names
        if name.startswith("processor")
        or name in {"VTK", "postProcessing", "dynamicCode"}
        or re.fullmatch(r"\d+(?:\.\d+)?", name)
    }


def copy_primary_physics(case: Path) -> None:
    zero = case / "0"
    shutil.rmtree(zero, ignore_errors=True)
    zero.mkdir()
    for source in (PHYSICS_TEMPLATE / "0").iterdir():
        if source.is_file():
            shutil.copy2(source, zero / source.name)
    for name in (
        "additionalControls",
        "boundaryRadiationProperties",
        "chemistryProperties",
        "combustionProperties",
        "fvOptions",
        "g",
        "hRef",
        "pRef",
        "radiationProperties",
        "reactingCloud1Properties",
        "reactions",
        "surfaceFilmProperties",
        "thermo.compressibleGas",
        "thermophysicalProperties",
        "turbulenceProperties",
    ):
        shutil.copy2(PHYSICS_TEMPLATE / "constant" / name, case / "constant" / name)
    shutil.copy2(INACTIVE_PYROLYSIS_TEMPLATE, case / "constant" / "pyrolysisZones")
    for name in ("controlDict", "decomposeParDict", "fvSchemes", "fvSolution"):
        shutil.copy2(PHYSICS_TEMPLATE / "system" / name, case / "system" / name)


def replace_entry(path: Path, key: str, value: str) -> None:
    text = path.read_text()
    updated, count = re.subn(
        rf"^(\s*{re.escape(key)}\s+)[^;]+;",
        rf"\g<1>{value};",
        text,
        count=1,
        flags=re.MULTILINE,
    )
    if not count:
        updated = text.rstrip() + f"\n{key:<16} {value};\n"
    path.write_text(updated)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    source = args.source.resolve()
    case = args.output.resolve()
    if case.exists():
        raise SystemExit(f"refusing to overwrite existing run: {case}")
    if not (source / "constant" / "polyMesh" / "points").is_file():
        raise SystemExit(f"source variant has no primary mesh: {source}")
    shutil.copytree(source, case, ignore=input_copy_ignore, symlinks=True)
    copy_primary_physics(case)

    chemistry = install_single_step_gas_chemistry(case, "C3H6")
    replace_entry(case / "constant" / "radiationProperties", "radiation", "off")
    replace_entry(case / "constant" / "radiationProperties", "radiationModel", "none")
    rewrite(case)

    imported = extract_fds_surface_sources(
        REFERENCE_FDS.read_text(),
        surface_areas={"propylene-FIRE": SOURCE_AREA_M2},
        source_reference=str(REFERENCE_FDS.relative_to(PROJECT_ROOT)),
    )
    definition = next(
        item for item in imported.sources if item.surface_id == "propylene-FIRE"
    )
    source_config = definition.prepfoam_source(
        name="fm_datacenter_propylene_source",
        patch_name="Fuel_Propylene_SmokeSourcePatch",
    ).model_copy(update={
        "inlet_temperature": 900.0,
        "note": (
            "FM_Datacenter_Low_C3H6_HA.fds propylene-FIRE: MLRPUA=0.02635 "
            "kg/m2/s on the authoritative 0.1016 x 0.1016 m top face with the "
            "0-5 s Propylene-RAMP. The reduced prepFOAM patch wraps the small source "
            "block, so total mass flow is preserved while local flux distribution differs. "
            "A 900 K inlet is a declared numerical ignition closure because the source "
            "file does not specify an equivalent FireFOAM ignition temperature."
        ),
    })
    source_mapping = apply_surface_fuel_sources(case, [source_config])

    airflow_config = AirflowConfig(forced_boundaries=[
        ForcedFlowBoundary(
            name="fm_datacenter_supply_reduction",
            patch_name="Solid_Aluminum_SupplyVentPatches",
            role="inlet",
            volume_flow_rate=FAN_FLOW_M3_S,
            temperature=293.15,
            mass_fractions={"C3H6": 0.0, "O2": 0.23301, "N2": 0.76699},
            provenance=(
                "FM_Datacenter_Low_C3H6_HA.fds SURF ID=FAN, "
                "VOLUME_FLOW=3.769538618 m3/s; reduced balanced supply boundary"
            ),
        ),
        ForcedFlowBoundary(
            name="fm_datacenter_return_reduction",
            patch_name="Solid_Aluminum_ReturnVentPatches",
            role="outlet",
            volume_flow_rate=FAN_FLOW_M3_S,
            provenance=(
                "FM_Datacenter_Low_C3H6_HA.fds SURF ID=FAN, "
                "VOLUME_FLOW=3.769538618 m3/s; reduced balanced return boundary"
            ),
        ),
    ])
    airflow_mapping = apply_airflow_config(case, airflow_config)

    control = case / "system" / "controlDict"
    for key, value in (
        ("startFrom", "startTime"),
        ("startTime", "0"),
        ("endTime", "0.01"),
        ("deltaT", "0.0005"),
        ("writeInterval", "0.01"),
        ("adjustTimeStep", "yes"),
        ("maxCo", "0.5"),
        ("maxDeltaT", "0.002"),
        ("maxDi", "0.25"),
    ):
        replace_entry(control, key, value)
    replace_entry(case / "system" / "decomposeParDict", "numberOfSubdomains", "8")

    previous = json.loads((source / "run-manifest.json").read_text())
    manifest = {
        "schema": "prepfoam-benchmark-run-v1",
        "run_id": "20260811-completion-phase",
        "case_id": "fm_datacenter_smoke_transport",
        "variant": "medium_enclosed_hot_aisle_propylene_v4",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "validation_class": "model_reduced_execution_candidate",
        "source_variant": str(source),
        "source_reference": {
            "path": str(REFERENCE_FDS.relative_to(PROJECT_ROOT)),
            "sha256": sha256(REFERENCE_FDS),
        },
        "mesh": previous["mesh"],
        "physics": {
            "gas_chemistry": chemistry,
            "propylene_source": source_mapping,
            "airflow": airflow_mapping,
            "pyrolysis": {
                "active": False,
                "model": "none",
                "provenance": str(INACTIVE_PYROLYSIS_TEMPLATE),
            },
            "model_form_reductions": [
                "balanced supply/return boundary pair replaces the source HVAC duct network",
                "closed cabinet obstacles remain impermeable; sourced porous screens are not active",
                "FDS leakage network is omitted because the reduced mesh lacks matching openings and a transferable pressure-flow law",
                "source total mass flow is preserved, but the prepFOAM source patch area/distribution differs from the FDS top face",
                "900 K source temperature is a numerical ignition closure, not a sourced experimental input",
                "stock single-step C3H6 chemistry does not map the FDS soot yield 0.095",
            ],
        },
        "gate": {"highest_level": "G2", "next": "8-rank 0.01 s startup"},
        "mpi": {"planned_ranks": 8, "global_limit": 64, "omp_num_threads": 1},
        "target_time_s": 200,
        "validation_limit": (
            "Execution and qualitative transport are assessable. Quantitative FM detector, "
            "smoke concentration, pressure-drop, and velocity validation are not assessable "
            "until porous screens, leaks, detector response and soot optics are represented."
        ),
    }
    (case / "run-manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(json.dumps({"case": str(case), "gate": "G2", "source": source_mapping}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
