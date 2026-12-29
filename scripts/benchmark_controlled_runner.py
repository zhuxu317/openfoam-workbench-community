#!/usr/bin/env python3
from __future__ import annotations

import argparse
from datetime import datetime
import gzip
import json
import os
import re
import shlex
import shutil
import subprocess
import time
from pathlib import Path
from urllib.parse import quote

import psutil
import requests

from benchmark_rank_scheduler import RankLease, process_alive, update_run_manifest
from benchmark_validation import (
    CASE_DEFINITIONS,
    OPENFOAM_BASHRC,
    PROJECT_ROOT,
    RUNS_ROOT,
    load_json,
    mesh_metadata,
    now,
    copy_variant,
)


def definition(case_id: str) -> dict:
    return next(item for item in CASE_DEFINITIONS if item["case_id"] == case_id)


def event_time_seconds(value: str) -> float:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()


def residual_event_summary(payload: dict) -> dict:
    steps = payload.get("timesteps") or []
    return {
        "status": payload.get("status"),
        "current_time": payload.get("current_time", steps[-1].get("time") if steps else 0),
        "n_steps": payload.get("n_steps", len(steps)),
        "latest_timestep": steps[-1] if steps else None,
    }


def module_surface_levels(case_id: str, case: Path) -> dict:
    sidecar = load_json(case / ".viscfd_metadata.json")
    geometry = ((sidecar.get("workflow") or {}).get("geometry") or {})
    modules = ((geometry.get("params") or {}).get("modules") or [])
    levels = {}
    high_detail_tokens = ("burner", "source", "sample", "battery")
    for module in modules:
        name = module.get("name")
        if not name:
            continue
        if case_id == "pmma_solid_pyrolysis" and any(
            token in name.lower() for token in high_detail_tokens
        ):
            levels[name] = [3, 3]
        else:
            levels[name] = [3, 4] if any(token in name.lower() for token in high_detail_tokens) else [2, 3]
    return levels


def medium_mesh_request(case_id: str, case: Path) -> dict:
    config = definition(case_id)["medium_mesh"]
    sidecar = load_json(case / ".viscfd_metadata.json")
    params = ((((sidecar.get("workflow") or {}).get("geometry") or {}).get("params") or {}))
    return {
        "case_name": case.name,
        "case_path": str(case),
        "cell_size": config["cell_size"],
        "pad_xy": params.get("pad_xy", 1.5),
        "pad_z_bottom": params.get("pad_z_bottom", 0.5),
        "pad_z_top": params.get("pad_z_top", 2.0),
        "surf_lo": 2,
        "surf_hi": 3,
        "nproc": 16,
        "mesh_strategy": "custom",
        "min_refinement_cells": 100,
        "n_cells_between_levels": 3,
        "check_mesh_mode": "full",
        "surface_levels": module_surface_levels(case_id, case),
        "refinement_boxes": [
            {"name": name, "min_corner": lower, "max_corner": upper, "level": level}
            for name, lower, upper, level in config["boxes"]
        ],
    }


def benchmark_solver_request(case_id: str, case: Path) -> dict:
    workflow = load_json(case / ".viscfd_metadata.json").get("workflow") or {}
    mapped_sources = workflow.get("sources") or []
    mapped_physical_model = workflow.get("firePhysicalModel") or None
    common = {
        "case_path": str(case),
        "bootstrap_template": True,
        "n_procs": 1,
        "resume": False,
        "initial": {
            "uniform_defaults": [
                {"field": "T", "value": "293.15"},
                {"field": "U", "value": "(0 0 0)"},
                {"field": "CH4", "value": "0"},
                {"field": "O2", "value": "0.23301"},
                {"field": "N2", "value": "0.76699"},
            ],
            "regions": [],
        },
        "suppression": None,
        "bc_overrides": [],
    }
    if case_id == "mccaffrey_buoyant_plume":
        return {
            **common,
            "control_dict": {
                "application": "fireFoam",
                "start_from": "firstTime",
                "start_time": 0,
                "end_time": 30,
                "delta_t": 0.001,
                "write_control": "adjustableRunTime",
                "write_interval": 1,
                "write_format": "binary",
                "adjust_time_step": True,
                "max_co": 0.5,
                "max_di": 0.25,
                "max_delta_t": 0.01,
            },
            "physical_model": {
                **(mapped_physical_model or {
                    "radiative_fraction": 0.21,
                    "gravity": [0.0, 0.0, -9.81],
                    "provenance": "MaCFP/FDS reference and audited z-up Geometry",
                }),
            },
            "patch_types": {
                "Floor": "wall",
                "Ceiling": "patch",
                "Atmosphere_Open": "patch",
                "Fuel_NaturalGas_BurnerInlet": "patch",
            },
            "sources": mapped_sources,
        }
    if case_id == "steckler_compartment_fire":
        return {
            **common,
            "control_dict": {
                "application": "fireFoam",
                "start_from": "firstTime",
                "start_time": 0,
                "end_time": 1800,
                "delta_t": 0.001,
                "write_control": "adjustableRunTime",
                "write_interval": 10,
                "write_format": "binary",
                "adjust_time_step": True,
                "max_co": 0.5,
                "max_di": 0.25,
                "max_delta_t": 0.02,
            },
            "physical_model": mapped_physical_model or {
                "gravity": [0.0, 0.0, -9.81],
                "provenance": "Steckler_011.fds and audited z-up Geometry",
            },
            "patch_types": {
                "Floor": "wall",
                "Ceiling": "wall",
                "Atmosphere_Open": "patch",
                "Solid_CeramicFiber_RoomShell": "wall",
                "Boundary_Methane_Burner": "patch",
            },
            "sources": mapped_sources,
        }
    raise ValueError("no executable solver request for {}".format(case_id))


