#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys

from fastapi import FastAPI
from fastapi.testclient import TestClient


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from api import freecad as freecad_api
from api import openscad as openscad_api
from core.solvers import get_solver


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the bounded AI-native FreeCAD geometry demo")
    parser.add_argument("--source", type=Path, required=True, help="Existing FCStd/STEP/IGES/BREP input")
    parser.add_argument("--case-name", default="freecad_ai_native_demo")
    parser.add_argument("--skip-mesh", action="store_true")
    return parser.parse_args()


def require(response, stage: str) -> dict:
    if response.status_code != 200:
        raise RuntimeError(f"{stage} failed ({response.status_code}): {response.text}")
    return response.json()


def top_face(module: dict) -> dict:
    candidates = [face for face in module.get("faces", []) if (face.get("normal") or [0, 0, 0])[2] > 0.9]
    if not candidates:
        raise RuntimeError(f"{module.get('source_label')} has no upward planar face")
    return max(candidates, key=lambda face: (face.get("centroid_m") or [0, 0, 0])[2])


def outer_side_face(module: dict) -> dict:
    candidates = [face for face in module.get("faces", []) if (face.get("normal") or [0, 0, 0])[0] < -0.9]
    if not candidates:
        raise RuntimeError(f"{module.get('source_label')} has no negative-X planar face")
    return min(candidates, key=lambda face: (face.get("centroid_m") or [0, 0, 0])[0])


def check_mesh(case: Path, bashrc: str, arguments: str, log_name: str) -> dict:
    command = (
        f"cd {shlex.quote(str(case))} && unset DESTDIR && "
        f"source {shlex.quote(bashrc)} >/dev/null 2>&1 && checkMesh -case . {arguments}"
    )
    completed = subprocess.run(["bash", "-c", command], capture_output=True, text=True, timeout=300)
    output = (completed.stdout or "") + (completed.stderr or "")
    (case / log_name).write_text(output, encoding="utf-8")
    failed = re.search(r"Failed\s+(\d+)\s+mesh checks", output)
    cells = re.search(r"(?:\bnCells:|^\s*cells:)\s*(\d+)", output, re.MULTILINE)
    concave = re.search(r"Concave cells .* number of cells:\s*(\d+)", output)
    non_ortho = re.search(r"Mesh non-orthogonality Max:\s*([0-9.eE+-]+)\s+average:\s*([0-9.eE+-]+)", output)
    skewness = re.search(r"Max skewness =\s*([0-9.eE+-]+)", output)
    return {
        "returncode": completed.returncode,
        "failed_checks": int(failed.group(1)) if failed else 0,
        "n_cells": int(cells.group(1)) if cells else None,
        "concave_cells": int(concave.group(1)) if concave else 0,
        "max_non_orthogonality": float(non_ortho.group(1)) if non_ortho else None,
        "average_non_orthogonality": float(non_ortho.group(2)) if non_ortho else None,
        "max_skewness": float(skewness.group(1)) if skewness else None,
        "log": log_name,
    }


