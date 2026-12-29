"""Geometry stage endpoints.

Wraps `scripts/geometry_builder.py` as a REST surface so the Vue
`GeometryBuilder` view can drive parametric rack creation from the browser.

The builder lives in the `viz311` conda environment (it ships with gmsh and
pyvista). The backend runs in the `visioncfd` environment, which intentionally
does not duplicate the heavy gmsh wheel — we shell out instead.
"""

from __future__ import annotations

import json
import math
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from core.native_geometry_preview import PREVIEW_MAX_BYTES, mesher_input_preview_path
from core.native_preview_jobs import request_native_preview
from pydantic import BaseModel, Field

from core.blockmesh_import import geometry_preview as blockmesh_geometry_preview
from core.blockmesh_import import (
    TUTORIAL_PROVENANCE,
    installed_gallery_tutorial_source,
    register_installed_tutorial_case,
    tutorial_provenance_for_working_copy,
)
from core.case_artifacts import uses_blockmesh_geometry
from core.case_paths import (
    DEFAULT_CASES_ROOT,
    case_path_from_name,
    current_workspace_trusted,
    validate_case_path,
)
from core.config import PROJECT_ROOT, settings
from core.example_cases import merge_example_case_cards
from core.solvers import SOLVERS
from core.templates import TEMPLATES, template_thumbnail_url

router = APIRouter(prefix="/geometry", tags=["geometry"])

BUILDER_SCRIPT = PROJECT_ROOT / "scripts" / "geometry_builder.py"
PREVIEW_SCRIPT = PROJECT_ROOT / "scripts" / "preview_render.py"
EXPORT_MESH_SCRIPT = PROJECT_ROOT / "scripts" / "export_mesh_data.py"
SNAPPY_SETUP_SCRIPT = PROJECT_ROOT / "scripts" / "snappy_setup.py"
SNAPPY_RUN_SCRIPT = PROJECT_ROOT / "scripts" / "snappy_run.py"
GMSH_PYTHON = Path(settings.prepfoam_viz_python)
CASES_ROOT = DEFAULT_CASES_ROOT
FOAM_BASHRC = Path(settings.prepfoam_openfoam_root) / "etc/bashrc"

# Single source of truth for "is this case meshed with gmsh tets or snappy
# hex?". Written by /geometry/generate, read by the solver pipeline to
# decide whether gmshToFoam is needed.
MESH_KIND_MARKER = ".viscfd_mesh_kind"


class RackRequest(BaseModel):
    case_name: str = Field("ui_case", description="Subdirectory under data/cases/")
    nx: int = Field(2, ge=1, le=12)
    ny: int = Field(2, ge=1, le=12)
    nz: int = Field(3, ge=1, le=8)
    unit: float = Field(1.0, gt=0.1, le=2.0)
    flue: float = Field(0.15, ge=0.0, le=1.0)
    base_z: float = Field(0.33, ge=0.0, le=2.0)
    pad_x: float = Field(1.5, ge=0.0, le=10.0)
    pad_y: float = Field(1.5, ge=0.0, le=10.0)
    pad_top: float = Field(1.5, ge=0.0, le=10.0)
    mesh_size_in: float = Field(0.22, gt=0.0, le=2.0)
    mesh_size_out: float = Field(0.55, gt=0.0, le=5.0)
    shelf_thickness: float = Field(0.0, ge=0.0, le=0.5,
                                   description="Thickness of the steel shelf under each box (0 = no shelf).")
    tier_gap: float = Field(0.0, ge=0.0, le=2.0,
                            description="Vertical air gap between top of one box and the next shelf above (0 = boxes stack flush).")
    # "snappy" = blockMesh + snappyHexMesh (hex cells, higher quality, default).
    # "gmsh"   = legacy gmsh tetra mesh (faster to generate, lower quality).
    mesh_method: str = Field("snappy", pattern="^(snappy|gmsh)$")


class GeometryResponse(BaseModel):
    case_path: str
    mesh_path: str
    nodes: int
    tets: int
    domain: list[float]
    stack: list[float]
    patches: list[str]
    params: dict
    param_annotations: list[dict] = []
    mesh_kind: str = "gmsh"


class TutorialGeometryRequest(BaseModel):
    case_path: str = Field(..., description="Template or derived tutorial case path")
    case_name: str = Field("", description="Optional output case name under data/cases")
    geometry_controls: dict = Field(default_factory=dict)
    build_mesh: bool = Field(False, description="If false, only update geometry preview metadata")


class TutorialWorkingCopyRequest(BaseModel):
    template_key: str = Field(
        ..., min_length=1, max_length=160, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$"
    )
    case_name: str = Field(
        "", max_length=160, pattern=r"^$|^[A-Za-z0-9][A-Za-z0-9._-]*$"
    )


