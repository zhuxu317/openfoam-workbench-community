#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from benchmark_rank_scheduler import physical_core_count, rank_limit

if __package__:
    from . import tool_locations
else:
    import tool_locations


PROJECT_ROOT = Path(__file__).resolve().parents[1]
CASES_ROOT = PROJECT_ROOT / "data" / "cases"
RUNS_ROOT = PROJECT_ROOT / "benchmark_runs"
OPENFOAM_BASHRC = tool_locations.openfoam_bashrc()


CASE_DEFINITIONS = [
    {
        "case_id": "steckler_compartment_fire",
        "generated_case": "benchmark_steckler_test11",
        "database": "database/steckler_compartment_fire",
        "solver": "fireFoam",
        "physics_goal": "ventilation-controlled methane compartment fire with heat-conducting inert walls",
        "target_time_s": 1800.0,
        "reference_input": "model_reference/fds/FDS_Input_Files/Steckler_011.fds",
        "experiments": ["raw/firemodels_exp/Steckler_Test_11.csv", "raw/firemodels_exp/Steckler_Test_11_layer.csv"],
        "comparison": ["door temperature profile", "door bidirectional velocity profile", "layer height", "upper-layer temperature"],
        "metrics": ["bias", "MAE", "normalized RMSE"],
        "refinement": ["door opening", "burner", "ceiling layer", "thermocouple and velocity traverses"],
        "medium_mesh": {
            "cell_size": 0.20,
            "boxes": [
                ["burner_and_plume", [-0.45, -0.45, -0.10], [0.45, 0.45, 1.60], 3],
                ["doorway", [-0.50, -1.95, 0.00], [0.50, -1.15, 2.20], 2],
                ["upper_layer", [-1.40, -1.40, 1.35], [1.40, 1.40, 2.20], 2],
            ],
        },
        "blocker": "Generated coarse mesh omits the intended methane burner patch; wall conduction is not yet represented by a solid region.",
    },
    {
        "case_id": "mccaffrey_buoyant_plume",
        "generated_case": "benchmark_mccaffrey_21p7kw",
        "database": "database/mccaffrey_buoyant_plume",
        "solver": "fireFoam",
        "physics_goal": "21.7 kW natural-gas buoyant plume in an open environment",
        "target_time_s": 30.0,
        "reference_input": "model_reference/fds/FDS_Input_Files/McCaffrey_22_kW_21.fds",
        "experiments": ["raw/firemodels_exp/McCaffrey_22kW.csv", "raw/macfp/Experimental_Data/McCaffrey_Correlation_Temperature.csv", "raw/macfp/Experimental_Data/McCaffrey_Correlation_Velocity.csv"],
        "comparison": ["centerline excess temperature versus height", "centerline axial velocity versus height"],
        "metrics": ["bias", "MAE", "normalized RMSE"],
        "refinement": ["0.3 m burner", "plume centerline", "near-source continuous flame region"],
        "medium_mesh": {
            "cell_size": 0.18,
            "boxes": [
                ["burner_near_field", [-0.30, -0.30, -0.10], [0.30, 0.30, 0.60], 3],
                ["plume_centerline", [-0.50, -0.50, 0.00], [0.50, 0.50, 3.10], 2],
            ],
        },
        "blocker": "Current mesh is very coarse; exact methane boundary/source and radiation treatment must be written before a credible comparison.",
    },
    {
        "case_id": "pmma_solid_pyrolysis",
        "generated_case": "benchmark_pmma_gasification_q50",
        "database": "database/pmma_solid_pyrolysis",
        "solver": "fireFoam",
        "physics_goal": "anaerobic 50 kW/m2 black-PMMA gasification with reacting solid kinetics",
        "target_time_s": None,
        "reference_input": "raw/matl-db/Material_Properties/2021/MaCFP_PMMA_UMD.json",
        "experiments": ["raw/matl-db/Validation_Data"],
        "comparison": ["mass-loss-rate history", "remaining mass", "surface temperature", "back temperature"],
        "metrics": ["bias", "MAE", "normalized RMSE", "peak error", "time-to-peak error"],
        "refinement": ["PMMA depth direction", "irradiated face", "sample-edge thermal gradients"],
        "medium_mesh": {
            "cell_size": 0.04,
            "boxes": [
                ["pmma_sample", [-0.09, -0.09, 0.52], [0.09, 0.09, 0.62], 3],
                ["heater_sample_gap", [-0.18, -0.18, 0.52], [0.18, 0.18, 1.05], 2],
            ],
        },
        "blocker": "The generated case has no mapped solid region or external-radiation boundary; target duration and exact validation replicate must be selected from the source dataset.",
    },
    {
        "case_id": "nist_parallel_panel_flame_spread",
        "generated_case": "benchmark_nist_parallel_panel_pmma",
        "database": "database/nist_parallel_panel_flame_spread",
        "solver": "fireFoam",
        "physics_goal": "two-way PMMA pyrolysis, gas combustion, radiation feedback, and vertical flame spread",
        "target_time_s": 600.0,
        "reference_input": "model_reference/fds/FDS_Input_Files/PMMA_60_kW_2_cm.fds",
        "experiments": ["raw/firemodels_exp/Test2_PMMA_R2.csv", "raw/macfp/Experimental_Data/PMMA_HRR_qrad_R6.csv", "raw/macfp/Experimental_Data/PMMA_heatflux.csv"],
        "comparison": ["total HRR", "panel heat-flux profile", "wall temperature", "flame-front height"],
        "metrics": ["bias", "MAE", "normalized RMSE", "peak HRR error", "front-height error"],
        "refinement": ["0.30 m panel gap", "temporary line burner", "gas-solid interfaces", "flame-spread front"],
        "medium_mesh": {
            "cell_size": 0.22,
            "boxes": [
                ["panel_gap", [-0.40, -0.25, 0.00], [0.40, 0.25, 2.70], 2],
                ["ignition_region", [-0.40, -0.25, 0.00], [0.40, 0.25, 0.70], 3],
            ],
        },
        "blocker": "Generated surface mesh has no reacting PMMA solid regions or temporary 60 kW propane burner schedule.",
    },
    {
        "case_id": "fm_global_rack_storage_suppression",
        "generated_case": "benchmark_fm_rack_2x6x3",
        "database": "database/fm_global_rack_storage_suppression",
        "solver": "fireFoam",
        "physics_goal": "rack-storage commodity fire with pyrolysis, sprinkler RTI, spray, film, wetting, and suppression",
        "target_time_s": None,
        "reference_input": "raw/Ren et al. - 2017 - Large-scale fire suppression modeling of corrugated cardboard boxes on wood pallets in rack-storage.pdf",
        "experiments": [],
        "comparison": ["HRR", "sprinkler activation times", "surface wetness", "film flux", "ceiling temperature and radial velocity"],
        "metrics": ["peak error", "activation-time error", "time-history normalized RMSE"],
        "refinement": ["commodity surfaces", "0.15 m flues", "corner ignition", "ceiling jet", "sprinkler cones and impingement"],
        "medium_mesh": {
            "cell_size": 0.45,
            "boxes": [
                ["rack_and_flues", [-3.90, -1.55, 0.00], [3.90, 1.55, 4.50], 2],
                ["plume", [-4.00, -2.00, 3.80], [4.00, 2.00, 7.00], 2],
                ["ceiling_jet_sprinklers", [-4.00, -3.00, 6.50], [4.00, 3.00, 8.20], 2],
            ],
        },
        "blocker": "No public raw time series was located; measured droplet profile, coupled commodity solid regions, film/runoff feedback, and a target duration remain incomplete.",
    },
    {
        "case_id": "fm_datacenter_smoke_transport",
        "generated_case": "benchmark_fm_datacenter_78ach",
        "database": "database/fm_datacenter_smoke_transport",
        "solver": "fireFoam",
        "physics_goal": "78 ACH forced-flow data-center smoke transport with porous racks and detector sampling",
        "target_time_s": 200.0,
        "reference_input": "model_reference/fds/FDS_Input_Files/FM_Datacenter_Low_C3H6_SF.fds",
        "experiments": ["raw/firemodels_exp/fm_datacenter_veltest_low.csv", "raw/firemodels_exp/fm_smoke_pres_exp.csv", "raw/firemodels_exp/fm_exp.csv"],
        "comparison": ["three-component velocity", "pressure drop", "soot concentration", "detector response time"],
        "metrics": ["vector bias", "MAE", "normalized RMSE", "time-to-threshold error"],
        "refinement": ["perforated floor", "cabinet passages", "smoke source", "detector sampling locations", "plenum interfaces"],
        "medium_mesh": {
            "cell_size": 0.38,
            "boxes": [
                ["occupied_aisles", [-3.40, -1.60, 0.80], [3.40, 1.60, 3.35], 2],
                ["smoke_source_path", [-2.25, -1.25, 0.90], [-1.45, -0.45, 3.30], 3],
                ["ceiling_detector_plane", [-3.50, -2.20, 3.60], [3.50, 2.20, 4.25], 2],
            ],
        },
        "blocker": "Generated mesh omits the propylene source patch and does not encode 78 ACH forced flow, porous resistance, leakage, or detector optical response.",
    },
    {
        "case_id": "iso_9705_room_corner_fire",
        "generated_case": "benchmark_iso9705_nist_ng3",
        "database": "database/iso_9705_room_corner_fire",
        "solver": "fireFoam",
        "physics_goal": "NIST ISONG3 methane room-corner fire with measured ramp, compartment flow, and hood",
        "target_time_s": 4500.0,
        "reference_input": "model_reference/fds/FDS_Input_Files/ISONG3.fds",
        "experiments": ["raw/firemodels_exp/ISONG3.csv"],
        "comparison": ["species histories", "gas temperature", "heat flux", "integrated HRR", "soot"],
        "metrics": ["bias", "MAE", "normalized RMSE", "peak error", "time-to-threshold error"],
        "refinement": ["corner methane burner", "doorway bidirectional flow", "upper layer", "hood and sampling locations"],
        "medium_mesh": {
            "cell_size": 0.22,
            "boxes": [
                ["burner_plume", [0.45, 1.05, 0.00], [1.95, 2.55, 2.50], 2],
                ["burner_near_field", [0.60, 1.20, 0.00], [1.80, 2.40, 0.80], 3],
                ["doorway", [0.55, -0.35, 0.00], [1.85, 0.40, 2.40], 2],
                ["hood_sampling", [0.20, -3.40, 2.30], [2.20, -0.05, 3.60], 2],
            ],
        },
        "blocker": "The 4500 s measured fuel ramp and heat-conducting lining are not represented in current generated dictionaries.",
    },
    {
        "case_id": "lithium_ion_battery_fire",
        "generated_case": "benchmark_battery_module_event",
        "database": "database/lithium_ion_battery_fire",
        "solver": "fireFoam",
        "physics_goal": "battery thermal-runaway vent, jet flame, toxic species, and propagation",
        "target_time_s": None,
        "reference_input": "raw/PMC10332131.xml",
        "experiments": [],
        "comparison": ["cell and module temperature", "runaway onset", "propagation delay", "HF/CO", "jet-flame length", "radiative heat flux"],
        "metrics": ["peak error", "onset-time error", "propagation-delay error"],
        "refinement": ["trigger cell", "vent jet", "neighbor cells", "near-field thermocouples and heat-flux gauges"],
        "medium_mesh": {
            "cell_size": 0.28,
            "boxes": [
                ["battery_module", [-0.55, -0.45, 0.60], [0.55, 0.45, 1.35], 3],
                ["vent_jet", [-0.40, -0.40, 0.80], [0.40, 0.40, 2.80], 3],
                ["near_field", [-1.00, -0.80, 0.50], [1.00, 0.80, 2.90], 2],
            ],
        },
        "blocker": "The article does not provide a complete time-dependent vent mass flow, temperature, velocity, direction, and species boundary condition; a reactive validation solve is not scientifically defined.",
    },
]


