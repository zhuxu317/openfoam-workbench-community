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
from core.solid_reactions import (
    GasSpeciesThermo,
    SolidComponent,
    SolidReactionNetwork,
    SolidReactionStep,
)
from configure_layered_solid import (
    LayerMaterial,
    LayeredSolidConfig,
    create_layered_region_mesh,
    reconcile_primary_boundary_fields,
    write_reactive_layered_region,
)
from prepare_parallel_panel_benchmark import (
    copy_primary_physics,
    input_copy_ignore,
    replace_entry,
)
from firefoam_stability import apply_gas_temperature_bounds


DEFAULT_SOURCE = (
    PROJECT_ROOT / "benchmark_runs" / "20260811-final-phase"
    / "fm_global_rack_storage_suppression" / "medium"
)
DEFAULT_OUTPUT = (
    PROJECT_ROOT / "benchmark_runs" / "20260811-completion-phase"
    / "fm_global_rack_storage_suppression" / "medium_freeburn_skin_v3"
)
REFERENCE_PDF = (
    PROJECT_ROOT / "database" / "fm_global_rack_storage_suppression" / "raw"
    / "Ren et al. - 2017 - Large-scale fire suppression modeling of corrugated "
    "cardboard boxes on wood pallets in rack-storage.pdf"
)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def ch4_thermo() -> GasSpeciesThermo:
    return GasSpeciesThermo(
        name="CH4",
        molecular_weight=16.0428,
        low_temperature=200,
        common_temperature=1000,
        high_temperature=6000,
        high_cp_coefficients=(
            1.63543, 0.0100844, -3.36924e-06, 5.34973e-10,
            -3.15528e-14, -10005.6, 9.9937,
        ),
        low_cp_coefficients=(
            5.14988, -0.013671, 4.91801e-05, -4.84744e-08,
            1.66694e-11, -10246.6, -4.64132,
        ),
        sutherland_as=1.67212e-6,
        sutherland_ts=170.672,
        provenance="Stock FireFOAM v2206 CH4 thermo.compressibleGas closure.",
    )


def ren_network(material_id: str) -> SolidReactionNetwork:
    record = material_by_id(material_id)
    thermal = record["thermal"]
    pyrolysis = record["pyrolysis"]
    solid_yield = pyrolysis["char_rho"] / thermal["rho"]
    return SolidReactionNetwork(
        name=f"{material_id}_ONE_STEP",
        components=[
            SolidComponent(
                name=pyrolysis["solid"].upper(),
                density=thermal["rho"],
                heat_capacity=thermal["cp"],
                conductivity=thermal["kappa"],
                initial_mass_fraction=1,
                absorptivity=thermal["absorptivity"],
                emissivity=thermal["emissivity"],
            ),
            SolidComponent(
                name=pyrolysis["char"].upper(),
                density=pyrolysis["char_rho"],
                heat_capacity=pyrolysis["char_cp"],
                conductivity=pyrolysis["char_kappa"],
                absorptivity=thermal["absorptivity"],
                emissivity=thermal["emissivity"],
            ),
        ],
        gas_species=[ch4_thermo()],
        reactions=[
            SolidReactionStep(
                name=f"{pyrolysis['solid']}ToChar",
                reactant=pyrolysis["solid"].upper(),
                solid_product=pyrolysis["char"].upper(),
                gas_product="CH4",
                solid_yield=solid_yield,
                pre_exponential_factor=pyrolysis["pre_exponential_factor"],
                activation_energy=pyrolysis["activation_energy"],
                reaction_order=pyrolysis["reaction_order"],
                critical_temperature=pyrolysis["critical_temperature"],
                heat_of_reaction=pyrolysis["heat_of_pyrolysis"],
            )
        ],
        provenance=(
            f"{record['provenance']} Char mass yield rho_char/rho_virgin="
            f"{solid_yield:.12g}, following Eq. (4) in Ren et al. 2017. "
            "The published pyrolysate is mapped to the declared CH4 single-gas surrogate."
        ),
        source_property_model=pyrolysis["mapping_note"],
    )


def skin_configs() -> list[LayeredSolidConfig]:
    cardboard_record = material_by_id("corrugated_cardboard_ren2017")
    wood_record = material_by_id("hardwood_pallet_ren2017")
    records = [
        (
            "cardboard",
            "Fuel_Cardboard_BoxArray",
            "CARDBOARD_SKIN",
            cardboard_record,
            ren_network("corrugated_cardboard_ren2017"),
            0.012,
            2,
            (
                ("Xp", (1.0, 0.0, 0.0)),
                ("Xm", (-1.0, 0.0, 0.0)),
                ("Yp", (0.0, 1.0, 0.0)),
                ("Ym", (0.0, -1.0, 0.0)),
                ("Zp", (0.0, 0.0, 1.0)),
                ("Zm", (0.0, 0.0, -1.0)),
            ),
        ),
        (
            "wood",
            "Fuel_Wood_PalletArray",
            "WOOD_SKIN",
            wood_record,
            ren_network("hardwood_pallet_ren2017"),
            0.025,
            5,
            (
                ("Yp", (0.0, 1.0, 0.0)),
                ("Ym", (0.0, -1.0, 0.0)),
            ),
        ),
    ]
    configs = []
    for family, patch, component, record, network, thickness, cells, directions in records:
        thermal = record["thermal"]
        for suffix, normal in directions:
            configs.append(LayeredSolidConfig(
                target=f"Ren 2017 {family} exposed faces normal {normal}",
                region=f"{family}{suffix}Region",
                source_patches=[patch],
                source_face_normal=normal,
                source_face_normal_tolerance=0.08,
                gas_product_to_carrier={"CH4": "CH4"},
                gas_product_mapping_note=(
                    "Identity mapping from the source-backed Ren-network gas product "
                    "to the installed FireFOAM CH4 carrier field."
                ),
                layers=[LayerMaterial(
                    name=component,
                    material_id=record["id"],
                    thickness=thickness,
                    cells=cells,
                    density=thermal["rho"],
                    heat_capacity=thermal["cp"],
                    conductivity=thermal["kappa"],
                    absorptivity=thermal["absorptivity"],
                    emissivity=thermal["emissivity"],
                    reaction_network=network,
                    provenance=(
                        f"{record['provenance']} Effective pyrolysis depth "
                        f"{thickness:g} m from the prepFOAM source-backed material record."
                    ),
                )],
            ))
    return configs


