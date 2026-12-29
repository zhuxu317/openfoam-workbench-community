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

from core.source_boundaries import (
    BurnerSourceConfig,
    SourceTimePoint,
    apply_surface_fuel_sources,
)
from configure_layered_solid import (
    LayerMaterial,
    LayeredSolidConfig,
    create_layered_region_mesh,
    reconcile_primary_boundary_fields,
    write_inert_layered_region,
)


DEFAULT_SOURCE = PROJECT_ROOT / "benchmark_runs" / "20260811-final-phase" / "iso_9705_room_corner_fire" / "baseline"
DEFAULT_OUTPUT = PROJECT_ROOT / "benchmark_runs" / "20260811-completion-phase" / "iso_9705_room_corner_fire" / "baseline_layered_interfaces_v3"
PHYSICS_TEMPLATE = PROJECT_ROOT / "benchmark_runs" / "20260811-completion-phase" / "pmma_solid_pyrolysis" / "q50_450s"
REFERENCE_FDS = PROJECT_ROOT / "database" / "iso_9705_room_corner_fire" / "model_reference" / "fds" / "FDS_Input_Files" / "ISONG3.fds"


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
    shutil.copytree(source, case, ignore=input_copy_ignore, symlinks=True)
    copy_primary_physics(case)
    replace_entry(case / "constant" / "radiationProperties", "radiation", "off")
    replace_entry(case / "constant" / "radiationProperties", "radiationModel", "none")

    layers = [
            LayerMaterial(
                name="KLITE_HTZ",
                material_id="klite_htz_isong3_ambient_reduction",
                thickness=0.025,
                cells=25,
                density=128,
                heat_capacity=709,
                conductivity=0.06,
                absorptivity=0.95,
                emissivity=0.95,
                provenance=(
                    "ISONG3.fds K-LITE HTZ: rho=128 kg/m3, emissivity=0.95; "
                    "Cp=0.709 kJ/kg/K at 26.9 C and k=0.06 W/m/K below the "
                    "first 316 C conductivity table point"
                ),
            ),
            LayerMaterial(
                name="GYPSUM",
                material_id="gypsum_isong3",
                thickness=0.012,
                cells=12,
                density=790,
                heat_capacity=900,
                conductivity=0.16,
                provenance=(
                    "ISONG3.fds GYPSUM: rho=790 kg/m3, Cp=0.9 kJ/kg/K, "
                    "k=0.16 W/m/K"
                ),
            ),
        ]
    configs = [
        LayeredSolidConfig(
            target="ISONG3 left wall interior lining",
            region="leftWallRegion",
            source_patches=["Solid_CalciumSilicate_RoomShell"],
            source_face_box=((-0.01, -0.01, -0.01), (0.01, 3.62, 2.42)),
            layers=layers,
        ),
        LayeredSolidConfig(
            target="ISONG3 right wall interior lining",
            region="rightWallRegion",
            source_patches=["Solid_CalciumSilicate_RoomShell"],
            source_face_box=((2.39, -0.01, -0.01), (2.41, 3.62, 2.42)),
            layers=layers,
        ),
        LayeredSolidConfig(
            target="ISONG3 rear wall interior lining",
            region="rearWallRegion",
            source_patches=["Solid_CalciumSilicate_RoomShell"],
            source_face_box=((-0.01, 3.592, -0.01), (2.41, 3.612, 2.42)),
            layers=layers,
        ),
        LayeredSolidConfig(
            target="ISONG3 ceiling lining",
            region="ceilingRegion",
            source_patches=["Solid_CalciumSilicate_RoomCeiling"],
            source_face_box=((-0.01, -0.01, 2.392), (2.41, 3.62, 2.412)),
            layers=layers,
        ),
    ]
    mesh_generation = [
        create_layered_region_mesh(case, config) for config in configs
    ]
    reconcile_primary_boundary_fields(case)
    layered_mapping = [
        write_inert_layered_region(case, config) for config in configs
    ]

    times = [0, 1, 580, 600, 1380, 1400, 1980, 2000, 3520, 3540, 4120, 4140, 4190, 4205, 4290, 4335]
    factors = [0, 0.755, 0.755, 1.051, 1.051, 1.791, 1.791, 0.756, 0.756, 2.395, 2.395, 1.073, 1.073, 0.486, 0.486, 0]
    source_config = BurnerSourceConfig(
        name="isong3_methane_burner",
        delivery_mode="surface_patch",
        patch_name="Fuel_Methane_BurnerTopSource",
        fuel_species="CH4",
        pilot_power=0,
        time_series=[
            SourceTimePoint(
                time=time,
                fuel_mass_flow_rate=0.0196 * factor,
                temperature=373.15,
            )
            for time, factor in zip(times, factors)
        ],
        note=(
            "ISONG3.fds fire surface: 0.0196 kg/m2/s methane over nominal 1 m2, "
            "TMP_FRONT=100 C, exact 16-point RAMP_MF."
        ),
    )
    source_mapping = apply_surface_fuel_sources(case, [source_config])
    control = case / "system" / "controlDict"
    for key, value in (
        ("startFrom", "startTime"),
        ("startTime", "0"),
        ("endTime", "0.01"),
        ("deltaT", "0.001"),
        ("writeInterval", "0.01"),
        ("adjustTimeStep", "yes"),
        ("maxCo", "0.5"),
        ("maxDeltaT", "0.005"),
        ("maxDi", "0.25"),
    ):
        replace_entry(control, key, value)
    replace_entry(case / "system" / "decomposeParDict", "numberOfSubdomains", "8")

    manifest = {
        "schema": "prepfoam-benchmark-run-v1",
        "run_id": "20260811-completion-phase",
        "case_id": "iso_9705_room_corner_fire",
        "variant": "baseline_layered_interfaces_v3",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "validation_class": "validation_candidate_with_declared_property_reduction",
        "source_variant": str(source),
        "source_reference": {
            "path": str(REFERENCE_FDS.relative_to(PROJECT_ROOT)),
            "sha256": sha256(REFERENCE_FDS),
        },
        "physics": {
            "solid": layered_mapping,
            "burner": source_mapping,
            "burner_ramp": [
                {"time_s": time, "mass_flux_factor": factor}
                for time, factor in zip(times, factors)
            ],
            "model_form_reduction": {
                "status": "declared",
                "reason": (
                    "The installed v2206 multiComponent solid thermo supports the "
                    "spatial K-LITE/gypsum stack with hConst/constIso, but its "
                    "tabulated solid thermo is registered only for pureMixture"
                ),
                "mapping": "K-LITE Cp and k evaluated at the 26.9 C source point",
                "validation_effect": (
                    "room-flow and burner-ramp stability are assessable; high-temperature "
                    "wall heat-storage validation retains model-form uncertainty"
                ),
                "front_wall": (
                    "The original reduced snappy surface has one degenerate interface face "
                    "on each door pier; front-wall solid extrusion is therefore rejected "
                    "and that boundary remains an adiabatic gas wall. The failed v1/v2 "
                    "variants are retained as negative mesh evidence."
                ),
            },
        },
        "mesh_generation": mesh_generation,
        "gate": {"highest_level": "G2", "next": "8-rank 0.01 s startup"},
        "mpi": {"planned_ranks": 8, "global_limit": 64, "omp_num_threads": 1},
        "target_time_s": 4500,
    }
    (case / "run-manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(json.dumps({"case": str(case), "gate": "G2", "mesh": mesh_generation}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