@router.post("/generate", response_model=GeometryResponse)
def generate(req: RackRequest) -> GeometryResponse:
    case_dir = case_path_from_name(req.case_name)
    case_dir.mkdir(parents=True, exist_ok=True)

    overrides = req.model_dump(exclude={"case_name", "mesh_method"})
    overrides["mesh_size_min"] = min(overrides["mesh_size_in"] * 0.85, 0.18)
    overrides["mesh_size_max"] = max(overrides["mesh_size_out"] * 1.1, 0.6)

    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as cfg:
        json.dump(overrides, cfg)
        cfg_path = cfg.name

    try:
        proc = subprocess.run(
            [str(GMSH_PYTHON), str(BUILDER_SCRIPT),
             "--case", str(case_dir), "--config", cfg_path],
            capture_output=True, text=True, timeout=600,
        )
    finally:
        Path(cfg_path).unlink(missing_ok=True)

    if proc.returncode != 0:
        raise HTTPException(
            status_code=500,
            detail={"stage": "gmsh", "stderr": proc.stderr[-2000:]},
        )

    payload = _last_json_blob(proc.stdout)
    if payload is None:
        raise HTTPException(
            status_code=500,
            detail={"stage": "parse_builder_output", "stdout_tail": proc.stdout[-1000:]},
        )

    response = GeometryResponse(**payload, mesh_kind="gmsh")

    # snappyHexMesh branch: gmsh just gave us the Stack STL source; now
    # write the snappy dictionaries, run blockMesh + snappyHexMesh, and
    # report the resulting cell count in place of the tet count.
    if req.mesh_method == "snappy":
        try:
            response = _run_snappy(case_dir, req, response)
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(
                status_code=500,
                detail={"stage": "snappy_pipeline", "error": str(exc)},
            )

    # Marker — used by the solver pipeline to decide whether to run
    # gmshToFoam (gmsh case) or skip it (snappy case, polyMesh already exists).
    try:
        (case_dir / MESH_KIND_MARKER).write_text(response.mesh_kind + "\n")
    except OSError:
        pass

    # Sidecar — lets `/case/load` reconstruct the workflow without re-meshing.
    try:
        sidecar = case_dir / ".viscfd_metadata.json"
        sidecar.write_text(json.dumps({
            "schema_version": "1",
            "case_name": req.case_name,
            "workflow": {
                "caseName": req.case_name,
                "geometry": response.model_dump(),
            },
        }, indent=2))
    except OSError:
        pass

    if req.mesh_method == "snappy":
        request_native_preview(case_dir)
    return response


def _run_snappy(case_dir: Path, req: RackRequest, gmsh_resp: GeometryResponse) -> GeometryResponse:
    """Convert the just-built gmsh case into a snappyHexMesh case.

    Steps:
      1. snappy_setup → writes Stack.stl + blockMeshDict + snappyHexMeshDict
      2. snappy_run   → blockMesh, snappyHexMesh -overwrite, checkMesh
      3. Updates the response with the snappy mesh stats.
    """
    # Derive blockMesh resolution from the requested coarse cell size — this
    # ties the snappy base-grid density to the same UI parameter the user
    # already sets (h_out), so changing it actually changes the mesh.
    dom = gmsh_resp.domain
    coarse = max(req.mesh_size_out, 0.05)
    bm_nx = max(4, math.ceil(dom[0] / coarse))
    bm_ny = max(4, math.ceil(dom[1] / coarse))
    bm_nz = max(4, math.ceil(dom[2] / coarse))

    # Surface refinement levels — log2(coarse/fine) gives roughly how many
    # times snappy needs to halve the base cell to hit the requested fine
    # size near the Stack walls. Clamp so we never go below level 1 (some
    # refinement) or above level 4 (each level multiplies cell count ~8×).
    ratio = req.mesh_size_out / max(req.mesh_size_in, 1e-3)
    level = max(1, min(4, round(math.log2(max(ratio, 1.0)))))
    surf_lo = max(1, level - 1)
    surf_hi = level + 1
    surf_hi = min(surf_hi, 4)

    # 1) write STL + dicts (snappy_setup lives in viz311 env because it
    # imports meshio + numpy; that env has them).
    proc = subprocess.run(
        [str(GMSH_PYTHON), str(SNAPPY_SETUP_SCRIPT),
         "--src", str(case_dir), "--dst", str(case_dir),
         "--nx", str(bm_nx), "--ny", str(bm_ny), "--nz", str(bm_nz),
         "--surf-lo", str(surf_lo), "--surf-hi", str(surf_hi)],
        capture_output=True, text=True, timeout=120,
    )
    if proc.returncode != 0:
        raise HTTPException(
            status_code=500,
            detail={"stage": "snappy_setup",
                    "stderr": proc.stderr[-2000:],
                    "stdout_tail": proc.stdout[-1000:]},
        )

    # 2) run OpenFOAM mesh tools — uses bash + source FOAM_BASHRC internally.
    # Use the backend's own python (it's stdlib-only).
    proc = subprocess.run(
        [sys.executable, str(SNAPPY_RUN_SCRIPT), "--case", str(case_dir)],
        capture_output=True, text=True, timeout=1200,  # snappy can take a while
    )
    if proc.returncode != 0:
        # Surface the OpenFOAM log tail so the user can see what blew up.
        tail = ""
        for log_name in ("log.snappyHexMesh", "log.blockMesh"):
            f = case_dir / log_name
            if f.exists():
                tail = f"\n----- {log_name} -----\n" + f.read_text()[-2000:]
                break
        raise HTTPException(
            status_code=500,
            detail={"stage": "snappy_run",
                    "stderr": proc.stderr[-1000:],
                    "log_tail": tail},
        )

    stats = _last_json_blob(proc.stdout) or {}
    n_cells = int(stats.get("n_cells", 0))
    n_points = int(stats.get("n_points", 0))
    patches = stats.get("patches") or gmsh_resp.patches

    # Update the response: "tets" field now reports total cell count
    # (still useful as the "how big is my mesh" knob in the UI), and the
    # patches list comes from polyMesh/boundary which may differ slightly
    # from the gmsh physical groups (e.g. snappy may rename "Stack" but in
    # our setup the patchInfo block preserves it).
    return gmsh_resp.model_copy(update={
        "tets": n_cells or gmsh_resp.tets,
        "nodes": n_points or gmsh_resp.nodes,
        "patches": patches,
        "mesh_kind": "snappyHexMesh",
    })


