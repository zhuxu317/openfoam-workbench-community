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

from core.materials import material_by_id
from core.solid_reactions import SolidReactionNetwork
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
    synchronize_region_decomposition,
    write_reactive_layered_region,
)
from firefoam_stability import apply_gas_temperature_bounds

if __package__:
    from . import tool_locations
else:
    import tool_locations


DEFAULT_SOURCE = PROJECT_ROOT / "benchmark_runs" / "20260811-final-phase" / "nist_parallel_panel_flame_spread" / "medium"
DEFAULT_OUTPUT = PROJECT_ROOT / "benchmark_runs" / "20260811-completion-phase" / "nist_parallel_panel_flame_spread" / "medium_layered"
PHYSICS_TEMPLATE = PROJECT_ROOT / "benchmark_runs" / "20260811-completion-phase" / "pmma_solid_pyrolysis" / "q50_450s"
PRIMARY_CHEMISTRY_TEMPLATE = tool_locations.openfoam_root() / (
    "tutorials/combustion/fireFoam/"
    "LES/oppositeBurningPanels"
)
REFERENCE_FDS = PROJECT_ROOT / "database" / "nist_parallel_panel_flame_spread" / "model_reference" / "fds" / "FDS_Input_Files" / "PMMA_60_kW_2_cm.fds"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def input_copy_ignore(directory: str, names: list[str]) -> set[str]:
    ignored = {
        name for name in names
        if name.startswith("processor")
        or name in {"VTK", "postProcessing", "dynamicCode"}
        or re.fullmatch(r"\d+(?:\.\d+)?", name)
    }
    return ignored