def case_headers(case: Path) -> dict:
    return {"X-PrepFoam-Case-Root": quote(str(case), safe="")}


def case_monitors(case: Path) -> dict:
    sidecar = load_json(case / ".viscfd_metadata.json")
    monitors = ((sidecar.get("workflow") or {}).get("monitors") or {})
    return {
        "cross_sections": monitors.get("cross_sections", []),
        "patch_monitors": monitors.get("patch_monitors", []),
        "volume_monitors": monitors.get("volume_monitors", []),
        "cloud_monitors": monitors.get("cloud_monitors", []),
        "derived_fields": monitors.get("derived_fields", []),
        "probes": monitors.get("probes", []),
        "iso_surfaces": monitors.get("iso_surfaces", []),
    }


def matching_process_resources(case: Path) -> dict:
    needle = str(case)
    rss = 0
    read_bytes = 0
    write_bytes = 0
    processes = []
    roots = []
    for process in psutil.process_iter(["pid", "name", "cmdline"]):
        try:
            command = " ".join(process.info.get("cmdline") or [])
            process_cwd = process.cwd()
            if needle in command or process_cwd == str(case):
                roots.append(process)
        except (psutil.NoSuchProcess, psutil.AccessDenied, TypeError):
            continue
    tree = {}
    for root in roots:
        try:
            for process in [root, *root.children(recursive=True)]:
                tree[process.pid] = process
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    for process in tree.values():
        try:
            rss += process.memory_info().rss
            io = process.io_counters()
            if io:
                read_bytes += io.read_bytes
                write_bytes += io.write_bytes
            processes.append({"pid": process.pid, "name": process.name()})
        except (psutil.NoSuchProcess, psutil.AccessDenied, TypeError):
            continue
    return {
        "rss_bytes": rss,
        "read_bytes": read_bytes,
        "write_bytes": write_bytes,
        "processes": processes,
    }


def run_medium_mesh(run_id: str, case_id: str, backend_url: str, timeout: float) -> int:
    case_root = RUNS_ROOT / run_id / case_id
    case = case_root / "medium"
    manifest_path = case_root / "manifest.json"
    manifest = load_json(manifest_path)
    if not manifest:
        raise FileNotFoundError(manifest_path)
    request_body = medium_mesh_request(case_id, case)
    logs = case_root / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    request_path = logs / "medium-mesh-request.json"
    events_path = logs / "medium-mesh-events.jsonl"
    request_path.write_text(json.dumps(request_body, indent=2) + "\n")
    headers = {"X-PrepFoam-Case-Root": quote(str(case), safe="")}
    started_at = now()
    started = time.monotonic()
    peak_rss = 0
    peak_processes = 0
    max_read = 0
    max_write = 0
    last_stage = None
    final = None
    with RankLease(16, "{}-medium-mesh".format(case_id), case, wait_seconds=0) as lease:
        response = requests.post(
            backend_url.rstrip("/") + "/openscad/mesh/start",
            json=request_body,
            headers=headers,
            timeout=60,
        )
        response.raise_for_status()
        job = response.json()
        job_id = job["job_id"]
        while True:
            if time.monotonic() - started > timeout:
                raise TimeoutError("medium mesh exceeded {:.0f}s".format(timeout))
            response = requests.get(
                backend_url.rstrip("/") + "/openscad/mesh/status/{}".format(job_id),
                headers=headers,
                timeout=30,
            )
            response.raise_for_status()
            status = response.json()
            resources = matching_process_resources(case)
            peak_rss = max(peak_rss, resources["rss_bytes"])
            peak_processes = max(peak_processes, len(resources["processes"]))
            max_read = max(max_read, resources["read_bytes"])
            max_write = max(max_write, resources["write_bytes"])
            event = {
                "at": now(),
                "job": status,
                "resource_sample": resources,
                "scheduler_lease_id": lease.lease_id,
            }
            with events_path.open("a") as stream:
                stream.write(json.dumps(event) + "\n")
            stage = status.get("stage")
            if stage != last_stage:
                print("[{}] {} · {}% · {:.1f}s".format(
                    case_id, stage, status.get("progress", 0), status.get("elapsed_seconds", 0)
                ), flush=True)
                last_stage = stage
            if status.get("status") in {"done", "failed"}:
                final = status
                break
            time.sleep(5)
    ended_at = now()
    record = {
        "label": "{}-medium-mesh".format(case_id),
        "kind": "backend_mesh_job",
        "request": str(request_path),
        "events": str(events_path),
        "case_path": str(case),
        "ranks": 16,
        "omp_num_threads": 1,
        "started_at": started_at,
        "ended_at": ended_at,
        "wall_seconds": round(time.monotonic() - started, 3),
        "exit_code": 0 if final and final.get("status") == "done" else 1,
        "job_status": final,
        "max_case_process_rss_kib": peak_rss // 1024,
        "peak_case_process_count": peak_processes,
        "read_bytes_sampled": max_read,
        "write_bytes_sampled": max_write,
        "rank_scheduler_state": str(RUNS_ROOT / ".rank-scheduler" / "state.json"),
    }
    update_run_manifest(manifest_path, record)
    if not final or final.get("status") != "done":
        raise RuntimeError("mesh job failed: {}".format((final or {}).get("error", "unknown")))
    manifest = load_json(manifest_path)
    manifest["mesh_variants"]["medium"].update({
        "status": "generated_pending_controlled_check",
        "actual_controls": request_body,
        **mesh_metadata(load_json(case / ".viscfd_metadata.json")),
    })
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
    print(json.dumps({
        "case_id": case_id,
        "mesh": manifest["mesh_variants"]["medium"],
        "resource_record": record,
    }, indent=2))
    return 0