class PreviewRequest(BaseModel):
    case_path: str = Field(..., description="Absolute path to a case dir containing mesh.msh")
    view: str = Field("three_quarter", description="three_quarter | top | side")


class PreviewPatch(BaseModel):
    name: str
    color: list[float]
    n_triangles: int


class PreviewResponse(BaseModel):
    case_path: str
    case_name: str
    view: str
    view_url: str
    patches: list[PreviewPatch]
    domain_bounds: list[float]


@router.post("/preview", response_model=PreviewResponse)
def preview(req: PreviewRequest) -> PreviewResponse:
    """Render the parametric geometry as a patch-coloured PNG (no VLM call).

    Used by the central viewport to show the current geometry.
    """
    case = validate_case_path(req.case_path)
    if not (case / "mesh.msh").exists():
        raise HTTPException(404, "mesh.msh not found — generate geometry first")

    proc = subprocess.run(
        [str(GMSH_PYTHON), str(PREVIEW_SCRIPT),
         "--case", str(case), "--views", req.view],
        capture_output=True, text=True, timeout=180,
        env={"PATH": "/usr/bin:/bin", "PYVISTA_OFF_SCREEN": "true", "DISPLAY": ":99"},
    )
    if proc.returncode != 0:
        raise HTTPException(500, detail={"stage": "preview_render",
                                         "stderr": proc.stderr[-1500:]})

    payload = _last_json_blob(proc.stdout)
    if payload is None or not payload.get("views"):
        raise HTTPException(500, detail={"stage": "parse_preview_output",
                                         "stdout_tail": proc.stdout[-800:]})

    view_meta = payload["views"][0]
    return PreviewResponse(
        case_path=str(case),
        case_name=case.name,
        view=view_meta["view"],
        view_url=view_meta["static_url"],
        patches=[PreviewPatch(**p) for p in payload["patches"]],
        domain_bounds=payload["domain_bounds"],
    )


class MeshDataRequest(BaseModel):
    case_path: str = Field(..., description="Absolute path to a case dir containing mesh.msh")
    mode: str = Field("smooth", description="'smooth' (STL / parametric, clean) or 'mesh' (actual polyMesh boundary)")


@router.get("/native-preview")
def native_preview(case_path: str, retry: bool = False, prefer_source: bool = False):
    case = validate_case_path(case_path)
    if prefer_source:
        source = mesher_input_preview_path(case)
        if source and source.resolve().is_relative_to(case) and source.is_file():
            if 0 < source.stat().st_size <= PREVIEW_MAX_BYTES:
                return FileResponse(source, media_type="model/gltf-binary", headers={"Cache-Control": "private, no-cache"})
    status, path = request_native_preview(case, retry=retry)
    if status == "pending":
        return JSONResponse({"status": "building"}, status_code=202, headers={"Cache-Control": "no-store", "Retry-After": "2"})
    if status == "failed":
        raise HTTPException(422, detail={"code": "native_preview_failed"})
    if path is None:
        raise HTTPException(404, detail={"code": "geometry_data_missing"})
    return FileResponse(path, media_type="model/gltf-binary", headers={"Cache-Control": "private, no-cache"})


@router.post("/mesh-data")
def mesh_data(req: MeshDataRequest) -> dict:
    """Return per-patch boundary triangles as JSON for the Three.js viewer.

    For each physical group, vertices + indices are remapped to a local
    point array (only points actually used by that patch) so the wire
    transfer stays compact.
    """
    case = validate_case_path(req.case_path)
    if uses_blockmesh_geometry(case):
        preview = blockmesh_geometry_preview(case, current_workspace_trusted(), allow_build=False)
        return preview
    has_msh = (case / "mesh.msh").exists()
    has_polymesh_vtk = (case / "VTK").exists()
    if not (has_msh or has_polymesh_vtk):
        raise HTTPException(
            404,
            {"code": "geometry_data_missing", "message": "Geometry preview has not been generated for this Case."},
        )

    mode = req.mode if req.mode in ("smooth", "mesh") else "smooth"
    proc = subprocess.run(
        [str(GMSH_PYTHON), str(EXPORT_MESH_SCRIPT), "--case", str(case), "--mode", mode],
        capture_output=True, text=True, timeout=60,
    )
    if proc.returncode == 3:  # A regional result tree may have no global boundary.
        raise HTTPException(404, detail={"code": "geometry_data_missing"})
    if proc.returncode != 0:
        raise HTTPException(500, detail={"stage": "export_mesh_data",
                                         "stderr": proc.stderr[-1500:]})
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise HTTPException(500, detail={"stage": "parse_mesh_data",
                                         "error": str(exc),
                                         "stdout_tail": proc.stdout[-800:]})


