#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

from benchmark_validation import CASE_DEFINITIONS, PROJECT_ROOT, RUNS_ROOT, load_json, now


AUDITS = {
    "steckler_compartment_fire": {
        "source_facts": {
            "geometry_and_boundaries": "2.8 m square room, 2.13 m modeled height, open doorway, central 0.3 m porous burner; room coordinates are translated in prepFOAM but dimensions are retained",
            "initial_conditions": "25 °C ambient in Steckler_011.fds",
            "materials_and_pyrolysis": "13 mm inert INSULATION: rho=200 kg/m3, k=0.1 W/(m K), cp=1000 J/(kg K); no wall pyrolysis",
            "combustion_and_radiation": "methane; Test 11 burner HRR=62.9 kW; FDS soot yield=0; no explicit radiative fraction in the source input",
            "turbulence": "source FDS input relies on FDS defaults; no uniquely transferable OpenFOAM LES constants are specified",
            "suppression": "none",
            "ignition_or_hrr": "constant 62.9 kW burner for 1800 s",
            "gravity_environment_units": "25 °C ambient; z is vertical in prepFOAM; SI units",
            "control": "T_END=1800 s; device statistics begin at 1700 s",
            "experiments": "door thermocouple and bidirectional-probe profiles, room thermocouple profile, layer height and upper-layer temperature",
        },
        "sources": [
            "database/steckler_compartment_fire/model_reference/fds/FDS_Input_Files/Steckler_011.fds",
            "database/steckler_compartment_fire/raw/firemodels_exp/Steckler_Test_11.csv",
            "database/steckler_compartment_fire/raw/firemodels_exp/Steckler_Test_11_layer.csv",
        ],
        "implementation": "Executable fireFoam CH4 surrogate with z-directed gravity, an independently meshed inert 1D ceramic-fiber region, source-region selection, and mapped probes; real-step startup verified.",
        "limitations": [
            "The porous burner boundary is approximated by a volume fuel source.",
            "The formal baseline selects only 4 coarse source cells (0.0831409 m3); the medium startup selects 2544 cells (0.0194675 m3), so burner spatial discretization is not mesh-converged.",
            "The exact OpenFOAM LES/radiation mapping is not prescribed by the FDS source.",
            "G4 requires completion to 1800 s; comparison must use the 1700–1800 s averaging window.",
        ],
        "physics_gate": "G3",
    },
    "mccaffrey_buoyant_plume": {
        "source_facts": {
            "geometry_and_boundaries": "0.3 m square porous burner in an open 3 m-high environment",
            "initial_conditions": "293.15 K ambient used by the MaCFP processing script",
            "materials_and_pyrolysis": "gas burner; no condensed-phase pyrolysis",
            "combustion_and_radiation": "21.7 kW LNG, heat of combustion 45 MJ/kg, radiative fraction 0.21",
            "turbulence": "source FDS model and published correlations do not uniquely prescribe an OpenFOAM LES closure",
            "suppression": "none",
            "ignition_or_hrr": "constant 21.7 kW for 30 s",
            "gravity_environment_units": "open atmosphere; z vertical; SI units",
            "control": "T_END=30 s; centerline statistics begin at 10 s",
            "experiments": "digitized centerline excess-temperature and velocity data plus published nondimensional correlations",
        },
        "sources": [
            "database/mccaffrey_buoyant_plume/model_reference/fds/FDS_Input_Files/McCaffrey_22_kW_21.fds",
            "database/mccaffrey_buoyant_plume/raw/macfp/Computational_Results/2017/Data/McCaffrey_22kW_T.csv",
            "database/mccaffrey_buoyant_plume/raw/macfp/Computational_Results/2017/Data/McCaffrey_22kW_V.csv",
            "database/mccaffrey_buoyant_plume/raw/macfp/Documentation/README.md",
        ],
        "implementation": "Executable fireFoam CH4 surrogate, z-directed gravity, EhrrCoeff=0.21, mapped 21.7 kW source, centerline T/U probes, baseline and medium formal calculations.",
        "limitations": [
            "Stock fireFoam CH4 is a declared surrogate for the reference LNG formula.",
            "The porous burner boundary is approximated by a volume fuel source.",
            "The source cell-set volumes differ between baseline and medium, contributing to the observed mesh sensitivity even though total fuel mass flow is fixed.",
            "The digitized experiment has no numeric uncertainty or sourced acceptance threshold.",
        ],
        "physics_gate": "G5",
    },
    "pmma_solid_pyrolysis": {
        "source_facts": {
            "geometry_and_boundaries": "thin PMMA coupon in an anaerobic gasification apparatus under external irradiation",
            "initial_conditions": "replicate-specific ambient and initial temperature must be selected from Validation_Data",
            "materials_and_pyrolysis": "UMD PMMA: two reactions in series; A=[4.95e16,1.35e11] 1/s, E=[164,164] kJ/mol, rho=1210 kg/m3, reaction heats=[5,817] kJ/kg, piecewise cp/k, absorption=2870 1/m, emissivity=0.96",
            "combustion_and_radiation": "anaerobic gasification target; imposed heat-flux replicate must be selected",
            "turbulence": "not controlling for the intended 1D condensed-phase validation",
            "suppression": "none",
            "ignition_or_hrr": "external radiative heat flux, not a gas ignition source",
            "gravity_environment_units": "nitrogen environment; SI units",
            "control": "no single target duration until a Validation_Data replicate is selected",
            "experiments": "MLR, remaining mass, surface/back temperature and TGA/DSC-derived inputs",
        },
        "sources": [
            "database/pmma_solid_pyrolysis/raw/matl-db/Material_Properties/2021/MaCFP_PMMA_UMD.json",
            "database/pmma_solid_pyrolysis/raw/matl-db/Validation_Data",
        ],
        "implementation": "Geometry, targeted gas-side mesh, monitors, and material metadata exist.",
        "limitations": [
            "prepFOAM currently maps one approximate solid reaction, not this two-step series network.",
            "No replicate-specific external-radiation boundary and duration are mapped.",
            "No reliable solid-depth mesh and gas/solid validation dictionaries are generated for this apparatus.",
        ],
        "physics_gate": "G1",
    },
    "nist_parallel_panel_flame_spread": {
        "source_facts": {
            "geometry_and_boundaries": "two 2.44 m high PMMA panels separated by 0.30 m; open lateral/top boundaries",
            "initial_conditions": "ambient values are source-model defaults unless explicitly given",
            "materials_and_pyrolysis": "two-stage BLACK PMMA→PMMA_INT→PMMA_CHAR with temperature-dependent cp/k and MMA product",
            "combustion_and_radiation": "MMA heat of combustion 25.61 MJ/kg, soot yield 0.022, radiative fraction 0.35; propane burner has its own reaction",
            "turbulence": "source FDS model does not uniquely prescribe an OpenFOAM LES closure",
            "suppression": "none",
            "ignition_or_hrr": "propane burner HRRPUA 333.3 kW/m2 with measured ramp through 130 s",
            "gravity_environment_units": "open atmosphere; vertical panel; SI units",
            "control": "T_END=600 s, device output every 2 s",
            "experiments": "HRR, wall heat flux and temperature, MMA mass flux, flame-spread behavior",
        },
        "sources": [
            "database/nist_parallel_panel_flame_spread/model_reference/fds/FDS_Input_Files/PMMA_60_kW_2_cm.fds",
            "database/nist_parallel_panel_flame_spread/raw/firemodels_exp/Test2_PMMA_R2.csv",
            "database/nist_parallel_panel_flame_spread/raw/macfp/Experimental_Data/PMMA_HRR_qrad_R6.csv",
        ],
        "implementation": "Geometry, targeted gas-side mesh, material metadata, and monitor locations exist.",
        "limitations": [
            "The two-stage PMMA/MMA/char network and MMA gas-species coupling are unsupported.",
            "The temporary propane burner time ramp is not expressible by current prepFOAM source actions.",
            "Reacting panel regions and gas/solid radiation coupling have not been generated.",
        ],
        "physics_gate": "G1",
    },
    "fm_global_rack_storage_suppression": {
        "source_facts": {
            "geometry_and_boundaries": "2×6×3 commodity rack, 0.15 m flues, ceiling and sprinkler layout from the local Ren et al. paper/seed",
            "initial_conditions": "ambient values and ignition details are only partly represented in the seed",
            "materials_and_pyrolysis": "Ren-derived single-gas cardboard and wood parameter entries exist in the prepFOAM library",
            "combustion_and_radiation": "approximate CH4 pyrolysate mapping; several condensed-phase heats are not mapped by the current writer",
            "turbulence": "not uniquely mapped from the paper",
            "suppression": "two scheduled demo sprays exist, but measured droplet distribution, RTI activation, film/runoff, wetting and suppression feedback are not reproduced",
            "ignition_or_hrr": "localized initial hot region exists; no authoritative time-dependent burner/source mapping",
            "gravity_environment_units": "z vertical; SI units",
            "control": "target experimental duration cannot be fixed from a raw public time series in the repository",
            "experiments": "paper figures describe HRR/sprinkler/wetting outputs; no public machine-readable raw time series was located",
        },
        "sources": [
            "database/fm_global_rack_storage_suppression/raw/Ren et al. - 2017 - Large-scale fire suppression modeling of corrugated cardboard boxes on wood pallets in rack-storage.pdf",
            "database/fm_global_rack_storage_suppression/seed.json",
        ],
        "implementation": "Geometry, targeted mesh, approximate material assignments, scheduled spray metadata and monitors exist.",
        "limitations": [
            "Coupled cardboard/wood solid regions are not built in the run copy.",
            "Scheduled demo sprays are not a validated RTI/droplet/film suppression model.",
            "No raw experimental time series or scientifically sourced acceptance criterion is available.",
        ],
        "physics_gate": "G1",
    },
    "fm_datacenter_smoke_transport": {
        "source_facts": {
            "geometry_and_boundaries": "raised-floor and ceiling-plenum room with cabinets, ducts, screens and leaks",
            "initial_conditions": "FDS run starts at -20 s and ends at 200 s",
            "materials_and_pyrolysis": "inert gypsum, steel, aluminum, plexiglass and wood thermal properties are listed",
            "combustion_and_radiation": "propylene burner with a 0–5 s ramp",
            "turbulence": "source FDS model does not uniquely prescribe an OpenFOAM LES closure",
            "suppression": "none",
            "ignition_or_hrr": "propylene source; source flow/chemistry must be mapped from the full FDS input",
            "gravity_environment_units": "forced ventilation, z vertical, SI units",
            "control": "T_BEGIN=-20 s, T_END=200 s; fan volume flow=3.769538618 m3/s",
            "experiments": "velocity components, pressure, smoke concentration and detector response",
        },
        "sources": [
            "database/fm_datacenter_smoke_transport/model_reference/fds/FDS_Input_Files/FM_Datacenter_Low_C3H6_SF.fds",
            "database/fm_datacenter_smoke_transport/raw/firemodels_exp/fm_datacenter_veltest_low.csv",
            "database/fm_datacenter_smoke_transport/raw/firemodels_exp/fm_smoke_pres_exp.csv",
        ],
        "implementation": "Geometry, repaired targeted mesh and detector probe locations exist.",
        "limitations": [
            "Fan, HVAC leak network and screen/porous pressure-loss mappings are absent.",
            "Propylene combustion and smoke/detector response are not generated.",
            "Generic material assignments remain pending region meshes.",
        ],
        "physics_gate": "G1",
    },
    "iso_9705_room_corner_fire": {
        "source_facts": {
            "geometry_and_boundaries": "room, door and collection hood represented by the ISONG3 source input",
            "initial_conditions": "source-model ambient defaults unless explicitly given",
            "materials_and_pyrolysis": "two-layer K-LITE HTZ/gypsum walls, steel/K-LITE sheet and concrete; K-LITE has temperature-dependent k and cp",
            "combustion_and_radiation": "methane, two simple chemistry reactions, radiative fraction 0 in the FDS reference",
            "turbulence": "source FDS model does not uniquely prescribe an OpenFOAM LES closure",
            "suppression": "none",
            "ignition_or_hrr": "methane mass flux 0.0196 kg/(m2 s) multiplied by a 17-point 0–4335 s ramp",
            "gravity_environment_units": "open hood/room boundaries, z vertical, SI units",
            "control": "T_END=4500 s; device interval 20 s; HRR interval 10 s",
            "experiments": "O2/CO2/CO/CH4, temperatures, heat fluxes and HRR",
        },
        "sources": [
            "database/iso_9705_room_corner_fire/model_reference/fds/FDS_Input_Files/ISONG3.fds",
            "database/iso_9705_room_corner_fire/raw/firemodels_exp/ISONG3.csv",
        ],
        "implementation": "Geometry, repaired targeted mesh and 22 monitor points exist.",
        "limitations": [
            "The 17-point methane mass-flux ramp is not supported by current source actions.",
            "Multilayer, temperature-dependent wall conduction is not generated.",
            "Hood extraction/species measurement mapping is incomplete.",
        ],
        "physics_gate": "G1",
    },
    "lithium_ion_battery_fire": {
        "source_facts": {
            "geometry_and_boundaries": "battery module/open enclosure is a prepFOAM interpretation of the review/article material",
            "initial_conditions": "not fully specified for one reproducible test",
            "materials_and_pyrolysis": "no complete cell-resolved thermal-runaway reaction network is supplied",
            "combustion_and_radiation": "reported vent-gas species and aggregate HRR ranges do not define a unique boundary condition",
            "turbulence": "not specified for one selected validation experiment",
            "suppression": "none in the selected seed",
            "ignition_or_hrr": "heater trigger is described, but time-dependent vent mass flow, temperature, velocity, direction and composition are incomplete",
            "gravity_environment_units": "z vertical; SI units where reported",
            "control": "no uniquely defined target duration for a selected test",
            "experiments": "article reports aggregate HRR, temperature, propagation and species measurements for multiple configurations",
        },
        "sources": [
            "database/lithium_ion_battery_fire/raw/PMC10332131.xml",
            "database/lithium_ion_battery_fire/seed.json",
        ],
        "implementation": "Geometry, targeted mesh and four monitor points exist.",
        "limitations": [
            "No single experiment/configuration has a complete reproducible vent boundary condition.",
            "Toxic species and cell-to-cell thermal-runaway propagation are unsupported.",
            "No raw machine-readable experimental series is mapped.",
        ],
        "physics_gate": "G1",
    },
}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-id", required=True)
    args = parser.parse_args()
    run_root = RUNS_ROOT / args.run_id
    medium_summary = {
        row["case_id"]: row for row in load_json(run_root / "medium-checkMesh-summary.json", [])
    }
    rows = []
    for definition in CASE_DEFINITIONS:
        case_id = definition["case_id"]
        audit = AUDITS[case_id]
        manifest_path = run_root / case_id / "manifest.json"
        manifest = load_json(manifest_path)
        for source in audit["sources"]:
            if not (PROJECT_ROOT / source).exists():
                raise FileNotFoundError(source)
        audit_record = {
            "schema": "prepfoam-benchmark-physics-audit-v1",
            "generated_at": now(),
            "case_id": case_id,
            "evidence_classification": {
                "source_facts": "directly verified in the listed repository sources",
                "implementation": "directly verified from the run copy and workflow sidecar",
                "limitations": "directly observed missing mappings or conservative inference from the source-to-writer gap",
            },
            **audit,
        }
        audit_path = run_root / case_id / "physics-audit.json"
        audit_path.write_text(json.dumps(audit_record, indent=2) + "\n")
        mesh = medium_summary[case_id]
        if mesh["assessment"] not in {"pass", "pass_with_documented_warnings"}:
            raise RuntimeError("medium mesh is not startup acceptable: {}".format(case_id))
        manifest["gates"]["G1"] = {
            "status": "passed_with_documented_warnings" if mesh["failed_checks"] else "passed",
            "evidence": str((run_root / case_id / "logs" / "medium-checkMesh-full.log").relative_to(PROJECT_ROOT)),
            "warnings": ["concave_cells"] if mesh["concave_cells"] else [],
        }
        manifest["physics_configuration"]["audit"] = str(audit_path.relative_to(PROJECT_ROOT))
        manifest["known_limitations"] = audit["limitations"]
        if audit["physics_gate"] == "G1":
            manifest["gates"]["G2"] = {
                "status": "blocked",
                "reason": audit["limitations"][0],
                "evidence": str(audit_path.relative_to(PROJECT_ROOT)),
            }
            manifest["gates"]["G3"] = {"status": "not_attempted_due_to_G2_block"}
            manifest["gates"]["G4"] = {"status": "not_attempted_due_to_G2_block"}
            manifest["gates"]["G5"] = {
                "status": "not_attempted_due_to_G2_block" if definition["experiments"] else "blocked",
                "data_status": "available_unmapped" if definition["experiments"] else "missing_machine_readable_experiment",
                "evidence": str(audit_path.relative_to(PROJECT_ROOT)),
            }
            manifest["highest_level"] = "G1"
        manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
        rows.append({
            "case_id": case_id,
            "physics_gate_supported": audit["physics_gate"],
            "current_highest_level": manifest["highest_level"],
            "medium_cells": mesh["cells"],
            "medium_mesh_assessment": mesh["assessment"],
            "main_blocker": audit["limitations"][0],
            "audit": str(audit_path.relative_to(PROJECT_ROOT)),
        })
    (run_root / "physics-audit-summary.json").write_text(json.dumps(rows, indent=2) + "\n")
    with (run_root / "physics-audit-summary.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(json.dumps(rows, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