def reset_failed_medium(run_id: str, case_id: str) -> int:
    case_root = RUNS_ROOT / run_id / case_id
    medium = case_root / "medium"
    archive = case_root / "medium_failed_v1"
    baseline = case_root / "baseline"
    if archive.exists():
        raise FileExistsError("failed medium archive already exists: {}".format(archive))
    if not medium.is_dir() or not baseline.is_dir():
        raise FileNotFoundError("baseline/medium run variants are required")
    medium.rename(archive)
    copy_variant(baseline, medium)
    manifest_path = case_root / "manifest.json"
    manifest = load_json(manifest_path)
    failed = manifest["mesh_variants"].get("medium", {})
    failed["path"] = str(archive)
    failed["status"] = "archived_failed_low_determinant"
    manifest.setdefault("mesh_attempts", []).append(failed)
    manifest["mesh_variants"]["medium"] = {
        "path": str(medium),
        "status": "reset_for_quality_repair",
        "refinement_rationale": definition(case_id)["refinement"],
        "planned_controls": definition(case_id)["medium_mesh"],
        "repair_reason": (
            "medium-v1 contained a cell with determinant < 0.001; reduce the "
            "thin-sample level jump while preserving sample/gap targeting"
        ),
    }
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
    print(json.dumps({"archived": str(archive), "reset": str(medium)}, indent=2))
    return 0


def prepare_case(run_id: str, case_id: str, variant: str, backend_url: str, timeout: float) -> int:
    case_root = RUNS_ROOT / run_id / case_id
    case = case_root / variant
    manifest_path = case_root / "manifest.json"
    manifest = load_json(manifest_path)
    headers = case_headers(case)
    logs = case_root / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    request_body = benchmark_solver_request(case_id, case)
    request_path = logs / "{}-prepare-request.json".format(variant)
    events_path = logs / "{}-prepare-events.jsonl".format(variant)
    request_path.write_text(json.dumps(request_body, indent=2) + "\n")
    started_at = now()
    started = time.monotonic()
    peak_rss = 0
    peak_processes = 0
    material_response = None
    final = None
    with RankLease(1, "{}-{}-prepare".format(case_id, variant), case, wait_seconds=0) as lease:
        if case_id == "steckler_compartment_fire":
            material_request = {
                "case_path": str(case),
                "overwrite_regions": False,
                "assignments": [{
                    "target": "Solid_CeramicFiber_RoomShell",
                    "material_id": "ceramic_fiberboard_steckler",
                    "region": "ceramicFiberRegion",
                    "thickness": 0.013,
                    "layers": 4,
                    "calibration_note": (
                        "NIST Steckler_011.fds INSULATION material and 13 mm FIBER BOARD surface"
                    ),
                }],
            }
            material_path = logs / "{}-material-region-request.json".format(variant)
            material_path.write_text(json.dumps(material_request, indent=2) + "\n")
            response = requests.post(
                backend_url.rstrip("/") + "/materials/build-regions",
                json=material_request,
                headers=headers,
                timeout=900,
            )
            response.raise_for_status()
            material_response = response.json()
            (logs / "{}-material-region-response.json".format(variant)).write_text(
                json.dumps(material_response, indent=2) + "\n"
            )
        response = requests.post(
            backend_url.rstrip("/") + "/solver/prepare",
            json=request_body,
            headers=headers,
            timeout=60,
        )
        response.raise_for_status()
        job_id = response.json()["job_id"]
        last_status = None
        while True:
            if time.monotonic() - started > timeout:
                raise TimeoutError("prepare gate exceeded {:.0f}s".format(timeout))
            response = requests.get(
                backend_url.rstrip("/") + "/solver/status/{}".format(job_id),
                headers=headers,
                timeout=30,
            )
            response.raise_for_status()
            status = response.json()
            resources = matching_process_resources(case)
            peak_rss = max(peak_rss, resources["rss_bytes"])
            peak_processes = max(peak_processes, len(resources["processes"]))
            with events_path.open("a") as stream:
                stream.write(json.dumps({
                    "at": now(), "job": status, "resource_sample": resources,
                    "scheduler_lease_id": lease.lease_id,
                }) + "\n")
            state = status.get("status")
            if state != last_status:
                print("[{}:{}] prepare {}".format(case_id, variant, state), flush=True)
                last_status = state
            if state in {"done", "failed", "not_found"}:
                final = status
                break
            time.sleep(2)
        if final.get("status") == "done":
            monitor_request = {"case_path": str(case), "monitors": case_monitors(case)}
            monitor_path = logs / "{}-monitor-request.json".format(variant)
            monitor_path.write_text(json.dumps(monitor_request, indent=2) + "\n")
            response = requests.post(
                backend_url.rstrip("/") + "/monitor/apply",
                json=monitor_request,
                headers=headers,
                timeout=300,
            )
            response.raise_for_status()
            (logs / "{}-monitor-response.json".format(variant)).write_text(
                json.dumps(response.json(), indent=2) + "\n"
            )
    record = {
        "label": "{}-{}-prepare".format(case_id, variant),
        "kind": "backend_prepare_validate",
        "request": str(request_path),
        "events": str(events_path),
        "case_path": str(case),
        "ranks": 1,
        "omp_num_threads": 1,
        "started_at": started_at,
        "ended_at": now(),
        "wall_seconds": round(time.monotonic() - started, 3),
        "exit_code": 0 if final and final.get("status") == "done" else 1,
        "job_status": final,
        "max_case_process_rss_kib": peak_rss // 1024,
        "peak_case_process_count": peak_processes,
        "material_region": material_response,
    }
    update_run_manifest(manifest_path, record)
    if not final or final.get("status") != "done":
        raise RuntimeError("prepare gate failed: {}".format(final))
    manifest = load_json(manifest_path)
    manifest["physics_configuration"].setdefault("prepared_variants", {})[variant] = {
        "request": request_body,
        "material_region": material_response,
        "monitor_count": len(case_monitors(case)["probes"]),
        "validation_record": str(case / ".prepfoam_validation.json"),
        "prepare_log": str(case / "log.prepareValidate.txt"),
    }
    manifest["gates"]["G2"] = {
        "status": "passed_with_declared_model_limitations",
        "evidence": str(request_path.relative_to(PROJECT_ROOT)),
    }
    manifest["gates"]["G3"] = {
        "status": "passed",
        "evidence": str((case / "log.prepareValidate.txt").relative_to(PROJECT_ROOT)),
    }
    manifest["highest_level"] = "G3"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
    print(json.dumps(record, indent=2))
    return 0


