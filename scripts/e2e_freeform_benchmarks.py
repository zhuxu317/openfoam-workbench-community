#!/usr/bin/env python3
"""Exercise the public benchmark packages through prepFOAM AI Freeform.

This driver intentionally stops after coarse meshing.  It never calls a
solver or Prepare & Validate endpoint, which makes it suitable for producing
cases that are meant for interactive inspection in the prepFOAM UI.
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import shutil
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATABASE_ROOT = PROJECT_ROOT / "database"
CASES_ROOT = PROJECT_ROOT / "data" / "cases"

BENCHMARKS: dict[str, dict[str, Any]] = {
    "steckler_compartment_fire": {
        "mesh": {"pad_xy": 0.5, "pad_z_bottom": 0.15, "pad_z_top": 0.5,
                 "cell_size": 0.28},
        "thin_surface_tokens": ("Burner",),
        "thin_surface_level": (4, 4),
        "min_refinement_cells": 10,
    },
    "mccaffrey_buoyant_plume": {
        "mesh": {"pad_xy": 0.2, "pad_z_bottom": 0.05, "pad_z_top": 0.2,
                 "cell_size": 0.25},
        "target_domain": [3.0, 3.0, 3.3],
    },
    "pmma_solid_pyrolysis": {
        "mesh": {"pad_xy": 0.12, "pad_z_bottom": 0.05, "pad_z_top": 0.2,
                 "cell_size": 0.05},
        "thin_surface_tokens": ("PMMA", "Sample"),
        "thin_surface_level": (4, 4),
    },
    "nist_parallel_panel_flame_spread": {
        "mesh": {"pad_xy": 0.6, "pad_z_bottom": 0.15, "pad_z_top": 0.7,
                 "cell_size": 0.30},
        "thin_surface_tokens": ("PMMA", "Panel"),
        "thin_surface_level": (4, 4),
    },
    "fm_global_rack_storage_suppression": {
        "mesh": {"pad_xy": 0.8, "pad_z_bottom": 0.2, "pad_z_top": 0.8,
                 "cell_size": 0.60},
    },
    "fm_datacenter_smoke_transport": {
        "mesh": {"pad_xy": 0.25, "pad_z_bottom": 0.1, "pad_z_top": 0.3,
                 "cell_size": 0.50},
        "thin_surface_tokens": ("SmokeSource",),
        "thin_surface_level": (4, 4),
        "min_refinement_cells": 10,
    },
    "iso_9705_room_corner_fire": {
        "mesh": {"pad_xy": 0.4, "pad_z_bottom": 0.1, "pad_z_top": 0.4,
                 "cell_size": 0.30},
    },
    "lithium_ion_battery_fire": {
        "mesh": {"pad_xy": 0.5, "pad_z_bottom": 0.1, "pad_z_top": 0.5,
                 "cell_size": 0.40},
        "thin_surface_tokens": ("HeatingPlate",),
        "thin_surface_level": (4, 4),
        "min_refinement_cells": 10,
    },
}


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text())


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    temporary.replace(path)


def request_json(
    client: httpx.Client,
    method: str,
    path: str,
    *,
    expected: tuple[int, ...] = (200,),
    **kwargs: Any,
) -> dict[str, Any]:
    response = client.request(method, path, **kwargs)
    if response.status_code not in expected:
        raise RuntimeError(
            f"{method} {path} returned {response.status_code}: {response.text[-3000:]}"
        )
    return response.json()


def package(case_id: str) -> tuple[Path, dict[str, Any], dict[str, Any]]:
    root = DATABASE_ROOT / case_id / "prepfoam_input"
    manifest = read_json(root / "manifest.json")
    seed = read_json((root / manifest["seed"]).resolve())
    return root, manifest, seed


def preserve_inputs(
    case_path: Path,
    input_root: Path,
    manifest: dict[str, Any],
    seed: dict[str, Any],
) -> Path:
    destination = case_path / ".prepfoam" / "benchmark_input"
    destination.mkdir(parents=True, exist_ok=True)
    shutil.copy2(input_root / manifest["prompt"], destination / "prompt.txt")
    shutil.copy2(input_root / "manifest.json", destination / "manifest.json")
    write_json(destination / "seed.json", seed)
    for index, entry in enumerate(manifest["upload_order"], start=1):
        source = input_root / entry["path"]
        shutil.copy2(source, destination / f"{index:02d}_{source.name}")
    return destination


def normalize_scene_semantics(
    case_id: str,
    scene: dict[str, Any],
) -> tuple[dict[str, Any], list[str]]:
    normalized = {
        "sprinklers": list(scene.get("sprinklers") or []),
        "initial_regions": list(scene.get("initial_regions") or []),
        "probes": list(scene.get("probes") or []),
    }
    limitations: list[str] = []
    if case_id == "fm_datacenter_smoke_transport" and normalized["initial_regions"]:
        normalized["initial_regions"] = []
        limitations.append(
            "The propylene/cable smoke source is preserved as a named geometry patch; "
            "GeneratedSceneSettings cannot represent a scheduled smoke source, so the "
            "AI-proposed ignition sphere was rejected rather than saved as false physics."
        )
    return normalized, limitations


def generate(
    client: httpx.Client,
    case_id: str,
    config: dict[str, Any],
    *,
    model: str,
    reasoning: str,
    force: bool,
) -> dict[str, Any]:
    input_root, manifest, seed = package(case_id)
    case_name = manifest["suggested_case_name"]
    case_path = CASES_ROOT / case_name
    if case_path.exists() and any(case_path.iterdir()) and not force:
        raise RuntimeError(
            f"{case_name} already exists; use --force-generate only when replacing "
            "its geometry and mesh is intentional"
        )
    prompt = (input_root / manifest["prompt"]).read_text()
    files = []
    handles = []
    try:
        for entry in manifest["upload_order"]:
            path = input_root / entry["path"]
            handle = path.open("rb")
            handles.append(handle)
            media_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            files.append(("reference", (path.name, handle, media_type)))
        print(f"[{case_id}] AI Freeform generation started", flush=True)
        events: list[dict[str, Any]] = []
        done: dict[str, Any] | None = None
        with client.stream(
            "POST",
            "/openscad/from_references_stream",
            data={"prompt": prompt, "case_name": case_name},
            files=files,
            headers={
                "X-LLM-Provider": "codex",
                "X-LLM-Model": model,
                "X-LLM-Reasoning": reasoning,
            },
            timeout=900,
        ) as response:
            if response.status_code != 200:
                raise RuntimeError(
                    f"AI generation returned {response.status_code}: {response.read()[-3000:]}"
                )
            for line in response.iter_lines():
                if not line.strip():
                    continue
                event = json.loads(line)
                events.append(event)
                kind = event.get("kind")
                if kind in {"phase", "thinking", "tool_use"}:
                    detail = event.get("phase") or event.get("text") or event.get("name")
                    print(f"[{case_id}] {kind}: {str(detail)[:180]}", flush=True)
                if kind == "error":
                    raise RuntimeError(f"AI generation failed: {event.get('msg')}")
                if kind == "done":
                    done = event
        if not done or not done.get("scad_code"):
            raise RuntimeError("AI generation finished without OpenSCAD source")
    finally:
        for handle in handles:
            handle.close()

    archive = preserve_inputs(case_path, input_root, manifest, seed)
    scene, semantic_limitations = normalize_scene_semantics(
        case_id, done.get("scene_settings") or {},
    )
    write_json(archive / "ai_events.json", events)
    write_json(archive / "scene_settings.json", scene)
    (archive / "narration.txt").write_text(str(done.get("narration", "")).strip() + "\n")

    controls = config["mesh"]
    preview = request_json(
        client,
        "POST",
        "/openscad/preview_stl",
        json={
            "scad_code": done["scad_code"],
            "case_name": case_name,
            **controls,
            "surf_lo": 2,
            "surf_hi": 2,
            "nproc": 16,
        },
        headers={"X-LLM-Provider": "codex"},
    )
    workflow = request_json(
        client, "POST", "/case/load", json={"case_path": str(case_path)}
    )["workflow_patch"]
    geometry = workflow.setdefault("geometry", {})
    geometry.setdefault("params", {})["scene_settings"] = scene
    workflow["monitors"] = {
        **(workflow.get("monitors") or {}),
        "cross_sections": (workflow.get("monitors") or {}).get("cross_sections", []),
        "patch_monitors": (workflow.get("monitors") or {}).get("patch_monitors", []),
        "volume_monitors": (workflow.get("monitors") or {}).get("volume_monitors", []),
        "cloud_monitors": (workflow.get("monitors") or {}).get("cloud_monitors", []),
        "iso_surfaces": (workflow.get("monitors") or {}).get("iso_surfaces", []),
        "probes": scene.get("probes", []),
    }
    workflow["initial"] = {
        **(workflow.get("initial") or {}),
        "uniform_defaults": (workflow.get("initial") or {}).get("uniform_defaults", []),
        "regions": scene.get("initial_regions", []),
    }
    workflow["suppression"] = {
        **(workflow.get("suppression") or {}),
        "enabled": bool(scene.get("sprinklers")),
        "wall_interaction": (workflow.get("suppression") or {}).get("wall_interaction", "rebound"),
        "surface_film": (workflow.get("suppression") or {}).get("surface_film", False),
        "sprinklers": scene.get("sprinklers", []),
    }
    workflow["benchmarkInput"] = {
        "schema": manifest["schema"],
        "case_id": case_id,
        "prompt": prompt,
        "upload_order": manifest["upload_order"],
        "seed": seed,
        "model": model,
        "reasoning_effort": reasoning,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "scope": "configuration and coarse mesh only; solver deliberately not run",
    }
    request_json(
        client,
        "POST",
        "/case/checkpoint",
        json={
            "case_path": str(case_path),
            "workflow": workflow,
            "label": "AI benchmark input generated",
        },
    )
    audit = {
        "case_id": case_id,
        "case_name": case_name,
        "case_path": str(case_path),
        "generation": "complete",
        "mesh": "pending",
        "module_count": len(preview.get("modules", [])),
        "modules": [module["name"] for module in preview.get("modules", [])],
        "parameter_count": len(preview.get("parameters", [])),
        "parameters": [parameter["name"] for parameter in preview.get("parameters", [])],
        "bounds": {"min": preview.get("bbox_min"), "max": preview.get("bbox_max")},
        "scene_settings": {
            "sprinklers": len(scene.get("sprinklers", [])),
            "initial_regions": len(scene.get("initial_regions", [])),
            "probes": len(scene.get("probes", [])),
        },
        "known_limitations": semantic_limitations,
    }
    if case_id == "lithium_ion_battery_fire":
        audit["known_limitations"].append(
            "The battery vent source history is provisional and was not converted to executable physics."
        )
    if case_id in {"pmma_solid_pyrolysis", "nist_parallel_panel_flame_spread"}:
        audit["known_limitations"].append(
            "The verified PMMA multi-step material/pyrolysis model is not represented by the current one-step material library."
        )
    write_json(archive / "audit.json", audit)
    print(
        f"[{case_id}] geometry ready: {audit['module_count']} modules, "
        f"{audit['parameter_count']} parameters",
        flush=True,
    )
    return audit


def surface_levels(config: dict[str, Any], modules: list[str]) -> dict[str, list[int]]:
    tokens = tuple(token.lower() for token in config.get("thin_surface_tokens", ()))
    if not tokens:
        return {}
    level = list(config["thin_surface_level"])
    return {
        name: level
        for name in modules
        if any(token in name.lower() for token in tokens)
    }


def mesh_controls(config: dict[str, Any], audit: dict[str, Any]) -> dict[str, Any]:
    controls = dict(config["mesh"])
    target = config.get("target_domain")
    bounds = audit.get("bounds") or {}
    lower = bounds.get("min")
    upper = bounds.get("max")
    if not (target and lower and upper):
        return controls
    span = [float(upper[axis]) - float(lower[axis]) for axis in range(3)]
    controls["pad_xy"] = max(
        0.1,
        (float(target[0]) - span[0]) / 2,
        (float(target[1]) - span[1]) / 2,
    )
    vertical_padding = max(0.1, float(target[2]) - span[2])
    controls["pad_z_bottom"] = min(0.1, vertical_padding / 10)
    controls["pad_z_top"] = vertical_padding - controls["pad_z_bottom"]
    return controls


def sync_saved_scene(
    client: httpx.Client,
    case_id: str,
    case_path: Path,
    archive: Path,
    audit: dict[str, Any],
) -> None:
    scene, limitations = normalize_scene_semantics(
        case_id, read_json(archive / "scene_settings.json"),
    )
    write_json(archive / "scene_settings.json", scene)
    for limitation in limitations:
        if limitation not in audit.setdefault("known_limitations", []):
            audit["known_limitations"].append(limitation)
    audit["scene_settings"] = {
        "sprinklers": len(scene["sprinklers"]),
        "initial_regions": len(scene["initial_regions"]),
        "probes": len(scene["probes"]),
    }
    loaded = request_json(
        client, "POST", "/case/load", json={"case_path": str(case_path)}
    )
    workflow = loaded["workflow_patch"]
    workflow.setdefault("geometry", {}).setdefault("params", {})["scene_settings"] = scene
    workflow["monitors"] = {
        **(workflow.get("monitors") or {}),
        "probes": scene["probes"],
    }
    workflow["initial"] = {
        **(workflow.get("initial") or {}),
        "regions": scene["initial_regions"],
    }
    workflow["suppression"] = {
        **(workflow.get("suppression") or {}),
        "enabled": bool(scene["sprinklers"]),
        "sprinklers": scene["sprinklers"],
    }
    request_json(
        client,
        "POST",
        "/case/checkpoint",
        json={
            "case_path": str(case_path),
            "workflow": workflow,
            "label": "Benchmark scene semantics synchronized",
        },
    )


def mesh(
    client: httpx.Client,
    case_id: str,
    config: dict[str, Any],
    *,
    poll_seconds: float,
) -> dict[str, Any]:
    input_root, manifest, _ = package(case_id)
    case_name = manifest["suggested_case_name"]
    case_path = CASES_ROOT / case_name
    archive = case_path / ".prepfoam" / "benchmark_input"
    audit_path = archive / "audit.json"
    if not audit_path.is_file():
        raise RuntimeError(f"{case_id}: generate phase has not completed")
    audit = read_json(audit_path)
    sync_saved_scene(client, case_id, case_path, archive, audit)
    write_json(audit_path, audit)
    controls = mesh_controls(config, audit)
    payload = {
        "case_name": case_name,
        **controls,
        "surf_lo": 2,
        "surf_hi": 2,
        "nproc": 16,
        "mesh_strategy": "custom",
        "min_refinement_cells": int(config.get("min_refinement_cells", 5000)),
        "n_cells_between_levels": 1,
        "check_mesh_mode": "basic",
        "surface_levels": surface_levels(config, audit["modules"]),
        "refinement_boxes": [],
    }
    write_json(archive / "coarse_mesh_request.json", payload)
    started = request_json(
        client,
        "POST",
        "/openscad/mesh/start",
        json=payload,
        headers={"X-LLM-Provider": "codex"},
    )
    job_id = started["job_id"]
    last_stage = ""
    print(f"[{case_id}] coarse mesh job {job_id} started", flush=True)
    while True:
        status = request_json(client, "GET", f"/openscad/mesh/status/{job_id}")
        stage = status.get("stage", "")
        if stage != last_stage:
            print(
                f"[{case_id}] mesh {status.get('progress', 0)}%: {stage} "
                f"({status.get('elapsed_seconds', 0):.0f}s)",
                flush=True,
            )
            last_stage = stage
        if status["status"] == "done":
            result = status.get("result") or {}
            audit["mesh"] = "complete"
            audit["mesh_cells"] = result.get("tets", 0)
            audit["mesh_patches"] = result.get("patches", [])
            audit["mesh_quality"] = (result.get("params") or {}).get("mesh_quality", {})
            audit["mesh_job_id"] = job_id
            write_json(audit_path, audit)
            print(
                f"[{case_id}] mesh ready: {audit['mesh_cells']:,} cells, "
                f"{len(audit['mesh_patches'])} patches",
                flush=True,
            )
            return audit
        if status["status"] in {"failed", "not_found"}:
            audit["mesh"] = "failed"
            audit["mesh_error"] = status.get("error") or status["status"]
            audit["mesh_job_id"] = job_id
            write_json(audit_path, audit)
            log = request_json(client, "GET", f"/openscad/mesh/log/{job_id}").get("log", "")
            (archive / "mesh_failure.log").write_text(log)
            raise RuntimeError(f"{case_id}: mesh failed: {audit['mesh_error']}")
        time.sleep(poll_seconds)


def configure_for_review(
    client: httpx.Client,
    case_id: str,
    *,
    model: str,
) -> dict[str, Any]:
    _, manifest, _ = package(case_id)
    case_path = CASES_ROOT / manifest["suggested_case_name"]
    archive = case_path / ".prepfoam" / "benchmark_input"
    audit_path = archive / "audit.json"
    audit = read_json(audit_path)
    if audit.get("mesh") != "complete":
        raise RuntimeError(f"{case_id}: coarse mesh is not complete")

    material_result: dict[str, Any] = {"assignments": [], "warnings": []}
    try:
        material_result = request_json(
            client,
            "POST",
            "/materials/auto-assign",
            json={"case_path": str(case_path), "targets": audit["modules"]},
        )
    except RuntimeError as exc:
        material_result["warnings"] = [str(exc)]

    rejected_materials: list[str] = []
    unsafe_targets = {
        "nist_parallel_panel_flame_spread": ("Plywood",),
        "iso_9705_room_corner_fire": ("CalciumSilicate",),
    }.get(case_id, ())
    if material_result.get("assignments"):
        kept = []
        for assignment in material_result["assignments"]:
            target = assignment.get("target", "")
            material_id = assignment.get("material_id", "")
            semantic_mismatch = (
                (target.startswith("Solid_Steel_") and material_id != "structural_steel_generic")
                or (target.startswith("Solid_Concrete_") and material_id != "concrete_generic")
            )
            if semantic_mismatch or any(token in target for token in unsafe_targets):
                rejected_materials.append(
                    f"Rejected {assignment.get('material_id')} for {assignment.get('target')}: "
                    "name matching is not sufficient provenance for this benchmark material."
                )
            else:
                kept.append(assignment)
        if len(kept) != len(material_result["assignments"]):
            applied = request_json(
                client,
                "POST",
                "/materials/apply",
                json={"case_path": str(case_path), "assignments": kept},
            )
            material_result["assignments"] = applied.get("assignments", kept)
            material_result["warnings"] = [
                *applied.get("warnings", []),
                *rejected_materials,
                *[
                    warning for warning in material_result.get("warnings", [])
                    if not any(token in warning for token in unsafe_targets)
                ],
            ]

    label_result: dict[str, Any] = {"labels": [], "view_url": None}
    try:
        label_result = request_json(
            client,
            "POST",
            "/vision/auto-label",
            json={"case_path": str(case_path), "view": "three_quarter"},
            headers={
                "X-LLM-Model": model,
                "X-LLM-Reasoning": "low",
            },
        )
    except RuntimeError as exc:
        audit.setdefault("known_limitations", []).append(
            f"Boundary-label suggestion failed: {exc}"
        )

    workflow = request_json(
        client, "POST", "/case/load", json={"case_path": str(case_path)}
    )["workflow_patch"]
    workflow["materials"] = {
        "assignments": material_result.get("assignments", []),
        "library_schema": 4,
    }
    workflow["labels"] = label_result.get("labels", [])
    workflow["labelsViewUrl"] = label_result.get("view_url")
    request_json(
        client,
        "POST",
        "/case/checkpoint",
        json={
            "case_path": str(case_path),
            "workflow": workflow,
            "label": "AI benchmark review labels and material suggestions",
        },
    )

    label_names = {label.get("patch") for label in label_result.get("labels", [])}
    missing_module_patches = [
        module for module in audit["modules"] if module not in label_names
    ]
    audit["boundary_label_count"] = len(label_result.get("labels", []))
    audit["mesh_missing_module_patches"] = missing_module_patches
    audit["material_assignment_count"] = len(material_result.get("assignments", []))
    audit["material_warnings"] = material_result.get("warnings", [])
    common_limitation = (
        "AI Freeform currently persists geometry, probes, sprinklers and localized "
        "ignition, but it does not translate benchmark burner schedules, forced-flow "
        "conditions, heat-flux histories or chemistry into executable field dictionaries."
    )
    if common_limitation not in audit.setdefault("known_limitations", []):
        audit["known_limitations"].append(common_limitation)
    label_limitation = (
            "Boundary labels are Codex suggestions for UI review; field-specific 0/ "
            "boundary dictionaries were deliberately not prepared in this mesh-only run."
    )
    if label_result.get("labels") and label_limitation not in audit["known_limitations"]:
        audit["known_limitations"].append(label_limitation)
    write_json(audit_path, audit)
    write_json(archive / "boundary_label_suggestions.json", label_result)
    write_json(archive / "material_assignment_suggestions.json", material_result)
    print(
        f"[{case_id}] review configuration: {audit['boundary_label_count']} labels, "
        f"{audit['material_assignment_count']} material assignments",
        flush=True,
    )
    return audit


def summarize(audits: list[dict[str, Any]]) -> None:
    print("\ncase_id | geometry | parameters | mesh | cells | settings", flush=True)
    print("--- | ---: | ---: | --- | ---: | ---", flush=True)
    for audit in audits:
        settings = audit.get("scene_settings", {})
        setting_text = (
            f"{settings.get('probes', 0)} probes, "
            f"{settings.get('sprinklers', 0)} sprinklers, "
            f"{settings.get('initial_regions', 0)} ignition regions"
        )
        print(
            f"{audit['case_id']} | {audit.get('module_count', 0)} | "
            f"{audit.get('parameter_count', 0)} | {audit.get('mesh', 'pending')} | "
            f"{audit.get('mesh_cells', 0)} | {setting_text}",
            flush=True,
        )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--case",
        action="append",
        choices=sorted(BENCHMARKS),
        help="Benchmark id; repeat for several. Defaults to all eight.",
    )
    parser.add_argument(
        "--phase", choices=("generate", "mesh", "configure", "all"), default="all",
    )
    parser.add_argument("--backend", default="http://127.0.0.1:8000")
    parser.add_argument("--model", default="gpt-5.6-sol")
    parser.add_argument("--reasoning", choices=("low", "medium", "high"), default="medium")
    parser.add_argument("--poll-seconds", type=float, default=5.0)
    parser.add_argument(
        "--force-generate",
        action="store_true",
        help="Allow the generate phase to replace an existing benchmark case.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    selected = args.case or list(BENCHMARKS)
    audits: list[dict[str, Any]] = []
    with httpx.Client(base_url=args.backend, timeout=120) as client:
        health = request_json(client, "GET", "/health")
        print(f"backend: {health['status']}", flush=True)
        for case_id in selected:
            config = BENCHMARKS[case_id]
            try:
                if args.phase in {"generate", "all"}:
                    audit = generate(
                        client,
                        case_id,
                        config,
                        model=args.model,
                        reasoning=args.reasoning,
                        force=args.force_generate,
                    )
                else:
                    _, manifest, _ = package(case_id)
                    audit = read_json(
                        CASES_ROOT / manifest["suggested_case_name"]
                        / ".prepfoam" / "benchmark_input" / "audit.json"
                    )
                if args.phase in {"mesh", "all"}:
                    audit = mesh(
                        client,
                        case_id,
                        config,
                        poll_seconds=args.poll_seconds,
                    )
                if args.phase in {"configure", "all"}:
                    audit = configure_for_review(
                        client,
                        case_id,
                        model=args.model,
                    )
                audits.append(audit)
            except Exception as exc:
                print(f"[{case_id}] FAILED: {exc}", file=sys.stderr, flush=True)
                audits.append({"case_id": case_id, "mesh": "failed", "error": str(exc)})
        summarize(audits)
    return 1 if any(audit.get("error") for audit in audits) else 0


if __name__ == "__main__":
    raise SystemExit(main())