def now():
    return datetime.now(timezone.utc).isoformat()


def load_json(path, default=None):
    try:
        return json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return {} if default is None else default


def sha256_file(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def hash_paths(paths, root):
    digest = hashlib.sha256()
    files = sorted(path for path in paths if path.is_file())
    for path in files:
        digest.update(path.relative_to(root).as_posix().encode())
        digest.update(bytes.fromhex(sha256_file(path)))
    return digest.hexdigest(), len(files)


def git_environment():
    try:
        commit = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=str(PROJECT_ROOT), text=True
        ).strip()
        dirty = bool(subprocess.check_output(
            ["git", "status", "--porcelain"], cwd=str(PROJECT_ROOT), text=True
        ).strip())
    except (OSError, subprocess.CalledProcessError):
        commit, dirty = "unknown", None
    return commit, dirty


def software_environment():
    commit, dirty = git_environment()
    mpi = subprocess.check_output(["mpirun", "--version"], text=True).splitlines()[0]
    openfoam_root = OPENFOAM_BASHRC.parents[1]
    try:
        openfoam_commit = subprocess.check_output(
            ["git", "-C", str(openfoam_root), "rev-parse", "HEAD"],
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
    except (OSError, subprocess.CalledProcessError):
        openfoam_commit = None
    firefoam_binary = (
        openfoam_root / "platforms/linux64GccDPInt32Opt/bin/fireFoam"
    )
    source_roots = [
        PROJECT_ROOT / "backend",
        PROJECT_ROOT / "frontend" / "src",
        PROJECT_ROOT / "scripts",
        PROJECT_ROOT / "tests",
        PROJECT_ROOT / "openfoam",
        PROJECT_ROOT / "vscode-extension" / "src",
    ]
    source_paths = []
    for root in source_roots:
        if root.is_dir():
            source_paths.extend(
                path for path in root.rglob("*")
                if path.is_file()
                and not any(part in {"__pycache__", "node_modules", "dist"} for part in path.parts)
            )
    source_hash, source_file_count = hash_paths(source_paths, PROJECT_ROOT)
    return {
        "captured_at": now(),
        "os": platform.platform(),
        "python": platform.python_version(),
        "cpu_logical": os.cpu_count(),
        "cpu_physical": physical_core_count(),
        "openfoam": {
            "version": "v2206",
            "api": "2206",
            "root": str(openfoam_root),
            "commit": openfoam_commit,
            "commit_note": None if openfoam_commit else "vendor installation is not a Git checkout",
            "bashrc": str(OPENFOAM_BASHRC),
            "fireFoam": str(firefoam_binary),
            "fireFoam_sha256": sha256_file(firefoam_binary) if firefoam_binary.is_file() else None,
        },
        "mpi": mpi,
        "prepfoam_commit": commit,
        "prepfoam_worktree_dirty": dirty,
        "prepfoam_source_tree_sha256": source_hash,
        "prepfoam_source_tree_file_count": source_file_count,
        "rank_limit": rank_limit(),
        "omp_num_threads": 1,
    }


def ignore_run_artifacts(directory, names):
    ignored = []
    for name in names:
        if name in {"VTK", "meshVTK", "postProcessing"} or name.startswith("processor"):
            ignored.append(name)
        elif re.fullmatch(r"(?:\d+(?:\.\d+)?|\.\d+)", name) and name != "0":
            ignored.append(name)
        elif name in {"log.solver.txt", "log.prepareValidate.txt"}:
            ignored.append(name)
    return ignored


def relocate_sidecar(case):
    path = case / ".viscfd_metadata.json"
    metadata = load_json(path)
    workflow = metadata.get("workflow") or {}
    geometry = workflow.get("geometry") or {}
    if not geometry:
        return
    geometry["case_path"] = str(case)
    geometry["mesh_path"] = str(case / "constant" / "polyMesh")
    params = geometry.get("params") or {}
    if params.get("scad_path"):
        params["scad_path"] = str(case / "freeform.scad")
    path.write_text(json.dumps(metadata, indent=2) + "\n")


def copy_variant(source, destination):
    if destination.exists():
        raise FileExistsError("refusing to overwrite existing run variant: {}".format(destination))
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(source, destination, ignore=ignore_run_artifacts)
    relocate_sidecar(destination)


def replace_fluid_mesh(destination, migrated_variant):
    source_mesh = migrated_variant / "constant" / "polyMesh"
    if not source_mesh.is_dir():
        raise FileNotFoundError("missing migration polyMesh: {}".format(source_mesh))
    target_mesh = destination / "constant" / "polyMesh"
    if target_mesh.exists():
        shutil.rmtree(target_mesh)
    shutil.copytree(source_mesh, target_mesh)

    source_sidecar = load_json(migrated_variant / ".viscfd_metadata.json")
    target_sidecar_path = destination / ".viscfd_metadata.json"
    target_sidecar = load_json(target_sidecar_path)
    source_geometry = ((source_sidecar.get("workflow") or {}).get("geometry") or {})
    target_geometry = ((target_sidecar.get("workflow") or {}).get("geometry") or {})
    source_params = source_geometry.get("params") or {}
    target_params = target_geometry.setdefault("params", {})
    for key in (
        "cell_size", "surface_levels", "refinement_boxes", "mesh_quality",
        "mesh_strategy", "n_cells_between_levels", "min_refinement_cells",
    ):
        if key in source_params:
            target_params[key] = source_params[key]
    for key in ("nodes", "tets"):
        if key in source_geometry:
            target_geometry[key] = source_geometry[key]
    target_sidecar_path.write_text(json.dumps(target_sidecar, indent=2) + "\n")
    relocate_sidecar(destination)


def tree_record(path, root):
    digest, count = hash_paths(path.rglob("*"), path)
    return {
        "path": str(path.relative_to(root)),
        "sha256_tree": digest,
        "file_count": count,
    }


def reference_record(database, relative):
    path = database / relative
    if not path.exists():
        return {"path": str(path.relative_to(PROJECT_ROOT)), "exists": False}
    if path.is_dir():
        digest, count = hash_paths(path.rglob("*"), path)
        return {
            "path": str(path.relative_to(PROJECT_ROOT)), "exists": True,
            "kind": "directory", "sha256_tree": digest, "file_count": count,
        }
    return {
        "path": str(path.relative_to(PROJECT_ROOT)), "exists": True,
        "kind": "file", "bytes": path.stat().st_size, "sha256": sha256_file(path),
    }


def mesh_metadata(sidecar):
    geometry = ((sidecar.get("workflow") or {}).get("geometry") or {})
    params = geometry.get("params") or {}
    quality = params.get("mesh_quality") or {}
    metrics = quality.get("metrics") or {}
    return {
        "cells": metrics.get("n_cells", geometry.get("tets")),
        "points": metrics.get("n_points", geometry.get("nodes")),
        "max_non_orthogonality": metrics.get("max_non_ortho"),
        "average_non_orthogonality": metrics.get("avg_non_ortho"),
        "max_skewness": metrics.get("max_skewness"),
        "concave_cells": metrics.get("n_concave"),
        "failed_checks": metrics.get("n_failed_checks"),
        "check_mode": quality.get("check_mode"),
        "quality_severity": quality.get("severity"),
        "base_cell_size_m": params.get("cell_size"),
        "surface_levels": params.get("surface_levels", {}),
        "refinement_boxes": params.get("refinement_boxes", []),
        "generation_timing_s": quality.get("stage_timings", {}),
    }


def _number(pattern, text, cast=float):
    match = re.search(pattern, text, re.MULTILINE)
    return cast(match.group(1)) if match else None


def parse_check_mesh_log(path):
    text = path.read_text(errors="replace")
    failed_checks = _number(r"Failed\s+(\d+)\s+mesh checks", text, int)
    if failed_checks is None and "Mesh OK." in text:
        failed_checks = 0
    metrics = {
        "log": str(path),
        "cells": _number(r"^\s*cells:\s+(\d+)", text, int),
        "points": _number(r"^\s*points:\s+(\d+)", text, int),
        "hexahedra": _number(r"^\s*hexahedra:\s+(\d+)", text, int),
        "polyhedra": _number(r"^\s*polyhedra:\s+(\d+)", text, int),
        "max_aspect_ratio": _number(r"Max aspect ratio =\s*([0-9.eE+-]+)", text),
        "max_non_orthogonality": _number(r"Mesh non-orthogonality Max:\s*([0-9.eE+-]+)", text),
        "average_non_orthogonality": _number(r"average:\s*([0-9.eE+-]+)", text),
        "max_skewness": _number(r"Max skewness =\s*([0-9.eE+-]+)", text),
        "minimum_determinant": _number(r"Cell determinant .*?minimum:\s*([0-9.eE+-]+)", text),
        "concave_cells": _number(r"Concave cells .*?number of cells:\s*(\d+)", text, int) or 0,
        "small_determinant_cells": _number(r"Cells with small determinant .*?number of cells:\s*(\d+)", text, int) or 0,
        "failed_checks": failed_checks,
        "mesh_ok_literal": "Mesh OK." in text,
        "nonstandard_edge_connectivity": "non-standard edge connectivity" in text,
    }
    cells = metrics["cells"] or 0
    metrics["concave_fraction"] = metrics["concave_cells"] / cells if cells else None
    fatal_patterns = {
        "negative_volume": r"negative volume|negative cell volume",
        "zero_area_face": r"zero or negative face area",
        "open_cells": r"cells with face sum .* not closed",
        "multiple_regions": r"Number of regions:\s*([2-9]|\d{2,})",
    }
    metrics["fatal_findings"] = [
        name for name, pattern in fatal_patterns.items() if re.search(pattern, text, re.IGNORECASE)
    ]
    warnings = []
    if metrics["concave_cells"]:
        warnings.append("concave_cells")
    if metrics["small_determinant_cells"]:
        warnings.append("small_determinant_cells")
    if metrics["nonstandard_edge_connectivity"]:
        warnings.append("nonstandard_edge_connectivity")
    metrics["warnings"] = warnings
    metrics["startup_acceptable"] = not metrics["fatal_findings"] and not metrics["small_determinant_cells"]
    if metrics["failed_checks"] == 0:
        metrics["assessment"] = "pass"
    elif metrics["startup_acceptable"]:
        metrics["assessment"] = "pass_with_documented_warnings"
    else:
        metrics["assessment"] = "fail_before_solver_start"
    return metrics


def record_mesh_checks(run_id, variant):
    run_root = RUNS_ROOT / run_id
    rows = []
    for definition in CASE_DEFINITIONS:
        case_root = run_root / definition["case_id"]
        manifest_path = case_root / "manifest.json"
        manifest = load_json(manifest_path)
        log_path = case_root / "logs" / "{}-checkMesh-full.log".format(variant)
        if not log_path.is_file():
            raise FileNotFoundError("missing controlled checkMesh log: {}".format(log_path))
        check = parse_check_mesh_log(log_path)
        mesh = manifest["mesh_variants"][variant]
        mesh["check_mesh"] = check
        mesh["status"] = "checked_{}".format(check["assessment"])
        if variant == "baseline":
            gate = manifest["gates"]["G1"]
            gate["status"] = "passed" if check["startup_acceptable"] else "failed"
            gate["evidence"] = str(log_path.relative_to(PROJECT_ROOT))
            manifest["highest_level"] = "G1" if check["startup_acceptable"] else "G0"
        manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
        rows.append({
            "case_id": definition["case_id"],
            "variant": variant,
            "cells": check["cells"],
            "failed_checks": check["failed_checks"],
            "concave_cells": check["concave_cells"],
            "small_determinant_cells": check["small_determinant_cells"],
            "max_non_orthogonality": check["max_non_orthogonality"],
            "max_skewness": check["max_skewness"],
            "assessment": check["assessment"],
        })
    output = run_root / "{}-checkMesh-summary.csv".format(variant)
    with output.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    (run_root / "{}-checkMesh-summary.json".format(variant)).write_text(
        json.dumps(rows, indent=2) + "\n"
    )
    print(json.dumps(rows, indent=2))


def physics_audit(case, sidecar):
    zero = sorted(path.name for path in (case / "0").glob("*") if path.is_file()) if (case / "0").is_dir() else []
    constant = []
    if (case / "constant").is_dir():
        constant = sorted(
            path.relative_to(case / "constant").as_posix()
            for path in (case / "constant").rglob("*")
            if path.is_file() and "polyMesh" not in path.parts and "triSurface" not in path.parts
        )
    workflow = sidecar.get("workflow") or {}
    return {
        "zero_fields": zero,
        "constant_dictionaries": constant,
        "solver_config": workflow.get("solverConfig"),
        "initial_conditions": workflow.get("initial"),
        "boundary_labels": workflow.get("labels", []),
        "material_assignments": (workflow.get("materials") or {}).get("assignments", []),
        "suppression": workflow.get("suppression"),
        "sources": workflow.get("sources", []),
        "monitors": workflow.get("monitors", {}),
        "g2_ready": bool(zero and any("thermophysicalProperties" in value for value in constant)),
    }


def make_case_manifest(definition, run_root, environment, migration_root=None):
    source = CASES_ROOT / definition["generated_case"]
    database = PROJECT_ROOT / definition["database"]
    if not source.is_dir():
        raise FileNotFoundError("missing generated Benchmark case: {}".format(source))
    case_root = run_root / definition["case_id"]
    baseline = case_root / "baseline"
    medium = case_root / "medium"
    copy_variant(source, baseline)
    copy_variant(source, medium)
    medium_migration = None
    if migration_root is not None:
        migrated_variant = migration_root / definition["case_id"] / "medium"
        replace_fluid_mesh(medium, migrated_variant)
        medium_migration = {
            "policy": "mesh-only migration; final source dictionaries and workflow retained",
            "source_run": str(migration_root.relative_to(PROJECT_ROOT)),
            "source_variant": str(migrated_variant.relative_to(PROJECT_ROOT)),
            "source_mesh": tree_record(migrated_variant / "constant" / "polyMesh", PROJECT_ROOT),
            "copied_mesh": tree_record(medium / "constant" / "polyMesh", PROJECT_ROOT),
        }
        if medium_migration["source_mesh"]["sha256_tree"] != medium_migration["copied_mesh"]["sha256_tree"]:
            raise RuntimeError("medium mesh migration hash mismatch for {}".format(definition["case_id"]))

    sidecar = load_json(source / ".viscfd_metadata.json")
    geometry_paths = [source / "freeform.scad"]
    geometry_paths.extend((source / ".prepfoam" / "geometry").glob("*.stl"))
    geometry_hash, geometry_files = hash_paths(geometry_paths, source)
    input_paths = [path for path in source.rglob("*") if path.is_file()]
    input_paths = [
        path for path in input_paths
        if not any(part in {"polyMesh", "VTK", "meshVTK", "postProcessing"} for part in path.parts)
        and not path.name.startswith("log.")
    ]
    input_hash, input_files = hash_paths(input_paths, source)
    seed = load_json(database / "seed.json")
    source_refs = [reference_record(database, definition["reference_input"])]
    source_refs.extend(reference_record(database, value) for value in definition["experiments"])
    mesh = mesh_metadata(sidecar)
    physics = physics_audit(source, sidecar)
    g1 = bool(mesh.get("cells") and mesh.get("failed_checks") in {None, 0})

    manifest = {
        "schema": "prepfoam-final-benchmark-v2",
        "case_id": definition["case_id"],
        "created_at": now(),
        "source_case": str(source),
        "source_case_input_sha256": input_hash,
        "source_case_input_file_count": input_files,
        "original_case_policy": "read-only; all gates run in this independent run directory",
        "software_versions": environment,
        "geometry": {
            "version_sha256": geometry_hash,
            "file_count": geometry_files,
            "source": "PrepFOAM AI Freeform OpenSCAD and compiled module STL",
            "dimensions": seed.get("geometry_m") or seed.get("geometry") or {},
        },
        "physics_configuration": {
            "intended_solver": definition["solver"],
            "goal": definition["physics_goal"],
            "seed": seed,
            "current_case_audit": physics,
        },
        "mesh_variants": {
            "baseline": {
                "path": str(baseline), "status": "copied_from_final_generated_case",
                "provenance": {
                    "policy": "final generated case copied without time directories or postProcessing",
                    "mesh": tree_record(baseline / "constant" / "polyMesh", PROJECT_ROOT),
                },
                **mesh,
            },
            "medium": {
                "path": str(medium), "status": "migrated_pending_fresh_check",
                "refinement_rationale": definition["refinement"],
                "planned_controls": definition["medium_mesh"],
                "migration": medium_migration,
            },
        },
        "mpi": {
            "global_rank_limit": rank_limit(),
            "physical_core_limit": physical_core_count(),
            "omp_num_threads": 1,
            "planned_mesh_ranks": 16,
            "planned_solver_ranks": 8,
            "scheduler_state": str(RUNS_ROOT / ".rank-scheduler" / "state.json"),
        },
        "time_step_strategy": {
            "startup": "one solver dry-run/real step after full checkMesh",
            "short_transient": "adaptive time step, maxCo <= 0.6, stop on NaN/FPE/time-step collapse",
            "formal": "only after stable short transient; retain model-derived target duration",
        },
        "stop_conditions": {
            "source_target_time_s": definition["target_time_s"],
            "gate_failure": ["dictionary error", "failed checkMesh", "NaN/FPE", "unbounded physical field", "deltaT collapse"],
            "resource": ["global MPI ranks > 64", "unsafe memory/disk", "wall-time guard"],
        },
        "expected_outputs": definition["comparison"],
        "experiment_mapping": {
            "sources": source_refs,
            "quantities": definition["comparison"],
            "time_alignment": "must be fixed per case before viewing simulation comparison",
            "spatial_mapping": "must use source probe/device coordinates; pending per-case audit",
        },
        "comparison_metrics": definition["metrics"],
        "uncertainty": {
            "experimental": "not yet extracted from authoritative source",
            "numerical": "baseline/medium mesh difference required",
            "digitization": "not applicable unless a plot-only source is explicitly digitized",
        },
        "acceptance_criteria": None,
        "acceptance_note": "No scientifically sourced pass/fail tolerance is encoded yet; report metrics without declaring Pass/Fail.",
        "known_limitations": [definition["blocker"]],
        "gates": {
            "G0": {"status": "passed", "evidence": "geometry source and compiled STL copied and hashed"},
            "G1": {"status": "provisional_pass" if g1 else "pending", "evidence": "coarse PrepFOAM mesh metadata; controlled full check pending"},
            "G2": {"status": "passed" if physics["g2_ready"] else "blocked", "evidence": "current dictionary audit"},
            "G3": {"status": "pending"}, "G4": {"status": "pending"},
            "G5": {"status": "pending" if definition["experiments"] else "blocked"},
            "G6": {"status": "not_assessable"},
        },
        "highest_level": "G1" if g1 else "G0",
        "validation_conclusion": "Not Assessable",
        "runs": [],
    }
    case_root.mkdir(parents=True, exist_ok=True)
    (case_root / "source_seed.json").write_text(json.dumps(seed, indent=2) + "\n")
    shutil.copy2(database / "prepfoam_input" / "prompt.txt", case_root / "source_prompt.txt")
    (case_root / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def inventory(run_id, migration_root=None):
    run_root = RUNS_ROOT / run_id
    if run_root.exists():
        existing = [path for path in run_root.iterdir() if path.name != ".rank-scheduler"]
        if existing:
            raise FileExistsError("refusing to overwrite existing run: {}".format(run_root))
    run_root.mkdir(parents=True, exist_ok=True)
    environment = software_environment()
    manifests = [
        make_case_manifest(definition, run_root, environment, migration_root)
        for definition in CASE_DEFINITIONS
    ]
    summary = {
        "schema": "prepfoam-controlled-benchmark-inventory-v1",
        "run_id": run_id,
        "created_at": now(),
        "environment": environment,
        "benchmark_count": len(manifests),
        "cases": [
            {
                "case_id": item["case_id"],
                "manifest": str((run_root / item["case_id"] / "manifest.json").relative_to(PROJECT_ROOT)),
                "highest_level": item["highest_level"],
                "validation": item["validation_conclusion"],
                "main_blocker": item["known_limitations"][0],
            }
            for item in manifests
        ],
    }
    (run_root / "inventory.json").write_text(json.dumps(summary, indent=2) + "\n")
    with (run_root / "inventory.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=["case_id", "manifest", "highest_level", "validation", "main_blocker"])
        writer.writeheader()
        writer.writerows(summary["cases"])
    print(json.dumps(summary, indent=2))


def parser():
    root = argparse.ArgumentParser(description="Create immutable prepFoam Benchmark run inputs and manifests")
    sub = root.add_subparsers(dest="action", required=True)
    command = sub.add_parser("inventory")
    command.add_argument("--run-id", required=True)
    command.add_argument("--migration-root", type=Path)
    checks = sub.add_parser("record-checks")
    checks.add_argument("--run-id", required=True)
    checks.add_argument("--variant", choices=["baseline", "medium", "fine"], required=True)
    return root


def main():
    args = parser().parse_args()
    if args.action == "inventory":
        migration_root = args.migration_root.resolve() if args.migration_root else None
        inventory(args.run_id, migration_root)
    else:
        record_mesh_checks(args.run_id, args.variant)


if __name__ == "__main__":
    main()