def archive_invalid_gravity(run_id: str, case_id: str, variant: str) -> int:
    if case_id != "mccaffrey_buoyant_plume":
        raise ValueError("the documented invalid-gravity runs only apply to McCaffrey")
    case_root = RUNS_ROOT / run_id / case_id
    case = case_root / variant
    manifest_path = case_root / "manifest.json"
    archive = case_root / "invalid_gravity_evidence" / variant
    archive.mkdir(parents=True, exist_ok=False)

    copied = []
    for relative in (
        "constant/g",
        "log.prepareValidate.txt",
        "log.solver.txt",
        ".prepfoam_physics.json",
        ".prepfoam_validation.json",
        "postProcessing",
    ):
        source = case / relative
        if not source.exists():
            continue
        target = archive / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        if source.is_dir():
            shutil.copytree(source, target)
        else:
            shutil.copy2(source, target)
        copied.append(relative)

    removed = []
    for child in case.iterdir():
        if child.is_dir() and (
            (child.name != "0" and re.fullmatch(r"(?:\d+(?:\.\d*)?|\.\d+)", child.name))
            or child.name.startswith("processor")
            or child.name == "postProcessing"
        ):
            shutil.rmtree(child)
            removed.append(child.name)

    manifest = load_json(manifest_path)
    manifest.setdefault("invalidated_runs", []).append({
        "case_variant": variant,
        "reason": (
            "The inherited tutorial constant/g was (0 -9.8 0), while all prepFOAM "
            "geometry, source, and monitor coordinates use z as vertical. The run is "
            "retained only as negative evidence and is excluded from validation."
        ),
        "archived_at": now(),
        "evidence_path": str(archive.relative_to(PROJECT_ROOT)),
        "copied": copied,
        "removed_generated_directories": sorted(removed),
    })
    manifest["gates"]["G4"] = {
        "status": "invalidated",
        "reason": "gravity axis mismatch; rerun required with g=(0 0 -9.81)",
        "evidence": str(archive.relative_to(PROJECT_ROOT)),
    }
    manifest["highest_level"] = "G3"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
    print(json.dumps({
        "archived": str(archive),
        "copied": copied,
        "removed_generated_directories": sorted(removed),
    }, indent=2))
    return 0


def mark_archived_gravity_runs(run_id: str, case_id: str) -> int:
    case_root = RUNS_ROOT / run_id / case_id
    manifest_path = case_root / "manifest.json"
    manifest = load_json(manifest_path)
    cutoffs = {
        item["case_variant"]: item["archived_at"]
        for item in manifest.get("invalidated_runs", [])
    }
    marked = []
    for index, record in enumerate(manifest.get("runs", [])):
        if record.get("kind") not in {"backend_prepare_validate", "backend_solver_run"}:
            record.pop("validation_use", None)
            record.pop("exclusion_reason", None)
            continue
        label = record.get("label", "")
        variant = next((name for name in cutoffs if "-{}-".format(name) in label), None)
        if variant and record.get("ended_at", "") <= cutoffs[variant]:
            record["validation_use"] = "excluded_wrong_gravity"
            record["exclusion_reason"] = (
                "Inherited tutorial gravity was y-directed while the case is z-up; "
                "archived as negative evidence."
            )
            marked.append(index)
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
    print(json.dumps({"manifest": str(manifest_path), "marked_run_indices": marked}, indent=2))
    return 0