@router.post("/tutorial/apply_geometry")
def apply_tutorial_geometry(req: TutorialGeometryRequest) -> dict:
    """Clone an OpenFOAM tutorial template with new geometry controls.

    The immutable template under data/cases/Templates/OpenFOAM is kept intact.
    The edited geometry is written to a top-level derived case and loaded by
    the frontend as the active case.
    """
    current = validate_case_path(req.case_path)
    meta = _read_tutorial_metadata(current)
    params = ((meta.get("workflow") or {}).get("geometry") or {}).get("params") or {}
    if params.get("source") != "openfoam_tutorial":
        raise HTTPException(400, "case is not an OpenFOAM tutorial template")
    template_key = str(params.get("template_key") or current.name)
    template_case = CASES_ROOT / "Templates" / "OpenFOAM" / template_key
    if not template_case.exists():
        raise HTTPException(404, f"template case not found: {template_case}")

    mode = str(params.get("geometry_control_mode") or _tutorial_default_mode(template_key))
    controls = _tutorial_default_controls(params, template_key)
    controls.update(_clean_controls(req.geometry_controls))
    if not req.build_mesh:
        workflow_patch = _tutorial_preview_workflow_patch(current, meta, controls)
        return {
            "case_name": workflow_patch["caseName"],
            "case_path": str(current),
            "workflow_patch": workflow_patch,
        }

    out_name = _sanitize_case_name(req.case_name or f"{template_key}_geometry")
    target = _next_free_case(CASES_ROOT / out_name)
    shutil.copytree(
        template_case,
        target,
        ignore=shutil.ignore_patterns("processor*", "postProcessing", "VTK", "log.*"),
    )
    _remove_generated_openfoam_outputs(target)

    if mode == "single_hex_blockmesh":
        _rewrite_single_hex_block_mesh(target / "system" / "blockMeshDict", controls)
        commands = ["rm -rf constant/polyMesh", "blockMesh", "foamToVTK"]
    elif mode == "blockmesh_bbox":
        _rewrite_block_mesh_bbox(
            target / "system" / "blockMeshDict",
            controls,
            _tutorial_default_controls(params, template_key),
        )
        commands = ["rm -rf constant/polyMesh", "blockMesh", "foamToVTK"]
    elif mode == "import_scale":
        commands = [
            "rm -rf 0 constant/polyMesh",
            "cp -r 0.orig 0",
            f"ansysToFoam ${{FOAM_TUTORIALS}}/resources/geometry/flange.ans -scale {controls['import_scale']}",
            "foamToVTK",
        ]
    else:
        raise HTTPException(400, f"no geometry control implementation for {template_key} ({mode})")
    _run_openfoam_commands(target, commands)

    workflow_patch = _tutorial_workflow_patch(target, meta, controls)
    (target / ".viscfd_metadata.json").write_text(json.dumps({
        "schema_version": "1",
        "case_name": target.name,
        "workflow": workflow_patch,
    }, indent=2) + "\n")
    request_native_preview(target)
    return {
        "case_name": target.name,
        "case_path": str(target),
        "workflow_patch": workflow_patch,
    }


@router.post("/tutorial/create_working_copy")
def create_tutorial_working_copy(req: TutorialWorkingCopyRequest) -> dict:
    template_case = _tutorial_case_for_key(req.template_key)
    source_record = installed_gallery_tutorial_source(req.template_key)
    out_name = _sanitize_case_name(req.case_name or f"{req.template_key}_case")
    target = _next_free_case(CASES_ROOT / out_name)
    CASES_ROOT.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".prepfoam-example-", dir=CASES_ROOT))
    try:
        for name in ("0", "0.orig", "constant", "system"):
            source = template_case / name
            if source.is_dir():
                shutil.copytree(source, staging / name, symlinks=False)
        for name in (
            "Allrun",
            "Allclean",
            ".viscfd_mesh_kind",
            ".prepfoam_materials.json",
            ".prepfoam_sources.json",
            ".prepfoam_monitors.json",
            ".prepfoam_physics.json",
            ".prepfoam_surface_film.json",
        ):
            source = template_case / name
            if source.is_file():
                shutil.copy2(source, staging / name)

        preview_path = _copy_tutorial_boundary_preview(template_case, staging)

        metadata_path = template_case / ".viscfd_metadata.json"
        if metadata_path.is_file():
            metadata = json.loads(metadata_path.read_text())
            workflow = dict(metadata.get("workflow") or {})
            geometry = dict(workflow.get("geometry") or {})
            params = dict(geometry.get("params") or {})
            params.update({
                "working_copy_of": req.template_key,
                "report": "",
                "result": "",
                "cover": "",
                "cover_animation": "",
            })
            if (
                (staging / "system" / "blockMeshDict").is_file()
                and not (staging / "system" / "snappyHexMeshDict").is_file()
            ):
                params["source"] = "openfoam-blockmesh"
            geometry.update({
                "case_path": str(target),
                "mesh_path": "",
                "params": params,
            })
            workflow.update({"caseName": target.name, "geometry": geometry})
            metadata.update({"case_name": target.name, "workflow": workflow})
            (staging / ".viscfd_metadata.json").write_text(
                json.dumps(metadata, indent=2) + "\n"
            )

        provenance = staging / ".prepfoam" / "tutorial-working-copy.json"
        provenance.parent.mkdir(parents=True, exist_ok=True)
        provenance.write_text(json.dumps({
            "schema_version": 1,
            "template_key": req.template_key,
            "template_case": template_case.name,
            "created_at": datetime.now().isoformat(timespec="seconds"),
            "historical_results_copied": False,
            "boundary_preview": preview_path,
        }, indent=2) + "\n")
        if source_record:
            tutorial_source = staging / TUTORIAL_PROVENANCE
            tutorial_source.parent.mkdir(parents=True, exist_ok=True)
            tutorial_source.write_text(json.dumps(
                tutorial_provenance_for_working_copy(req.template_key, source_record),
                indent=2,
            ) + "\n")
        from core.case_guide import write_initial_guide
        write_initial_guide(staging, name=target.name, case_path=str(target))
        staging.replace(target)
        if source_record:
            register_installed_tutorial_case(target, source_record)
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    request_native_preview(target)
    return {
        "case_name": target.name,
        "case_path": str(target),
        "template_key": req.template_key,
        "historical_results_copied": False,
        "boundary_preview": preview_path,
    }