def critical_mesh_findings(log: Path) -> list[str]:
    text = log.read_text(errors="replace")
    findings = []
    for pattern, label in (
        (r"faces with incorrect orientation", "wrong-oriented faces"),
        (r"negative or zero volume", "negative or zero cell volume"),
        (r"negative volume", "negative cell volume"),
    ):
        if re.search(pattern, text, re.IGNORECASE):
            findings.append(label)
    cells = re.search(r"^\s*cells:\s+(\d+)\s*$", text, re.MULTILINE)
    if cells and int(cells.group(1)) == 0:
        findings.append("zero-cell region")
    highly_skew = re.search(r"(\d+)\s+highly skew faces", text, re.IGNORECASE)
    if highly_skew and int(highly_skew.group(1)) > 0:
        findings.append(f"{highly_skew.group(1)} highly skew faces")
    return sorted(set(findings))


IGNITION_TEMPERATURE_K = 450.0
IGNITION_BOX_M = ((-0.18, -0.18, 0.14), (0.18, 0.18, 0.48))


def write_local_preheat(case: Path, region: str) -> None:
    path = case / "system" / region / "setFieldsDict"
    path.write_text(
        """FoamFile
{
    version 2.0;
    format ascii;
    class dictionary;
    object setFieldsDict;
}

// PREPFOAM PAPER SOLID IGNITION
defaultFieldValues ();
regions
(
    boxToCell
    {
        box (-0.18 -0.18 0.14) (0.18 0.18 0.48);
        fieldValues
        (
            volScalarFieldValue T 450
        );
    }
);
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

    configs = skin_configs()
    mesh_generation = []
    for config in configs:
        generated = create_layered_region_mesh(case, config)
        findings = critical_mesh_findings(Path(generated["log"]))
        if findings:
            raise RuntimeError(
                f"{config.region} rejected: {', '.join(findings)}; see {generated['log']}"
            )
        mesh_generation.append(generated)
    reconcile_primary_boundary_fields(case)
    mappings = [write_reactive_layered_region(case, config) for config in configs]
    for config in configs:
        if config.region.startswith("cardboard"):
            write_local_preheat(case, config.region)
    thermo_bounds = apply_gas_temperature_bounds(case)

    control = case / "system" / "controlDict"
    for key, value in (
        ("startFrom", "startTime"),
        ("startTime", "0"),
        ("endTime", "0.01"),
        ("deltaT", "0.0005"),
        ("writeInterval", "0.01"),
        ("adjustTimeStep", "yes"),
        ("maxCo", "0.35"),
        ("maxDeltaT", "0.002"),
        ("maxDi", "0.2"),
    ):
        replace_entry(control, key, value)
    replace_entry(case / "system" / "decomposeParDict", "numberOfSubdomains", "8")

    manifest = {
        "schema": "prepfoam-benchmark-run-v1",
        "run_id": "20260811-completion-phase",
        "case_id": "fm_global_rack_storage_suppression",
        "variant": "medium_freeburn_skin_v3",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "validation_class": "illustrative_free_burn_with_declared_skin_and_ignition_reductions",
        "source_variant": str(source),
        "source_reference": {
            "path": str(REFERENCE_PDF.relative_to(PROJECT_ROOT)),
            "sha256": sha256(REFERENCE_PDF),
            "equation": "Eq. (4) char-yield relation and Table 1 material properties",
        },
        "physics": {
            "solid_regions": mappings,
            "ignition": {
                "type": "localized_initial_solid_preheat",
                "temperature_K": IGNITION_TEMPERATURE_K,
                "box_m": [list(point) for point in IGNITION_BOX_M],
                "geometry_created": False,
                "status": "illustrative_numerical_surrogate",
                "reason": (
                    "The repository references identify the ignition location but do not "
                    "provide an authoritative burner heat/mass history. The 450 K value is "
                    "the existing prepFOAM cost-scaled ignition profile, not a paper input."
                ),
            },
            "gas_thermo_bounds": thermo_bounds,
            "model_form_reduction": (
                "Each cardboard axis-aligned exposed face family is a separate "
                "reactingOneDim skin. Wood is limited to the two y-normal face families: "
                "the x-normal and upward extrusions in the retained negative-evidence "
                "variant exceeded the mesh-quality gate, while the downward selection "
                "was empty. Edge heat conduction and the five-sided steel liner are not "
                "represented. This is a declared model-form reduction and Illustrative "
                "free-burn run, not free-burn or sprinkler-suppression validation."
            ),
        },
        "mesh_generation": mesh_generation,
        "gate": {"highest_level": "G2", "next": "8-rank 0.01 s startup"},
        "mpi": {"planned_ranks": 8, "global_limit": 64, "omp_num_threads": 1},
        "target_time_s": 300,
        "suppression": {
            "status": "not_configured_in_this_variant",
            "reason": "The paper requires the measured nozzle droplet profile, which is absent.",
        },
    }
    (case / "run-manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(json.dumps({"case": str(case), "gate": "G2", "regions": len(configs)}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