def record_interrupted_formal_monitor(run_id: str, case_id: str, variant: str) -> int:
    case_root = RUNS_ROOT / run_id / case_id
    manifest_path = case_root / "manifest.json"
    logs = case_root / "logs"
    original_path = logs / "{}-formal-run-events.jsonl".format(variant)
    recovery_path = logs / "{}-formal-recovery-events.jsonl".format(variant)
    original = [json.loads(line) for line in original_path.read_text().splitlines() if line.strip()]
    recovery = [json.loads(line) for line in recovery_path.read_text().splitlines() if line.strip()]
    if not original or not recovery:
        raise RuntimeError("both original and recovery events are required")
    label = "{}-{}-formal-monitor-interrupted".format(case_id, variant)
    manifest = load_json(manifest_path)
    if any(record.get("label") == label for record in manifest.get("runs", [])):
        raise RuntimeError("interrupted interval is already recorded")
    started_at = original[0]["at"]
    ended_at = recovery[0]["at"]
    record = {
        "label": label,
        "kind": "backend_solver_run_monitor_interrupted",
        "request": str(logs / "{}-formal-run-request.json".format(variant)),
        "events": str(original_path),
        "case_path": str(case_root / variant),
        "ranks": 8,
        "omp_num_threads": 1,
        "started_at": started_at,
        "ended_at": ended_at,
        "wall_seconds": round(event_time_seconds(ended_at) - event_time_seconds(started_at), 3),
        "exit_code": None,
        "validation_use": "continued_by_adopted_recovery",
        "interruption_reason": "uvicorn auto-reload erased the in-memory job id",
        "scheduler_gap": {
            "status": "documented",
            "actual_ranks": 8,
            "note": "OS MPI continued; no other controlled or external MPI run was present.",
        },
    }
    update_run_manifest(manifest_path, record)
    print(json.dumps(record, indent=2))
    return 0


def record_recovery_monitor_segment(run_id: str, case_id: str, variant: str) -> int:
    case_root = RUNS_ROOT / run_id / case_id
    manifest_path = case_root / "manifest.json"
    logs = case_root / "logs"
    archived = logs / "{}-formal-recovery-events.jsonl.gz".format(variant)
    current = logs / "{}-formal-recovery-events.jsonl".format(variant)
    with gzip.open(archived, "rt") as stream:
        first = json.loads(stream.readline())
    with current.open() as stream:
        next_first = json.loads(stream.readline())
    label = "{}-{}-formal-recovery-segment-1".format(case_id, variant)
    manifest = load_json(manifest_path)
    if any(record.get("label") == label for record in manifest.get("runs", [])):
        raise RuntimeError("recovery segment is already recorded")
    record = {
        "label": label,
        "kind": "adopted_backend_reload_recovery_segment",
        "events": str(archived),
        "case_path": str(case_root / variant),
        "ranks": 8,
        "omp_num_threads": 1,
        "started_at": first["at"],
        "ended_at": next_first["at"],
        "wall_seconds": round(event_time_seconds(next_first["at"]) - event_time_seconds(first["at"]), 3),
        "exit_code": None,
        "validation_use": "continued_by_next_adopted_recovery",
        "monitor_switch": {
            "reason": "replaced quadratic residual-history events with compact latest-step events",
            "solver_interrupted": False,
            "actual_ranks": 8,
        },
    }
    update_run_manifest(manifest_path, record)
    print(json.dumps(record, indent=2))
    return 0


def repair_compressed_event_paths(run_id: str, case_id: str) -> int:
    manifest_path = RUNS_ROOT / run_id / case_id / "manifest.json"
    manifest = load_json(manifest_path)
    changed = []
    for index, record in enumerate(manifest.get("runs", [])):
        value = record.get("events")
        if not value:
            continue
        path = Path(value)
        compressed = Path(str(path) + ".gz")
        if not path.exists() and compressed.is_file():
            record["events"] = str(compressed)
            record["events_compression"] = "gzip"
            changed.append(index)
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
    print(json.dumps({"manifest": str(manifest_path), "changed_run_indices": changed}, indent=2))
    return 0


def repair_recovery_segment_boundary(run_id: str, case_id: str, variant: str) -> int:
    manifest_path = RUNS_ROOT / run_id / case_id / "manifest.json"
    manifest = load_json(manifest_path)
    segment_label = "{}-{}-formal-recovery-segment-1".format(case_id, variant)
    recovery_label = "{}-{}-formal-recovery".format(case_id, variant)
    segment = next(
        (record for record in manifest.get("runs", []) if record.get("label") == segment_label),
        None,
    )
    recovery = next(
        (record for record in manifest.get("runs", []) if record.get("label") == recovery_label),
        None,
    )
    if segment is None or recovery is None:
        raise RuntimeError("both recovery monitor records are required")
    previous_end = segment["ended_at"]
    segment["ended_at"] = recovery["started_at"]
    segment["wall_seconds"] = round(
        event_time_seconds(segment["ended_at"]) - event_time_seconds(segment["started_at"]),
        3,
    )
    segment["boundary_repair"] = {
        "reason": "monitor leases are adjacent; event flushing occurred after the next lease acquisition",
        "previous_end_from_first_event": previous_end,
        "authoritative_end_from_next_lease": recovery["started_at"],
    }
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
    print(json.dumps({
        "manifest": str(manifest_path),
        "label": segment_label,
        "previous_end": previous_end,
        "repaired_end": segment["ended_at"],
    }, indent=2))
    return 0