def _read_tutorial_metadata(case: Path) -> dict:
    sidecar = case / ".viscfd_metadata.json"
    if not sidecar.exists():
        raise HTTPException(400, "tutorial metadata sidecar missing")
    try:
        return json.loads(sidecar.read_text())
    except json.JSONDecodeError:
        raise HTTPException(400, "tutorial metadata sidecar is invalid JSON")


def _clean_controls(raw: dict) -> dict:
    out = {}
    for key, value in raw.items():
        try:
            out[str(key)] = float(value)
        except (TypeError, ValueError):
            continue
    for key in ("cells_x", "cells_y", "cells_z"):
        if key in out:
            out[key] = int(max(1, round(out[key])))
    return out


def _tutorial_default_mode(template_key: str) -> str:
    if template_key in {"icofoam_cavity", "buoyant_cavity"}:
        return "single_hex_blockmesh"
    if template_key == "laplacian_flange":
        return "import_scale"
    return "blockmesh_bbox"


def _tutorial_default_controls(params: dict, template_key: str) -> dict:
    metadata_controls = params.get("geometry_controls")
    if isinstance(metadata_controls, dict) and metadata_controls:
        return dict(metadata_controls)
    if template_key == "icofoam_cavity":
        return {"length_x": 0.1, "length_y": 0.1, "thickness_z": 0.01, "cells_x": 20, "cells_y": 20, "cells_z": 1}
    if template_key == "buoyant_cavity":
        return {"length_x": 0.076, "length_y": 2.18, "thickness_z": 0.52, "cells_x": 35, "cells_y": 150, "cells_z": 15}
    if template_key == "laplacian_flange":
        return {"import_scale": 0.001}
    return {}


def _rewrite_single_hex_block_mesh(path: Path, controls: dict) -> None:
    lx = _positive(controls.get("length_x"), "length_x")
    ly = _positive(controls.get("length_y"), "length_y")
    lz = _positive(controls.get("thickness_z"), "thickness_z")
    nx = int(_positive(controls.get("cells_x"), "cells_x"))
    ny = int(_positive(controls.get("cells_y"), "cells_y"))
    nz = int(_positive(controls.get("cells_z"), "cells_z"))
    text = path.read_text()
    vertices = f"""vertices
(
    (0 0 0)
    ({lx:g} 0 0)
    ({lx:g} {ly:g} 0)
    (0 {ly:g} 0)
    (0 0 {lz:g})
    ({lx:g} 0 {lz:g})
    ({lx:g} {ly:g} {lz:g})
    (0 {ly:g} {lz:g})
);"""
    text = re.sub(r"scale\s+[^;]+;", "scale   1;", text)
    text = re.sub(r"vertices\s*\([^;]*?\);", vertices, text, flags=re.DOTALL)
    text = re.sub(
        r"hex\s*\(0 1 2 3 4 5 6 7\)\s*\([^)]+\)",
        f"hex (0 1 2 3 4 5 6 7) ({nx} {ny} {nz})",
        text,
    )
    path.write_text(text)


def _rewrite_block_mesh_bbox(path: Path, controls: dict, defaults: dict) -> None:
    text = path.read_text()
    scale = _block_mesh_scale(text)
    vertices_text = _extract_block(text, "vertices")
    vertices = _parse_vectors(vertices_text)
    if not vertices:
        raise HTTPException(400, "blockMeshDict vertices could not be parsed")
    physical = [(x * scale, y * scale, z * scale) for x, y, z in vertices]
    xs, ys, zs = zip(*physical)
    old_min = [min(xs), min(ys), min(zs)]
    old_len = [max(xs) - old_min[0], max(ys) - old_min[1], max(zs) - old_min[2]]
    new_len = [
        _positive(controls.get("length_x", old_len[0]), "length_x"),
        _positive(controls.get("length_y", old_len[1]), "length_y"),
        _positive(controls.get("thickness_z", old_len[2]), "thickness_z"),
    ]

    def transform(x: float, y: float, z: float) -> tuple[float, float, float]:
        old = [x * scale, y * scale, z * scale]
        out = []
        for value, mn, span, target in zip(old, old_min, old_len, new_len):
            frac = 0.0 if abs(span) < 1e-12 else (value - mn) / span
            out.append(frac * target)
        return (out[0], out[1], out[2])

    replacement = "vertices\n(\n" + "\n".join(
        f"    ({x:g} {y:g} {z:g})" for x, y, z in (transform(*v) for v in vertices)
    ) + "\n);"
    text = _replace_named_block(text, "vertices", replacement)
    text = re.sub(r"scale\s+[^;]+;", "scale   1;", text, count=1)

    def origin_repl(match: re.Match) -> str:
        x, y, z = transform(float(match.group(1)), float(match.group(2)), float(match.group(3)))
        return f"origin ({x:g} {y:g} {z:g})"
    text = re.sub(r"origin\s*\(([-+0-9.eE]+)\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)\)", origin_repl, text)

    default_cells = [
        max(float(defaults.get("cells_x", controls.get("cells_x", 1))), 1.0),
        max(float(defaults.get("cells_y", controls.get("cells_y", 1))), 1.0),
        max(float(defaults.get("cells_z", controls.get("cells_z", 1))), 1.0),
    ]
    target_cells = [
        max(float(controls.get("cells_x", default_cells[0])), 1.0),
        max(float(controls.get("cells_y", default_cells[1])), 1.0),
        max(float(controls.get("cells_z", default_cells[2])), 1.0),
    ]
    ratios = [target_cells[i] / default_cells[i] for i in range(3)]

    def cells_repl(match: re.Match) -> str:
        cells = [max(1, round(float(match.group(i + 1)) * ratios[i])) for i in range(3)]
        return f"({cells[0]} {cells[1]} {cells[2]})"
    text = re.sub(r"\((\d+)\s+(\d+)\s+(\d+)\)(?=\s*(?:simpleGrading|edgeGrading))", cells_repl, text)
    path.write_text(text)