def main() -> int:
    args = parse_args()
    source = args.source.expanduser().resolve()
    if not source.is_file():
        raise SystemExit(f"source does not exist: {source}")
    requested_case = openscad_api.CASES_ROOT / args.case_name
    if requested_case.exists():
        raise SystemExit(f"refusing to overwrite existing Case: {requested_case}")

    app = FastAPI()
    app.include_router(freecad_api.router)
    app.include_router(openscad_api.router)
    client = TestClient(app)
    with source.open("rb") as stream:
        imported = require(client.post(
            "/freecad/import",
            data={"case_name": args.case_name},
            files={"file": (source.name, stream, "application/octet-stream")},
        ), "import")
    geometry = imported["workflow_patch"]["geometry"]
    case = Path(imported["case_path"])
    imported_modules = list(geometry["params"]["modules"])
    first = imported_modules[0]

    transformed = require(client.post("/freecad/transform", json={
        "case_path": str(case),
        "base_revision_id": geometry["params"]["cad_revision_id"],
        "actor": "user",
        "transforms": {
            first["entity_id"]: {
                "mode": "relative",
                "translation_m": [0.1, 0.0, 0.0],
                "rotation": {"axis": [0, 0, 1], "angle_deg": 12, "center_m": first["centroid_m"]},
            },
        },
    }), "Transform3D")
    geometry = transformed["workflow_patch"]["geometry"]

    primitive = require(client.post("/freecad/primitives", json={
        "case_path": str(case),
        "base_revision_id": geometry["params"]["cad_revision_id"],
        "actor": "user",
        "primitive": {
            "kind": "enclosure", "name": "test_enclosure",
            "inner_size_m": [3.0, 2.4, 2.0], "wall_thickness_m": 0.1,
            "origin_m": [-0.7, -0.7, -0.7],
        },
    }), "create enclosure")
    geometry = primitive["workflow_patch"]["geometry"]
    enclosure = next(module for module in geometry["params"]["modules"] if module["source_label"] == "test_enclosure")
    assigned = require(client.post("/freecad/patches/upsert", json={
        "case_path": str(case), "name": "enclosure_top", "semantic": "wall",
        "face_ids": [top_face(enclosure)["face_id"]],
        "base_revision_id": geometry["params"]["cad_revision_id"], "actor": "user",
    }), "assign pre-edit patch")
    geometry = assigned["workflow_patch"]["geometry"]
    temporary_patch_id = geometry["params"]["cad_patch_manifest"]["groups"][0]["patch_id"]
    removed = require(client.post("/freecad/patches/delete", json={
        "case_path": str(case), "patch_id": temporary_patch_id,
        "base_revision_id": geometry["params"]["cad_revision_id"], "actor": "user",
    }), "remove pre-parameter patch")
    geometry = removed["workflow_patch"]["geometry"]

    parameter_preview = require(client.post("/freecad/parameters/preview", json={
        "case_path": str(case), "base_revision_id": geometry["params"]["cad_revision_id"],
        "edit": {"entity_id": enclosure["entity_id"], "parameter_name": "inner_z_m", "value_m": 2.2},
    }), "parameter preview")
    parameter_apply = require(client.post("/freecad/parameters/apply", json={
        "case_path": str(case), "base_revision_id": geometry["params"]["cad_revision_id"],
        "preview_id": parameter_preview["preview_id"], "actor": "user",
    }), "parameter apply")
    geometry = parameter_apply["workflow_patch"]["geometry"]
    enclosure = next(module for module in geometry["params"]["modules"] if module["source_label"] == "test_enclosure")
    obstacles = [module["entity_id"] for module in geometry["params"]["modules"] if module["source_label"] != "test_enclosure"]

    fluid_preview = require(client.post("/freecad/fluid-domain/preview", json={
        "case_path": str(case), "base_revision_id": geometry["params"]["cad_revision_id"],
        "enclosure_entity_id": enclosure["entity_id"], "obstacle_entity_ids": obstacles,
        "result_name": "cfd_fluid_domain",
    }), "fluid-domain preview")
    fluid_apply = require(client.post("/freecad/booleans/apply", json={
        "case_path": str(case), "base_revision_id": geometry["params"]["cad_revision_id"],
        "preview_id": fluid_preview["preview_id"], "actor": "user",
    }), "fluid-domain apply")
    geometry = fluid_apply["workflow_patch"]["geometry"]
    fluid = geometry["params"]["modules"][0]
    renamed = require(client.post("/freecad/entities/rename", json={
        "case_path": str(case), "entity_id": fluid["entity_id"], "name": "main_fluid_domain",
        "base_revision_id": geometry["params"]["cad_revision_id"], "actor": "AI",
    }), "rename fluid domain")
    geometry = renamed["workflow_patch"]["geometry"]
    fluid = geometry["params"]["modules"][0]
    wall = require(client.post("/freecad/patches/upsert", json={
        "case_path": str(case), "name": "ceiling_wall", "semantic": "wall",
        "face_ids": [top_face(fluid)["face_id"]],
        "base_revision_id": geometry["params"]["cad_revision_id"], "actor": "user",
    }), "assign ceiling patch")
    geometry = wall["workflow_patch"]["geometry"]
    outlet = require(client.post("/freecad/patches/upsert", json={
        "case_path": str(case), "name": "west_outlet", "semantic": "outlet",
        "face_ids": [outer_side_face(fluid)["face_id"]],
        "base_revision_id": geometry["params"]["cad_revision_id"], "actor": "user",
    }), "assign outlet patch")
    geometry = outlet["workflow_patch"]["geometry"]
    final_revision = geometry["params"]["cad_revision_id"]
    exported = require(client.post("/freecad/export", json={
        "case_path": str(case), "revision_id": final_revision, "format": "fcstd",
    }), "export")
    diff = require(client.post("/freecad/revisions/diff", json={
        "case_path": str(case),
        "left_revision_id": imported["workflow_patch"]["geometry"]["params"]["cad_revision_id"],
        "right_revision_id": final_revision,
    }), "revision diff")
    undone = require(client.post("/freecad/revisions/undo", json={
        "case_path": str(case), "base_revision_id": final_revision,
    }), "undo")
    restored = require(client.post("/freecad/revisions/redo", json={
        "case_path": str(case),
        "base_revision_id": undone["workflow_patch"]["geometry"]["params"]["cad_revision_id"],
    }), "redo")
    geometry = restored["workflow_patch"]["geometry"]
    validation = require(client.post("/freecad/validate", json={
        "case_path": str(case),
    }), "validate")

    summary = {
        "case_path": str(case),
        "source": str(source),
        "final_revision_id": geometry["params"]["cad_revision_id"],
        "revision_count": len(geometry["params"]["cad_revisions"]),
        "fluid_volume_m3": geometry["params"]["modules"][0]["volume_m3"],
        "patch_diagnostics": geometry["params"]["cad_patch_diagnostics"],
        "revision_diff": diff,
        "working_copy": exported,
        "validation": validation,
    }
    if not args.skip_mesh:
        mesh = require(client.post("/openscad/mesh", json={
            "case_name": case.name, "case_path": str(case),
            "pad_xy": 0.4, "pad_z_bottom": 0.3, "pad_z_top": 0.5,
            "cell_size": 0.35, "surf_lo": 2, "surf_hi": 2, "nproc": 4,
            "mesh_strategy": "custom", "min_refinement_cells": 20,
            "n_cells_between_levels": 2, "check_mesh_mode": "full",
            "surface_snap": True, "location_in_mesh": [2.0, 1.4, 1.2],
            "solver_profile": "fm-firefoam-v2306", "mesh_backend": "snappy",
        }), "snappy mesh")
        profile = get_solver("fm-firefoam-v2306")
        if profile is None:
            raise RuntimeError("FM v2306 solver profile is missing")
        strict_log = (case / "log.checkMesh").read_text(encoding="utf-8", errors="replace")
        strict_copy = case / "log.checkMesh.strict"
        strict_copy.write_text(strict_log, encoding="utf-8")
        summary["mesh_quality"] = mesh["params"].get("mesh_quality")
        summary["ordinary_check_mesh"] = check_mesh(case, profile.bashrc, "", "log.checkMesh.basic")
        summary["strict_check_mesh"] = check_mesh(
            case, profile.bashrc, "-allTopology -allGeometry", "log.checkMesh.strict",
        )
    summary_path = case / ".prepfoam" / "freecad" / "demo-summary.json"
    summary_path.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