def run_formal_case(run_id: str, case_id: str, variant: str, backend_url: str, timeout: float) -> int:
    case_root = RUNS_ROOT / run_id / case_id
    case = case_root / variant
    manifest_path = case_root / "manifest.json"
    request_body = benchmark_solver_request(case_id, case)
    request_body.update({"bootstrap_template": False, "n_procs": 8})
    headers = case_headers(case)
    logs = case_root / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    request_path = logs / "{}-formal-run-request.json".format(variant)
    events_path = logs / "{}-formal-run-events.jsonl".format(variant)
    request_path.write_text(json.dumps(request_body, indent=2) + "\n")
    started_at = now()
    started = time.monotonic()
    peak_rss = 0
    peak_processes = 0
    max_read = 0
    max_write = 0
    final = None
    last_time = 0.0
    min_delta_t = None
    max_temperature = None
    with RankLease(8, "{}-{}-formal".format(case_id, variant), case, wait_seconds=0) as lease:
        response = requests.post(
            backend_url.rstrip("/") + "/solver/run",
            json=request_body,
            headers=headers,
            timeout=60,
        )
        response.raise_for_status()
        job_id = response.json()["job_id"]
        last_reported_bucket = -1
        while True:
            elapsed = time.monotonic() - started
            if elapsed > timeout:
                requests.post(
                    backend_url.rstrip("/") + "/solver/pause",
                    json={"case_path": str(case), "mode": "writeNow"},
                    headers=headers,
                    timeout=30,
                ).raise_for_status()
            status_response = requests.get(
                backend_url.rstrip("/") + "/solver/status/{}".format(job_id),
                headers=headers,
                timeout=30,
            )
            status_response.raise_for_status()
            status = status_response.json()
            residual_response = requests.get(
                backend_url.rstrip("/") + "/solver/residuals/{}".format(job_id),
                headers=headers,
                timeout=30,
            )
            residual_response.raise_for_status()
            residuals = residual_response.json()
            steps = residuals.get("timesteps") or []
            if steps:
                last_time = float(steps[-1].get("time", last_time))
                deltas = [float(step["deltaT"]) for step in steps if step.get("deltaT") is not None]
                temperatures = [
                    float(step["max_T"]) for step in steps if step.get("max_T") is not None
                ]
                if deltas:
                    observed = min(deltas)
                    min_delta_t = observed if min_delta_t is None else min(min_delta_t, observed)
                if temperatures:
                    observed = max(temperatures)
                    max_temperature = observed if max_temperature is None else max(max_temperature, observed)
            resources = matching_process_resources(case)
            peak_rss = max(peak_rss, resources["rss_bytes"])
            peak_processes = max(peak_processes, len(resources["processes"]))
            max_read = max(max_read, resources["read_bytes"])
            max_write = max(max_write, resources["write_bytes"])
            with events_path.open("a") as stream:
                stream.write(json.dumps({
                    "at": now(), "job": status, "residuals": residual_event_summary(residuals),
                    "resource_sample": resources, "scheduler_lease_id": lease.lease_id,
                }) + "\n")
            bucket = int(last_time)
            if bucket != last_reported_bucket:
                print("[{}:{}] t={:.6g}s status={} wall={:.1f}s".format(
                    case_id, variant, last_time, status.get("status"), elapsed
                ), flush=True)
                last_reported_bucket = bucket
            if (
                (min_delta_t is not None and min_delta_t < 1e-8)
                or (max_temperature is not None and max_temperature > 4000)
            ) and status.get("status") == "running":
                requests.post(
                    backend_url.rstrip("/") + "/solver/pause",
                    json={"case_path": str(case), "mode": "writeNow"},
                    headers=headers,
                    timeout=30,
                ).raise_for_status()
            if status.get("status") in {"done", "failed", "not_found"}:
                final = status
                break
            if elapsed > timeout + 600:
                raise TimeoutError("solver did not stop within 600s of the wall-time guard")
            time.sleep(5)
    target_time = float(request_body["control_dict"]["end_time"])
    completed_target = bool(
        final and final.get("status") == "done" and last_time >= target_time - 1e-8
    )
    record = {
        "label": "{}-{}-formal".format(case_id, variant),
        "kind": "backend_solver_run",
        "request": str(request_path),
        "events": str(events_path),
        "case_path": str(case),
        "ranks": 8,
        "omp_num_threads": 1,
        "started_at": started_at,
        "ended_at": now(),
        "wall_seconds": round(time.monotonic() - started, 3),
        "exit_code": 0 if completed_target else 1,
        "job_status": final,
        "target_time_s": target_time,
        "final_time_s": last_time,
        "completed_target": completed_target,
        "minimum_delta_t_s": min_delta_t,
        "maximum_temperature_K": max_temperature,
        "max_case_process_rss_kib": peak_rss // 1024,
        "peak_case_process_count": peak_processes,
        "read_bytes_sampled": max_read,
        "write_bytes_sampled": max_write,
    }
    update_run_manifest(manifest_path, record)
    manifest = load_json(manifest_path)
    manifest["gates"]["G4"] = {
        "status": "passed" if completed_target else "failed",
        "evidence": str(events_path.relative_to(PROJECT_ROOT)),
        "final_time_s": last_time,
        "target_time_s": target_time,
    }
    if completed_target:
        manifest["highest_level"] = "G4"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
    print(json.dumps(record, indent=2))
    if not completed_target:
        raise RuntimeError("formal run did not reach target: {}".format(record))
    return 0