def _block_mesh_scale(text: str) -> float:
    match = re.search(r"\bscale\s+([-+0-9.eE]+)\s*;", text)
    return float(match.group(1)) if match else 1.0


def _extract_block(text: str, name: str) -> str:
    match = re.search(rf"\b{name}\s*\((.*?)\)\s*;", text, flags=re.DOTALL)
    return match.group(1) if match else ""


def _replace_named_block(text: str, name: str, replacement: str) -> str:
    return re.sub(rf"\b{name}\s*\(.*?\)\s*;", replacement, text, count=1, flags=re.DOTALL)


def _parse_vectors(text: str) -> list[tuple[float, float, float]]:
    return [
        (float(x), float(y), float(z))
        for x, y, z in re.findall(r"\(([-+0-9.eE]+)\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)\)", text)
    ]


def _positive(value: object, name: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise HTTPException(400, f"{name} must be numeric")
    if number <= 0:
        raise HTTPException(400, f"{name} must be > 0")
    return number


def _run_openfoam_commands(case: Path, commands: list[str]) -> None:
    for command in commands:
        log_name = re.sub(r"[^A-Za-z0-9_.-]+", "_", command.split()[0])
        full = (
            f"cd '{case}' && "
            f"source '{FOAM_BASHRC}' >/dev/null 2>&1 && "
            f"{command} > 'log.{log_name}' 2>&1"
        )
        rc = subprocess.run(["bash", "-c", full]).returncode
        if rc != 0:
            log = case / f"log.{log_name}"
            tail = log.read_text(errors="replace")[-1200:] if log.exists() else ""
            raise HTTPException(500, detail={"stage": command, "log_tail": tail})


def _remove_generated_openfoam_outputs(case: Path) -> None:
    for child in case.iterdir():
        if child.name == "0":
            continue
        if child.is_dir() and (_is_time_dir(child.name) or child.name in {"VTK", "postProcessing"} or child.name.startswith("processor")):
            shutil.rmtree(child)
    for log in case.glob("log.*"):
        log.unlink()


def _tutorial_workflow_patch(case: Path, template_meta: dict, controls: dict) -> dict:
    old_workflow = template_meta.get("workflow") or {}
    old_geometry = dict(old_workflow.get("geometry") or {})
    params = dict(old_geometry.get("params") or {})
    params["geometry_controls"] = controls
    geometry = _geometry_from_polymesh(case)
    geometry["params"] = params
    geometry["param_annotations"] = _tutorial_param_annotations(params.get("template_key", ""), controls, geometry["domain"])
    geometry["case_path"] = str(case)
    return {
        "caseName": case.name,
        "geometry": geometry,
        "solverConfig": old_workflow.get("solverConfig") or {"application": params.get("solver", ""), "bootstrap_template": False},
    }


def _tutorial_preview_workflow_patch(case: Path, template_meta: dict, controls: dict) -> dict:
    old_workflow = template_meta.get("workflow") or {}
    old_geometry = dict(old_workflow.get("geometry") or {})
    params = dict(old_geometry.get("params") or {})
    params["geometry_controls"] = controls
    params["mesh_pending"] = True
    template_key = str(params.get("template_key") or case.name)
    domain = _tutorial_domain_from_controls(template_key, controls, old_geometry.get("domain") or [0, 0, 0])
    geometry = {
        **old_geometry,
        "case_path": str(case),
        "domain": domain,
        "nodes": 0,
        "tets": 0,
        "mesh_kind": "geometry_preview",
        "params": params,
        "param_annotations": _tutorial_param_annotations(template_key, controls, domain),
    }
    return {
        "caseName": old_workflow.get("caseName") or case.name,
        "geometry": geometry,
        "solverConfig": old_workflow.get("solverConfig") or {"application": params.get("solver", ""), "bootstrap_template": False},
    }


def _tutorial_domain_from_controls(template_key: str, controls: dict, fallback: list[float]) -> list[float]:
    if all(k in controls for k in ("length_x", "length_y", "thickness_z")):
        return [
            float(controls.get("length_x", fallback[0] if len(fallback) > 0 else 0.0)),
            float(controls.get("length_y", fallback[1] if len(fallback) > 1 else 0.0)),
            float(controls.get("thickness_z", fallback[2] if len(fallback) > 2 else 0.0)),
        ]
    if template_key == "laplacian_flange":
        scale = float(controls.get("import_scale", 0.001))
        default_controls = {"import_scale": 0.001}
        old_scale = float(default_controls.get("import_scale", scale)) or scale
        ratio = scale / old_scale
        return [float(v) * ratio for v in fallback]
    return fallback


def _geometry_from_polymesh(case: Path) -> dict:
    points = _read_foam_points(case / "constant" / "polyMesh" / "points")
    patches = _read_boundary_names(case / "constant" / "polyMesh" / "boundary")
    if points:
        xs, ys, zs = zip(*points)
        domain = [float(max(xs) - min(xs)), float(max(ys) - min(ys)), float(max(zs) - min(zs))]
    else:
        domain = [0.0, 0.0, 0.0]
    return {
        "mesh_path": "",
        "nodes": len(points),
        "tets": 0,
        "domain": domain,
        "stack": [0.0, 0.0, 0.0],
        "patches": patches,
        "param_annotations": [],
        "mesh_kind": "openfoam_polyMesh",
    }


def _tutorial_param_annotations(template_key: str, controls: dict, domain: list[float]) -> list[dict]:
    if template_key == "laplacian_flange":
        return [{
            "param": "import_scale",
            "kind": "highlight_boxes",
            "label": "Import scale",
            "value": controls.get("import_scale", 0.001),
            "boxes": [{"min": [0, 0, 0], "max": domain}],
        }]

    lx = float(controls.get("length_x", domain[0] or 1.0))
    ly = float(controls.get("length_y", domain[1] or 1.0))
    lz = float(controls.get("thickness_z", domain[2] or 1.0))
    nx = int(controls.get("cells_x", 1))
    ny = int(controls.get("cells_y", 1))
    nz = int(controls.get("cells_z", 1))
    z_mid = lz * 0.5
    return [
        {
            "param": "length_x", "kind": "dimension", "label": "Length x",
            "value": lx, "unit_str": " m",
            "p0": [0, 0, z_mid], "p1": [lx, 0, z_mid],
            "offset_dir": [0, -1, 0], "offset": max(ly * 0.08, lz * 0.8, 0.02),
        },
        {
            "param": "length_y", "kind": "dimension", "label": "Length y",
            "value": ly, "unit_str": " m",
            "p0": [lx, 0, z_mid], "p1": [lx, ly, z_mid],
            "offset_dir": [1, 0, 0], "offset": max(lx * 0.08, lz * 0.8, 0.02),
        },
        {
            "param": "thickness_z", "kind": "dimension", "label": "Thickness z",
            "value": lz, "unit_str": " m",
            "p0": [0, 0, 0], "p1": [0, 0, lz],
            "offset_dir": [-1, -1, 0], "offset": max(min(lx, ly) * 0.08, 0.02),
        },
        {
            "param": "cells_x", "kind": "dimension", "label": "Cells x",
            "value": nx, "unit_str": " cells",
            "p0": [0, ly, lz], "p1": [lx, ly, lz],
            "offset_dir": [0, 1, 0], "offset": max(ly * 0.08, lz * 0.8, 0.02),
        },
        {
            "param": "cells_y", "kind": "dimension", "label": "Cells y",
            "value": ny, "unit_str": " cells",
            "p0": [0, 0, lz], "p1": [0, ly, lz],
            "offset_dir": [-1, 0, 0], "offset": max(lx * 0.08, lz * 0.8, 0.02),
        },
        {
            "param": "cells_z", "kind": "dimension", "label": "Cells z",
            "value": nz, "unit_str": " cells",
            "p0": [lx, ly, 0], "p1": [lx, ly, lz],
            "offset_dir": [1, 1, 0], "offset": max(min(lx, ly) * 0.08, 0.02),
        },
    ]


def _read_foam_points(path: Path) -> list[tuple[float, float, float]]:
    if not path.exists():
        return []
    text = path.read_text(errors="ignore")
    return [
        (float(x), float(y), float(z))
        for x, y, z in re.findall(r"\(([-+0-9.eE]+)\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)\)", text)
    ]


def _read_boundary_names(path: Path) -> list[str]:
    if not path.exists():
        return []
    return re.findall(r"^\s{4}([A-Za-z_][\w_]*)\s*$", path.read_text(errors="ignore"), flags=re.MULTILINE)


def _is_time_dir(name: str) -> bool:
    try:
        float(name)
        return True
    except ValueError:
        return False


def _sanitize_case_name(name: str) -> str:
    out = "".join(c if c.isalnum() or c in "._-" else "_" for c in name)
    return out or "tutorial_geometry"


def _tutorial_case_for_key(template_key: str) -> Path:
    root = CASES_ROOT / "Templates" / "OpenFOAM"
    if not root.is_dir():
        raise HTTPException(404, "OpenFOAM example catalog is unavailable")
    for metadata_path in root.glob("*/template.json"):
        try:
            metadata = json.loads(metadata_path.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        if template_key in {str(metadata.get("key") or ""), metadata_path.parent.name}:
            return metadata_path.parent
    raise HTTPException(404, f"OpenFOAM example not found: {template_key}")


def _copy_tutorial_boundary_preview(source: Path, target: Path) -> str:
    for vtk_root in sorted(path for path in source.glob("VTK*") if path.is_dir()):
        snapshots = sorted(path for path in vtk_root.iterdir() if path.is_dir())
        for snapshot in snapshots:
            boundary = snapshot / "boundary"
            if not boundary.is_dir():
                continue
            relative = boundary.relative_to(source)
            shutil.copytree(boundary, target / relative, symlinks=False)
            return relative.as_posix()
    return ""


def _next_free_case(path: Path) -> Path:
    if not path.exists():
        return path
    i = 2
    while True:
        candidate = path.with_name(f"{path.name}_{i}")
        if not candidate.exists():
            return candidate
        i += 1


@router.get("/cases")
def list_cases() -> dict:
    if not CASES_ROOT.exists():
        return {"cases": []}
    cases = []
    for child in sorted(CASES_ROOT.iterdir()):
        if not child.is_dir() or child.name.startswith("_tpl_"):
            continue
        mesh = child / "mesh.msh"
        cases.append({
            "name": child.name,
            "path": str(child),
            "has_mesh": mesh.exists(),
            "mesh_bytes": mesh.stat().st_size if mesh.exists() else 0,
        })
    return {"cases": cases}


class TemplateCard(BaseModel):
    key: str
    name: str
    caption: str
    thumbnail_url: str
    cover_animation_url: str = ""
    params: dict
    kind: str = "parametric_rack"
    example_prompt: str = ""
    solver: str = ""
    category: str = ""
    case_path: str = ""
    report_url: str = ""
    result_url: str = ""
    source_type: str = "example"
    badge_label: str = "Example"
    tutorial_derived: bool = False
    openfoam_version: str = ""
    runtime_version: str = ""
    version_match: bool | None = None
    foam_distribution: str = "OpenFOAM"
    favorite: bool = False
    origin: str = "builtin"
    removable: bool = True


@router.get("/templates")
def list_templates() -> dict:
    """Return the gallery cards shown in the empty-state Viewport.

    Each card exposes the parametric overrides the frontend should POST to
    `/geometry/generate` when the user picks a template, plus a static URL
    for the pre-rendered thumbnail seeded by `scripts/seed_templates.py`.

    `kind` discriminates the UI flow: AI freeform cards open the OpenSCAD
    prompt panel, while OpenFOAM tutorial cards load an existing case.
    """
    cards = []
    for tpl in TEMPLATES:
        thumb_rel = template_thumbnail_url(tpl.key)
        thumb_abs = CASES_ROOT / f"_tpl_{tpl.key}" / "preview" / "preview_three_quarter.png"
        cards.append(TemplateCard(
            key=tpl.key, name=tpl.name, caption=tpl.caption,
            thumbnail_url=thumb_rel if thumb_abs.exists() else "",
            params=tpl.params, kind=tpl.kind, example_prompt=tpl.example_prompt,
        ))
    cards.extend(_openfoam_tutorial_cards())
    merged, hidden = merge_example_case_cards([c.model_dump() for c in cards])
    configured_versions = sorted({f"OpenFOAM-{profile.openfoam_version}" for profile in SOLVERS})
    configured_solvers = sorted({profile.application for profile in SOLVERS})
    configured_distributions = sorted({
        "FM FireFOAM" if profile.key.startswith("fm-") else "OpenFOAM"
        for profile in SOLVERS
    })
    return {
        "templates": merged,
        "hidden_builtin": hidden,
        "gallery_filters": {
            "openfoam_versions": configured_versions,
            "foam_distributions": configured_distributions,
            "solvers": configured_solvers,
        },
    }


def _version_from_source(*values: str) -> str:
    for value in values:
        match = re.search(r"OpenFOAM[-_]?v?([0-9A-Za-z.]+)", value, re.IGNORECASE)
        if match:
            return f"OpenFOAM-v{match.group(1)}"
    return "unknown"


def _openfoam_tutorial_cards() -> list[TemplateCard]:
    root = CASES_ROOT / "Templates" / "OpenFOAM"
    cards: list[TemplateCard] = []
    from core.blockmesh_import import PITZDAILY_SOURCE, PITZDAILY_TEMPLATE_ID
    if (PITZDAILY_SOURCE / "system" / "blockMeshDict").is_file():
        cards.append(TemplateCard(
            key=PITZDAILY_TEMPLATE_ID,
            name="pitzDaily",
            caption="OpenFOAM v2206 official 2D simpleFoam Tutorial · dictionary-first editable copy",
            thumbnail_url="",
            params={"source": "openfoam-blockmesh", "dimensionality": 2},
            kind="openfoam_tutorial_source",
            solver="simpleFoam",
            category="Incompressible",
            case_path=str(PITZDAILY_SOURCE),
            source_type="tutorial",
            badge_label="Tutorial",
            tutorial_derived=True,
            openfoam_version=_version_from_source(str(PITZDAILY_SOURCE)),
        ))
    if not root.is_dir():
        return cards
    for meta_path in sorted(root.glob("*/template.json")):
        case = meta_path.parent
        try:
            meta = json.loads(meta_path.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        cover = str(meta.get("cover") or "")
        cover_animation = str(meta.get("cover_animation") or "")
        result = str(meta.get("result") or "")
        cover_abs = case / cover if cover else None
        cover_animation_abs = case / cover_animation if cover_animation else None
        result_abs = case / result if result else None
        rel_case = case.relative_to(CASES_ROOT).as_posix()
        source_text = " ".join(str(meta.get(key) or "") for key in (
            "source", "source_path", "solver_profile", "profile_id",
        ))
        profile_text = source_text.lower()
        cards.append(TemplateCard(
            key=str(meta.get("key") or case.name),
            name=str(meta.get("title") or case.name),
            caption=str(meta.get("description") or ""),
            thumbnail_url=f"/results/static/{rel_case}/{cover}" if cover_abs and cover_abs.exists() else "",
            cover_animation_url=(
                f"/results/static/{rel_case}/{cover_animation}"
                if cover_animation_abs and cover_animation_abs.exists()
                else ""
            ),
            params={},
            kind="openfoam_tutorial",
            solver=str(meta.get("solver") or ""),
            category=str(meta.get("category") or ""),
            case_path=str(case),
            report_url=f"/results/static/{rel_case}/REPORT.md" if (case / "REPORT.md").exists() else "",
            result_url=f"/results/static/{rel_case}/{result}" if result_abs and result_abs.exists() else "",
            source_type="tutorial",
            badge_label="Tutorial",
            tutorial_derived=True,
            openfoam_version=_version_from_source(source_text),
            foam_distribution="FM FireFOAM" if "fm-firefoam" in profile_text else "OpenFOAM",
        ))
    return cards


def _last_json_blob(stdout: str) -> dict | None:
    """Find the last top-level JSON object embedded in stdout."""
    depth = 0
    start = -1
    last = None
    for i, ch in enumerate(stdout):
        if ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0 and start >= 0:
                last = stdout[start : i + 1]
                start = -1
    if last is None:
        return None
    try:
        return json.loads(last)
    except json.JSONDecodeError:
        return None