def copy_primary_physics(case: Path) -> None:
    zero = case / "0"
    shutil.rmtree(zero, ignore_errors=True)
    zero.mkdir()
    for source in (PHYSICS_TEMPLATE / "0").iterdir():
        if source.is_file():
            shutil.copy2(source, zero / source.name)
    constant = case / "constant"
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
        shutil.copy2(PHYSICS_TEMPLATE / "constant" / name, constant / name)
    system = case / "system"
    for name in ("controlDict", "decomposeParDict", "fvSchemes", "fvSolution"):
        shutil.copy2(PHYSICS_TEMPLATE / "system" / name, system / name)
    for name in ("fvSchemes", "fvSolution"):
        path = system / name
        path.write_text(path.read_text().replace("CH4", "C3H8"))
    methane = zero / "CH4"
    propane = zero / "C3H8"
    propane.write_text(methane.read_text().replace("CH4", "C3H8"))
    methane.unlink()
    for name in (
        "reactions",
        "thermo.compressibleGas",
        "thermophysicalProperties",
        "radiationProperties",
    ):
        shutil.copy2(PRIMARY_CHEMISTRY_TEMPLATE / "constant" / name, constant / name)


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

    pmma = material_by_id("pmma_umd_2021")
    network = SolidReactionNetwork.model_validate(pmma["pyrolysis"]["reaction_network"])
    config = LayeredSolidConfig(
        target="NIST parallel PMMA panels",
        region="panelRegion",
        source_patches=["Fuel_PMMA_LeftPanel", "Fuel_PMMA_RightPanel"],
        gas_product_to_carrier={"MMA": "C3H8"},
        gas_product_mapping_note=(
            "FireFOAM v2206 reactingOneDim exposes total pyrolysis mass flux while "
            "the installed singleStepReactingMixture accepts one fuel field; MMA "
            "pyrolysate is therefore declared as an equivalent-C3H8 model-form reduction."
        ),
        layers=[
            LayerMaterial(
                name="PMMA_LAYER",
                material_id="pmma_umd_2021",
                thickness=0.00635,
                cells=2,
                density=1210,
                heat_capacity=1109,
                conductivity=0.16,
                absorptivity=0.96,
                emissivity=0.96,
                reaction_network=network,
                provenance=(
                    "PMMA_60_kW_2_cm.fds SAMPLE FRONT: BLACK PMMA, 0.00635 m; "
                    "UMD 2021 two-step network from prepFOAM material library"
                ),
            ),
            LayerMaterial(
                name="MARINITE",
                material_id="marinite_nist_parallel_panel",
                thickness=0.0254,
                cells=8,
                density=737,
                heat_capacity=1200,
                conductivity=0.12,
                absorptivity=0.9,
                emissivity=0.9,
                provenance=(
                    "PMMA_60_kW_2_cm.fds MARINITE: rho=737 kg/m3, "
                    "Cp=1.2 kJ/kg/K, k=0.12 W/m/K, emissivity=0.9"
                ),
            ),
        ],
    )
    mesh_generation = create_layered_region_mesh(case, config)
    reconcile_primary_boundary_fields(case)
    layered_mapping = write_reactive_layered_region(case, config)

    fractions = [0, 0.37, 0.83, 0.98, 1.05, 1.05, 0.50]
    times = [0, 20, 40, 60, 80, 120, 130]
    source_config = BurnerSourceConfig(
        name="nist_parallel_panel_temporary_burner",
        delivery_mode="surface_patch",
        patch_name="Fuel_Propane_BurnerTopSource",
        fuel_species="C3H8",
        heat_of_combustion=46_334_625,
        pilot_power=0,
        time_series=[
            SourceTimePoint(time=time, target_hrr=60_000 * fraction, temperature=900)
            for time, fraction in zip(times, fractions)
        ],
        note=(
            "Source-backed 60 kW FDS fire ramp. The installed FireFOAM v2206 "
            "singleStepReactingMixture has one fuel slot, so the propane burner is "
            "represented directly and MMA pyrolysate uses an explicitly declared "
            "equivalent-C3H8 closure."
        ),
    )
    source_mapping = apply_surface_fuel_sources(case, [source_config])
    thermo_bounds = apply_gas_temperature_bounds(case)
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
    synchronized_regions = synchronize_region_decomposition(case, 8)

    manifest = {
        "schema": "prepfoam-benchmark-run-v1",
        "run_id": "20260811-completion-phase",
        "case_id": "nist_parallel_panel_flame_spread",
        "variant": "medium_layered",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "validation_class": "validation_candidate_with_declared_model_form_reduction",
        "source_variant": str(source),
        "source_reference": {
            "path": str(REFERENCE_FDS.relative_to(PROJECT_ROOT)),
            "sha256": sha256(REFERENCE_FDS),
        },
        "primary_chemistry_reference": {
            "path": str(PRIMARY_CHEMISTRY_TEMPLATE),
            "thermophysical_properties_sha256": sha256(
                PRIMARY_CHEMISTRY_TEMPLATE / "constant" / "thermophysicalProperties"
            ),
            "reactions_sha256": sha256(
                PRIMARY_CHEMISTRY_TEMPLATE / "constant" / "reactions"
            ),
        },
        "geometry_mesh_policy": "copied input-only medium mesh; no prior time results",
        "physics": {
            "solid": layered_mapping,
            "burner": source_mapping,
            "gas_thermo_bounds": thermo_bounds,
            "burner_ramp": [
                {"time_s": time, "fraction_of_60kW": fraction}
                for time, fraction in zip(times, fractions)
            ],
            "model_form_reduction": {
                "status": "declared",
                "reason": (
                    "FireFOAM v2206 singleStepReactingMixture exposes one fuel; "
                    "the source uses propane ignition while the solid emits MMA"
                ),
                "mapping": "propane enters directly; MMA enters the primary C3H8-equivalent fuel field",
                "validation_effect": (
                    "startup, interface stability and coupled heat transfer are assessable. "
                    "Quantitative HRR, flame spread, soot and radiative-fraction validation "
                    "are not: the equivalent carrier burns MMA mass with propane chemistry, "
                    "and stock v2206 does not preserve the two source-specific combustion closures."
                ),
            },
            "radiation_model": {
                "type": "fvDOM constantAbsorptionEmission",
                "source": "stock v2206 oppositeBurningPanels tutorial",
                "limitation": (
                    "The FDS reference uses 0.29 propane and 0.35 MMA radiative fractions; "
                    "the present one-carrier FireFOAM closure does not reproduce that split."
                ),
            },
        },
        "mesh_generation": mesh_generation,
        "parallel_decomposition": {
            "ranks": 8,
            "synchronized_regions": synchronized_regions,
        },
        "gate": {"highest_level": "G2", "next": "8-rank 0.01 s startup"},
        "mpi": {"planned_ranks": 8, "global_limit": 64, "omp_num_threads": 1},
        "target_time_s": 600,
    }
    (case / "run-manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(json.dumps({"case": str(case), "gate": "G2", "mesh": mesh_generation}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