def recover_formal_case(
    run_id: str,
    case_id: str,
    variant: str,
    backend_url: str,
    timeout: float,
    mpirun_pid: int,
) -> int:
    case_root = RUNS_ROOT / run_id / case_id
    case = case_root / variant
    manifest_path = case_root / "manifest.json"
    request_path = case_root / "logs" / "{}-formal-run-request.json".format(variant)
    request_body = load_json(request_path)
    target_time = float(request_body["control_dict"]["end_time"])
    events_path = case_root / "logs" / "{}-formal-recovery-events.jsonl".format(variant)
    interrupted_events_path = case_root / "logs" / "{}-formal-run-events.jsonl".format(variant)
    log_path = case / "log.solver.txt"
    started_at = now()
    started = time.monotonic()
    peak_rss = 0
    peak_processes = 0
    final_time = 0.0
    min_delta_t = None
    max_temperature = None
    last_bucket = -1
    pause_requested = False
    with RankLease(
        8,
        "{}-{}-formal-recovery".format(case_id, variant),
        case,
        wait_seconds=0,
        adopt_external_pid=mpirun_pid,
    ) as lease:
        while process_alive(mpirun_pid):
            elapsed = time.monotonic() - started
            response = requests.get(
                backend_url.rstrip("/") + "/solver/residuals_by_case",
                params={"case_path": str(case)},
                headers=case_headers(case),
                timeout=30,
            )
            response.raise_for_status()
            residuals = response.json()
            steps = residuals.get("timesteps") or []
            if steps:
                final_time = float(steps[-1].get("time", final_time))
                deltas = [float(step["deltaT"]) for step in steps if step.get("deltaT") is not None]
                temperatures = [float(step["max_T"]) for step in steps if step.get("max_T") is not None]
                if deltas:
                    value = min(deltas)
                    min_delta_t = value if min_delta_t is None else min(min_delta_t, value)
                if temperatures:
                    value = max(temperatures)
                    max_temperature = value if max_temperature is None else max(max_temperature, value)
            resources = matching_process_resources(case)
            peak_rss = max(peak_rss, resources["rss_bytes"])
            peak_processes = max(peak_processes, len(resources["processes"]))
            with events_path.open("a") as stream:
                stream.write(json.dumps({
                    "at": now(),
                    "recovery": True,
                    "residuals": residual_event_summary(residuals),
                    "resource_sample": resources,
                    "scheduler_lease_id": lease.lease_id,
                    "adopted_mpirun_pid": mpirun_pid,
                }) + "\n")
            bucket = int(final_time // 30)
            if bucket != last_bucket:
                print("[{}:{} recovery] t={:.6g}s wall={:.1f}s".format(
                    case_id, variant, final_time, elapsed
                ), flush=True)
                last_bucket = bucket
            unsafe = (
                (min_delta_t is not None and min_delta_t < 1e-8)
                or (max_temperature is not None and max_temperature > 4000)
                or elapsed > timeout
            )
            if unsafe and not pause_requested:
                requests.post(
                    backend_url.rstrip("/") + "/solver/pause",
                    json={"case_path": str(case), "mode": "writeNow"},
                    headers=case_headers(case),
                    timeout=30,
                ).raise_for_status()
                pause_requested = True
            if elapsed > timeout + 600:
                raise TimeoutError("adopted solver did not stop within the recovery guard")
            time.sleep(5)

        response = requests.get(
            backend_url.rstrip("/") + "/solver/residuals_by_case",
            params={"case_path": str(case)},
            headers=case_headers(case),
            timeout=30,
        )
        response.raise_for_status()
        residuals = response.json()
        steps = residuals.get("timesteps") or []
        if steps:
            final_time = float(steps[-1].get("time", final_time))
        log_text = log_path.read_text(errors="replace") if log_path.is_file() else ""
        solver_ok = final_time >= target_time - 1e-8 and "FOAM FATAL" not in log_text[-10000:]
        reconstruct_return_code = None
        if solver_ok:
            quoted_case = shlex.quote(str(case))
            quoted_log = shlex.quote(str(log_path))
            commands = ["reconstructPar -newTimes"]
            regions = sorted(
                path.parent.name
                for path in (case / "constant").glob("*/polyMesh")
                if path.parent.name != "polyMesh"
            )
            commands.extend("reconstructPar -region {}".format(shlex.quote(region)) for region in regions)
            reconstruct_return_code = 0
            with log_path.open("a") as stream:
                stream.write("\n[recovery] backend reload detected; adopted live MPI and reconstructing results\n")
            for command in commands:
                shell = "source {} && cd {} && {} >> {} 2>&1".format(
                    shlex.quote(str(OPENFOAM_BASHRC)), quoted_case, command, quoted_log
                )
                completed = subprocess.run(["bash", "-c", shell], check=False)
                if completed.returncode:
                    reconstruct_return_code = completed.returncode
                    break
            if reconstruct_return_code == 0:
                with log_path.open("a") as stream:
                    stream.write("\n[ready] solver completed and parallel results reconstructed after monitor recovery\n")
        completed_target = solver_ok and reconstruct_return_code == 0

    record = {
        "label": "{}-{}-formal-recovery".format(case_id, variant),
        "kind": "adopted_backend_reload_recovery",
        "request": str(request_path),
        "events": str(events_path),
        "case_path": str(case),
        "ranks": 8,
        "omp_num_threads": 1,
        "started_at": started_at,
        "ended_at": now(),
        "wall_seconds": round(time.monotonic() - started, 3),
        "exit_code": 0 if completed_target else 1,
        "adopted_mpirun_pid": mpirun_pid,
        "target_time_s": target_time,
        "final_time_s": final_time,
        "completed_target": completed_target,
        "minimum_delta_t_s": min_delta_t,
        "maximum_temperature_K": max_temperature,
        "max_case_process_rss_kib": peak_rss // 1024,
        "peak_case_process_count": peak_processes,
        "reconstruct_return_code": reconstruct_return_code,
    }
    update_run_manifest(manifest_path, record)
    manifest = load_json(manifest_path)
    manifest.setdefault("monitor_recoveries", []).append({
        "reason": "uvicorn auto-reload erased the in-memory job id while OS MPI continued",
        "record": record,
    })
    manifest["gates"]["G4"] = {
        "status": "passed" if completed_target else "failed",
        "evidence": str(events_path.relative_to(PROJECT_ROOT)),
        "final_time_s": final_time,
        "target_time_s": target_time,
    }
    if completed_target:
        manifest["highest_level"] = "G4"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
    print(json.dumps(record, indent=2))
    if not completed_target:
        raise RuntimeError("recovered formal run did not complete: {}".format(record))
    return 0


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(description="Run controlled prepFoam Benchmark gates")
    root.add_argument("--run-id", required=True)
    root.add_argument("--backend-url", default="http://127.0.0.1:8000")
    sub = root.add_subparsers(dest="action", required=True)
    mesh = sub.add_parser("mesh-medium")
    mesh.add_argument("--case", required=True, choices=[item["case_id"] for item in CASE_DEFINITIONS])
    mesh.add_argument("--timeout", type=float, default=14400)
    reset = sub.add_parser("reset-failed-medium")
    reset.add_argument("--case", required=True, choices=[item["case_id"] for item in CASE_DEFINITIONS])
    prepare = sub.add_parser("prepare")
    prepare.add_argument("--case", required=True, choices=[
        "mccaffrey_buoyant_plume", "steckler_compartment_fire",
    ])
    prepare.add_argument("--variant", choices=["baseline", "medium"], required=True)
    prepare.add_argument("--timeout", type=float, default=3600)
    formal = sub.add_parser("run-formal")
    formal.add_argument("--case", required=True, choices=[
        "mccaffrey_buoyant_plume", "steckler_compartment_fire",
    ])
    formal.add_argument("--variant", choices=["baseline", "medium"], required=True)
    formal.add_argument("--timeout", type=float, default=14400)
    archive = sub.add_parser("archive-invalid-gravity")
    archive.add_argument("--case", choices=["mccaffrey_buoyant_plume"], required=True)
    archive.add_argument("--variant", choices=["baseline", "medium"], required=True)
    mark = sub.add_parser("mark-invalid-gravity-records")
    mark.add_argument("--case", choices=["mccaffrey_buoyant_plume"], required=True)
    recover = sub.add_parser("recover-formal")
    recover.add_argument("--case", choices=[
        "mccaffrey_buoyant_plume", "steckler_compartment_fire",
    ], required=True)
    recover.add_argument("--variant", choices=["baseline", "medium"], required=True)
    recover.add_argument("--timeout", type=float, default=14400)
    recover.add_argument("--mpirun-pid", type=int, required=True)
    interrupted = sub.add_parser("record-interrupted-formal")
    interrupted.add_argument("--case", choices=[
        "mccaffrey_buoyant_plume", "steckler_compartment_fire",
    ], required=True)
    interrupted.add_argument("--variant", choices=["baseline", "medium"], required=True)
    segment = sub.add_parser("record-recovery-segment")
    segment.add_argument("--case", choices=[
        "mccaffrey_buoyant_plume", "steckler_compartment_fire",
    ], required=True)
    segment.add_argument("--variant", choices=["baseline", "medium"], required=True)
    repair = sub.add_parser("repair-compressed-event-paths")
    repair.add_argument("--case", required=True, choices=[item["case_id"] for item in CASE_DEFINITIONS])

    boundary = sub.add_parser("repair-recovery-segment-boundary")
    boundary.add_argument("--case", required=True, choices=[item["case_id"] for item in CASE_DEFINITIONS])
    boundary.add_argument("--variant", choices=["baseline", "medium"], required=True)
    return root


def main() -> int:
    args = parser().parse_args()
    if args.action == "mesh-medium":
        return run_medium_mesh(args.run_id, args.case, args.backend_url, args.timeout)
    if args.action == "reset-failed-medium":
        return reset_failed_medium(args.run_id, args.case)
    if args.action == "prepare":
        return prepare_case(
            args.run_id, args.case, args.variant, args.backend_url, args.timeout
        )
    if args.action == "run-formal":
        return run_formal_case(
            args.run_id, args.case, args.variant, args.backend_url, args.timeout
        )
    if args.action == "archive-invalid-gravity":
        return archive_invalid_gravity(args.run_id, args.case, args.variant)
    if args.action == "mark-invalid-gravity-records":
        return mark_archived_gravity_runs(args.run_id, args.case)
    if args.action == "recover-formal":
        return recover_formal_case(
            args.run_id,
            args.case,
            args.variant,
            args.backend_url,
            args.timeout,
            args.mpirun_pid,
        )
    if args.action == "record-interrupted-formal":
        return record_interrupted_formal_monitor(
            args.run_id, args.case, args.variant
        )
    if args.action == "record-recovery-segment":
        return record_recovery_monitor_segment(
            args.run_id, args.case, args.variant
        )
    if args.action == "repair-compressed-event-paths":
        return repair_compressed_event_paths(args.run_id, args.case)
    if args.action == "repair-recovery-segment-boundary":
        return repair_recovery_segment_boundary(args.run_id, args.case, args.variant)
    raise RuntimeError(args.action)


if __name__ == "__main__":
    raise SystemExit(main())
