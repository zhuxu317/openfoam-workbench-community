from __future__ import annotations

import json
import errno
import hashlib
import os
import re
import shutil
import stat
import sys
import subprocess
import tempfile
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from api.geometry import GeometryResponse
from api.openscad import _preview_module
from core.case_paths import DEFAULT_CASES_ROOT, validate_case_path
from core.config import PROJECT_ROOT, settings
from core.freecad_geometry import (
    CadPatchGroup,
    CadPatchManifest,
    CadEntityNames,
    CadParameterEdit,
    CadFaceSelector,
    CadModelSpec,
    CadSourceRef,
    CadBooleanOperation,
    CadPrimitive,
    CadPrimitiveRecord,
    FREECAD_CAPABILITIES,
    FREECAD_CAPABILITY_PROFILE,
    FREECAD_MANIFEST,
    FREECAD_RELATIVE,
    FREECAD_SOURCE_REF,
    Transform3DInput,
    canonical_transform,
    active_source_path,
    edit_primitive_parameter,
    editable_primitive_parameters,
    confirm_patch_rematch,
    load_patch_manifest,
    load_freecad_manifest,
    load_entity_names,
    load_source_ref,
    freecad_source_summary,
    manifest_body_descriptors,
    load_model_spec,
    manifest_face_ids,
    resolve_transform_input,
    rematch_patch_manifest,
    patch_diagnostics,
    source_ref_for_path,
    validate_patch_manifest,
    validate_entity_names,
)
from core.freecad_revisions import (
    Actor,
    RevisionConflictError,
    RevisionNotFoundError,
    RevisionOperation,
    create_revision,
    current_revision_id,
    ensure_revision_baseline,
    geometry_lock,
    list_revisions,
    load_revision_state,
    redo_revision,
    revision_diff,
    revision_metadata,
    revision_artifact,
    switch_revision,
    undo_revision,
)


router = APIRouter(prefix="/freecad", tags=["freecad"])
WORKER = PROJECT_ROOT / "scripts" / "freecad_worker.py"
MAX_UPLOAD_BYTES = 256 * 1024 * 1024
SUPPORTED_EXTENSIONS = {".fcstd", ".step", ".stp", ".iges", ".igs", ".brep", ".brp"}
WORKING_COPY_ROOT = FREECAD_RELATIVE / "working-copies"
EXTERNAL_SOURCE_ROOT = FREECAD_RELATIVE / "sources"


class FreeCadImportResponse(BaseModel):
    case_name: str
    case_path: str
    provider_status: str
    workflow_patch: dict


class BodyTransform(Transform3DInput):
    pass


class FreeCadTransformRequest(BaseModel):
    case_path: str
    transforms: dict[str, BodyTransform]
    base_revision_id: str | None = None
    actor: Actor = "user"


class FreeCadInspectRequest(BaseModel):
    case_path: str


class FreeCadPatchUpsertRequest(BaseModel):
    case_path: str
    patch_id: str | None = None
    name: str = Field(..., pattern=r"^[A-Za-z_][A-Za-z0-9_]{0,79}$")
    semantic: Literal["inlet", "outlet", "wall", "symmetry", "movingWall"]
    face_ids: tuple[str, ...] = Field(..., min_length=1)
    selectors: tuple[CadFaceSelector, ...] | None = None
    base_revision_id: str | None = None
    actor: Actor = "user"


class FreeCadPatchDeleteRequest(BaseModel):
    case_path: str
    patch_id: str = Field(..., pattern=r"^cad_patch_[a-z0-9_]{1,64}$")
    base_revision_id: str | None = None
    actor: Actor = "user"


class FreeCadPatchRematchConfirmRequest(BaseModel):
    case_path: str
    source_face_id: str
    target_face_id: str
    base_revision_id: str
    actor: Actor = "user"


class FreeCadEntityRenameRequest(BaseModel):
    case_path: str
    entity_id: str = Field(..., pattern=r"^cad_entity_[a-f0-9]{16}$")
    name: str = Field(..., pattern=r"^[A-Za-z_][A-Za-z0-9 _.-]{0,79}$")
    base_revision_id: str | None = None
    actor: Actor = "user"


class FreeCadFaceRenameRequest(BaseModel):
    case_path: str
    face_id: str = Field(..., pattern=r"^cad_entity_[a-f0-9]{16}_face_[a-f0-9]{16}$")
    name: str = Field(..., pattern=r"^[A-Za-z_][A-Za-z0-9 _.-]{0,79}$")
    base_revision_id: str | None = None
    actor: Actor = "user"


class FreeCadPrimitiveRequest(BaseModel):
    case_path: str
    primitive: CadPrimitive
    base_revision_id: str | None = None
    actor: Actor = "user"


class FreeCadBooleanPreviewRequest(BaseModel):
    case_path: str
    kind: Literal["cut", "fuse", "common"]
    operand_entity_ids: tuple[str, ...] = Field(..., min_length=2, max_length=100)
    result_name: str = Field(..., pattern=r"^[A-Za-z_][A-Za-z0-9_]{0,79}$")
    base_revision_id: str


class FreeCadFluidDomainPreviewRequest(BaseModel):
    case_path: str
    enclosure_entity_id: str
    obstacle_entity_ids: tuple[str, ...] = Field(..., min_length=1, max_length=99)
    result_name: str = Field("fluid_domain", pattern=r"^[A-Za-z_][A-Za-z0-9_]{0,79}$")
    base_revision_id: str


class FreeCadBooleanApplyRequest(BaseModel):
    case_path: str
    preview_id: str = Field(..., pattern=r"^cad_preview_[a-f0-9]{24}$")
    base_revision_id: str
    rematch_confirmations: dict[str, str] = Field(default_factory=dict)
    actor: Actor = "user"


class FreeCadExportRequest(BaseModel):
    case_path: str
    revision_id: str | None = None
    format: Literal["fcstd", "step", "brep"] = "fcstd"


class FreeCadOpenWorkingCopyRequest(BaseModel):
    case_path: str
    working_copy_id: str = Field(..., pattern=r"^cad_work_[a-f0-9]{24}$")


class FreeCadParameterPreviewRequest(BaseModel):
    case_path: str
    edit: CadParameterEdit
    base_revision_id: str


class FreeCadParameterApplyRequest(BaseModel):
    case_path: str
    preview_id: str = Field(..., pattern=r"^cad_param_preview_[a-f0-9]{24}$")
    base_revision_id: str
    rematch_confirmations: dict[str, str] = Field(default_factory=dict)
    actor: Actor = "user"


class FreeCadRevisionRequest(BaseModel):
    case_path: str
    base_revision_id: str | None = None


class FreeCadRevisionSwitchRequest(FreeCadRevisionRequest):
    revision_id: str


class FreeCadRevisionDiffRequest(BaseModel):
    case_path: str
    left_revision_id: str
    right_revision_id: str


def _freecad_command() -> Path:
    configured = Path(settings.prepfoam_freecad_cmd).expanduser()
    if configured.is_file():
        return configured
    raise HTTPException(503, {
        "stage": "freecad_unavailable",
        "message": f"FreeCADCmd was not found at {configured}",
        "install": "Run tools/install_freecad_runtime.sh or set PREPFOAM_FREECAD_CMD.",
    })


def _write_json_atomic(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(payload, stream, indent=2, sort_keys=True)
            stream.write("\n")
        Path(temporary).replace(path)
    except Exception:
        Path(temporary).unlink(missing_ok=True)
        raise


def _gui_status() -> dict:
    command = Path(settings.prepfoam_freecad_gui_cmd).expanduser()
    if not settings.prepfoam_allow_local_freecad_gui:
        return {"available": False, "reason": "local FreeCAD GUI launch is disabled by server policy"}
    if not command.is_file():
        return {"available": False, "reason": "configured FreeCAD GUI executable was not found"}
    if not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
        return {"available": False, "reason": "the backend has no local graphical display"}
    return {"available": True, "command": command.name}


def _working_copy_dir(case: Path, working_copy_id: str) -> Path:
    if not re.fullmatch(r"cad_work_[a-f0-9]{24}", working_copy_id):
        raise RevisionNotFoundError("invalid FreeCAD working-copy ID")
    path = case / WORKING_COPY_ROOT / working_copy_id
    if not path.is_dir():
        raise RevisionNotFoundError(f"FreeCAD working copy not found: {working_copy_id}")
    return path


def _allocate_case(name: str) -> Path:
    """Reserve a Case directory exclusively.

    `mkdir(exist_ok=False)` is what makes the returned directory ours: two concurrent
    imports of the same name cannot both win, and the caller's failure cleanup can
    only ever remove a directory this call created.
    """
    clean = "".join(character if character.isalnum() or character in "._-" else "_" for character in name.strip())
    if not clean or clean in {".", ".."} or clean.startswith("_tpl_"):
        raise HTTPException(422, "case_name must contain letters, numbers, dots, underscores or hyphens")
    stem = clean[:80]
    DEFAULT_CASES_ROOT.mkdir(parents=True, exist_ok=True)
    for index in range(10_000):
        candidate = DEFAULT_CASES_ROOT / (stem if index == 0 else f"{stem}_{index}")
        try:
            candidate.mkdir(exist_ok=False)
        except FileExistsError:
            continue
        except OSError as error:
            raise HTTPException(500, f"could not allocate a Case directory: {error.strerror or 'unknown cause'}")
        return candidate
    raise HTTPException(409, "could not allocate a unique FreeCAD case name")


def _worker(
    source: Path,
    destination: Path,
    transforms: dict | None = None,
    model_spec: CadModelSpec | None = None,
) -> dict:
    destination.mkdir(parents=True, exist_ok=True)
    command = [
        str(_freecad_command()), str(WORKER),
    ]
    environment = {
        **os.environ,
        "PREPFOAM_FREECAD_SOURCE": str(source),
        "PREPFOAM_FREECAD_OUTPUT": str(destination),
    }
    transforms_path = None
    if transforms is not None:
        transforms_path = destination / "transforms.input.json"
        transforms_path.write_text(json.dumps(transforms, indent=2) + "\n", encoding="utf-8")
        environment["PREPFOAM_FREECAD_TRANSFORMS"] = str(transforms_path)
    if model_spec is not None:
        model_spec_path = destination / "model-spec.input.json"
        model_spec_path.write_text(model_spec.model_dump_json(indent=2) + "\n", encoding="utf-8")
        environment["PREPFOAM_FREECAD_MODEL_SPEC"] = str(model_spec_path)
    try:
        completed = subprocess.run(command, capture_output=True, text=True, timeout=300, env=environment)
    except subprocess.TimeoutExpired as exc:
        raise HTTPException(504, {
            "stage": "freecad_worker_timeout",
            "message": "FreeCAD geometry processing exceeded 300 seconds",
        }) from exc
    if completed.returncode != 0:
        raise HTTPException(422, {
            "stage": "freecad_import",
            "message": "FreeCAD could not produce valid closed geometry",
            "diagnostic": (completed.stdout + completed.stderr)[-4000:],
        })
    try:
        return json.loads((destination / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise HTTPException(500, "FreeCAD worker returned no valid manifest") from exc


def _geometry(case: Path, manifest: dict, previous: dict | None = None) -> GeometryResponse:
    bodies = manifest_body_descriptors(case, manifest)
    modules = []
    for body in bodies:
        face_previews = [
            _preview_module(case, face["face_id"], case / face["stl_path"])
            | face
            for face in body.get("faces", [])
            if isinstance(face, dict) and face.get("face_id") and face.get("stl_path")
        ]
        modules.append(
            _preview_module(case, body["name"], case / body["stl_path"])
            | {
                **body,
                "transform": body.get("transform", {}),
                "volume_m3": body.get("volume_m3"),
                "surface_area_m2": body.get("surface_area_m2"),
                "centroid_m": body.get("centroid_m"),
                "faces": face_previews,
            }
        )
    bbox_min = [min(body["bbox_min"][axis] for body in bodies) for axis in range(3)]
    bbox_max = [max(body["bbox_max"][axis] for body in bodies) for axis in range(3)]
    stack = [bbox_max[axis] - bbox_min[axis] for axis in range(3)]
    prior_params = ((previous or {}).get("geometry") or {}).get("params") or {}
    patch_manifest = load_patch_manifest(case)
    patch_status = patch_diagnostics(manifest, patch_manifest)
    revision_state = load_revision_state(case)
    revisions = list_revisions(case)
    active_revision = revision_metadata(case, revision_state.get("current_revision_id"))
    pad_xy = float(prior_params.get("pad_xy", 1.0))
    pad_bottom = float(prior_params.get("pad_z_bottom", 0.5))
    pad_top = float(prior_params.get("pad_z_top", 1.0))
    params = {
        **prior_params,
        "source": "freecad",
        "provider_status": "experimental",
        "capability_profile": FREECAD_CAPABILITY_PROFILE,
        "capabilities": sorted(FREECAD_CAPABILITIES),
        "freecad_manifest_path": str(case / FREECAD_MANIFEST),
        "freecad_model_path": str(case / FREECAD_RELATIVE / "model.FCStd"),
        "freecad_source_name": manifest["source_name"],
        "freecad_version": manifest["freecad_version"],
        "freecad_source": freecad_source_summary(
            case, manifest, bodies=bodies, patches=patch_manifest,
        ),
        "modules": modules,
        "module_count": len(modules),
        "geometry_parameters": [],
        "preview_bounds": {"min": bbox_min, "max": bbox_max},
        "mesh_pending": True,
        "pad_xy": pad_xy,
        "pad_z_bottom": pad_bottom,
        "pad_z_top": pad_top,
        "cell_size": float(prior_params.get("cell_size", 0.20)),
        "surf_lo": int(prior_params.get("surf_lo", 2)),
        "surf_hi": int(prior_params.get("surf_hi", 3)),
        "nproc": int(prior_params.get("nproc", 4)),
        "mesh_strategy": prior_params.get("mesh_strategy", "draft"),
        "mesh_backend": "snappy",
        "check_mesh_mode": prior_params.get("check_mesh_mode", "full"),
        "freecad_preview_transforms": {},
        "freecad_boolean_preview": None,
        "freecad_boolean_preview_modules": [],
        "freecad_parameter_preview": None,
        "cad_patch_manifest": patch_manifest.model_dump(mode="json"),
        "cad_patch_diagnostics": patch_status,
        "cad_revision_id": revision_state.get("current_revision_id"),
        "cad_revisions": revisions,
        "cad_can_undo": bool(active_revision.get("parent_revision_id")),
        "cad_can_redo": bool(revision_state.get("redo_stack")),
    }
    return GeometryResponse(
        case_path=str(case), mesh_path="", nodes=0, tets=0,
        domain=[stack[0] + 2 * pad_xy, stack[1] + 2 * pad_xy, stack[2] + pad_bottom + pad_top],
        stack=stack, patches=[body["name"] for body in bodies], params=params,
        param_annotations=[], mesh_kind="snappyHexMesh",
    )


def _persist(case: Path, geometry: GeometryResponse, manifest: dict) -> dict:
    sidecar = case / ".viscfd_metadata.json"
    try:
        metadata = json.loads(sidecar.read_text(encoding="utf-8")) if sidecar.is_file() else {}
    except json.JSONDecodeError:
        metadata = {}
    workflow = metadata.setdefault("workflow", {})
    workflow.update({"caseName": case.name, "geometry": geometry.model_dump(), "labels": None, "labelsViewUrl": None, "jobId": None})
    metadata.update({
        "schema_version": "1", "case_name": case.name,
        "freecad": {
            "status": "experimental",
            "manifest": str(case / FREECAD_MANIFEST),
            "source_name": manifest["source_name"],
            "revision_id": current_revision_id(case),
        },
    })
    sidecar.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    return workflow


@router.get("/status")
def freecad_status() -> dict:
    command = _freecad_command()
    completed = subprocess.run([str(command), "--version"], capture_output=True, text=True, timeout=20)
    return {
        "available": completed.returncode == 0,
        "status": "experimental",
        "version": completed.stdout.strip(),
        "gui": _gui_status(),
    }


@router.post("/export")
def export_freecad_revision(req: FreeCadExportRequest) -> dict:
    case = validate_case_path(req.case_path)
    try:
        with geometry_lock(case):
            ensure_revision_baseline(case)
            revision_id = req.revision_id or current_revision_id(case)
            if not revision_id:
                raise RevisionNotFoundError("FreeCAD case has no geometry revision")
            artifact_name = {
                "fcstd": "model.FCStd",
                "step": "exports/model.step",
                "brep": "exports/model.brep",
            }[req.format]
            source = revision_artifact(case, revision_id, artifact_name)
            revision = revision_metadata(case, revision_id)
            identity = hashlib.sha256(
                f"{revision_id}:{revision.get('output_artifact_hash')}:{req.format}".encode()
            ).hexdigest()
            working_copy_id = f"cad_work_{identity[:24]}"
            destination = case / WORKING_COPY_ROOT / working_copy_id
            if not destination.is_dir():
                stage = Path(tempfile.mkdtemp(prefix=".working-copy-", dir=(case / WORKING_COPY_ROOT).parent))
                try:
                    filename = f"{case.name}-{revision_id}.{req.format if req.format != 'fcstd' else 'FCStd'}"
                    shutil.copy2(source, stage / filename)
                    _write_json_atomic(stage / "working-copy.json", {
                        "schema_version": 1,
                        "working_copy_id": working_copy_id,
                        "source_revision_id": revision_id,
                        "source_artifact_hash": revision.get("output_artifact_hash"),
                        "format": req.format,
                        "filename": filename,
                        "lifecycle": "independent_external_working_copy",
                    })
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    stage.replace(destination)
                except Exception:
                    shutil.rmtree(stage, ignore_errors=True)
                    raise
            metadata = json.loads((destination / "working-copy.json").read_text(encoding="utf-8"))
            return {
                **metadata,
                "download_url": f"/api/freecad/working-copies/{working_copy_id}/download",
                "gui": _gui_status(),
            }
    except (OSError, json.JSONDecodeError, RevisionConflictError, RevisionNotFoundError, ValueError) as exc:
        _raise_revision_error(exc if isinstance(exc, ValueError) else ValueError(str(exc)), "freecad_export")


@router.get("/working-copies/{working_copy_id}/download")
def download_freecad_working_copy(working_copy_id: str, case_path: str) -> FileResponse:
    case = validate_case_path(case_path)
    try:
        directory = _working_copy_dir(case, working_copy_id)
        metadata = json.loads((directory / "working-copy.json").read_text(encoding="utf-8"))
        artifact = directory / Path(str(metadata["filename"])).name
        if not artifact.is_file():
            raise RevisionNotFoundError("FreeCAD working-copy artifact is missing")
        return FileResponse(artifact, filename=artifact.name, media_type="application/octet-stream")
    except (OSError, KeyError, json.JSONDecodeError, RevisionNotFoundError) as exc:
        _raise_revision_error(
            exc if isinstance(exc, RevisionNotFoundError) else RevisionNotFoundError("invalid FreeCAD working copy"),
            "freecad_working_copy",
        )


@router.post("/working-copies/open")
def open_freecad_working_copy(req: FreeCadOpenWorkingCopyRequest) -> dict:
    case = validate_case_path(req.case_path)
    status = _gui_status()
    if not status["available"]:
        return {"opened": False, "reason": status["reason"]}
    try:
        directory = _working_copy_dir(case, req.working_copy_id)
        metadata = json.loads((directory / "working-copy.json").read_text(encoding="utf-8"))
        artifact = directory / Path(str(metadata["filename"])).name
        if artifact.suffix.lower() != ".fcstd" or not artifact.is_file():
            raise ValueError("only an FCStd working copy can be opened in FreeCAD")
        subprocess.Popen(
            [str(Path(settings.prepfoam_freecad_gui_cmd).expanduser()), str(artifact)],
            cwd=directory,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return {"opened": True, "working_copy_id": req.working_copy_id}
    except (OSError, KeyError, json.JSONDecodeError, RevisionNotFoundError, ValueError) as exc:
        _raise_revision_error(
            exc if isinstance(exc, ValueError) else ValueError("invalid FreeCAD working copy"),
            "freecad_open",
        )


def _raise_revision_error(exc: Exception, stage: str) -> None:
    if isinstance(exc, RevisionConflictError):
        raise HTTPException(409, {"stage": stage, "message": str(exc)}) from exc
    if isinstance(exc, RevisionNotFoundError):
        raise HTTPException(404, {"stage": stage, "message": str(exc)}) from exc
    raise HTTPException(422, {"stage": stage, "message": str(exc)}) from exc


def _revision_response(case: Path) -> FreeCadImportResponse:
    manifest = load_freecad_manifest(case)
    sidecar = case / ".viscfd_metadata.json"
    metadata = json.loads(sidecar.read_text(encoding="utf-8")) if sidecar.is_file() else {}
    geometry = _geometry(case, manifest, metadata.get("workflow"))
    workflow = _persist(case, geometry, manifest)
    return FreeCadImportResponse(
        case_name=case.name,
        case_path=str(case),
        provider_status="experimental",
        workflow_patch=workflow,
    )


CAD_IMPORT_LISTING_CAP = 200


class CadServerEntry(BaseModel):
    name: str
    path: str
    kind: Literal["directory", "file"]
    size_bytes: int | None = None


class CadServerListing(BaseModel):
    path: str
    parent: str | None
    roots: list[str]
    directories: list[CadServerEntry]
    files: list[CadServerEntry]
    truncated: bool


class CadServerInspection(BaseModel):
    path: str
    name: str
    extension: str
    size_bytes: int
    receipt: str


class CadServerInspectRequest(BaseModel):
    path: str


class CadServerImportRequest(BaseModel):
    path: str
    receipt: str
    case_name: str = "freecad_case"


def _cad_import_roots() -> list[Path]:
    return list(dict.fromkeys(
        resolved
        for resolved in (
            Path(value).expanduser().resolve()
            for value in settings.prepfoam_cad_import_roots.split(os.pathsep)
            if value.strip()
        )
        if resolved.is_dir()
    ))


def _contained_server_path(raw: str) -> Path:
    """Resolve a user-supplied path and refuse anything outside the allowlisted roots.

    `.resolve()` follows symlinks before the containment test, so a link inside a root
    pointing elsewhere is rejected on its target, not on its apparent location.
    """
    if not raw or not raw.strip():
        raise HTTPException(400, "a server path is required")
    candidate = Path(raw).expanduser()
    if not candidate.is_absolute():
        raise HTTPException(400, "server path must be absolute")
    resolved = candidate.resolve()
    if not any(resolved == root or resolved.is_relative_to(root) for root in _cad_import_roots()):
        raise HTTPException(403, "path is outside the configured CAD import roots")
    return resolved


def _server_source_file(raw: str) -> tuple[Path, int]:
    source = _contained_server_path(raw)
    try:
        details = source.stat()
    except OSError as error:
        raise _os_error_detail(error, "server file is not available")
    if stat.S_ISDIR(details.st_mode):
        raise HTTPException(400, "select a CAD file, not a directory")
    if source.suffix.lower() not in SUPPORTED_EXTENSIONS:
        raise HTTPException(422, f"supported CAD types: {', '.join(sorted(SUPPORTED_EXTENSIONS))}")
    return source, details.st_size


def _opened_path(descriptor: int) -> Path:
    """Verify the kernel's opened target, including after a parent directory rename."""
    try:
        if sys.platform == 'darwin':
            import fcntl
            raw = fcntl.fcntl(descriptor, fcntl.F_GETPATH, bytes(1024))
            target = Path(os.fsdecode(raw.split(b'\0', 1)[0]))
            if not target.is_absolute():
                raise HTTPException(403, "Cannot verify the opened CAD path")
            return target
        return Path(os.readlink(f"/proc/self/fd/{descriptor}"))
    except OSError as error:
        raise _os_error_detail(error, "opened CAD target could not be verified")


def _open_server_source(raw: str) -> tuple[int, Path, int]:
    """Open one server CAD source through the only hardened path inspect and import share.

    O_NOFOLLOW covers the final component but not an ancestor directory swapped to a
    symlink after the request path was resolved, so containment is re-checked against
    the kernel's actual target for the opened descriptor. O_NONBLOCK keeps a FIFO from
    blocking the worker, and every property that decides whether the file may be read is
    checked on the descriptor before a single byte is consumed.
    """
    source, _ = _server_source_file(raw)
    try:
        descriptor = os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError as error:
        raise _os_error_detail(error, "server file could not be opened")
    try:
        target = _opened_path(descriptor)
        if not any(target == root or target.is_relative_to(root) for root in _cad_import_roots()):
            raise HTTPException(403, "the file resolves outside the configured CAD import roots")
        details = os.fstat(descriptor)
        if not stat.S_ISREG(details.st_mode):
            raise HTTPException(400, "server path is not a regular file")
        if details.st_size == 0:
            raise HTTPException(400, "empty CAD file")
        if details.st_size > MAX_UPLOAD_BYTES:
            raise HTTPException(413, "CAD file exceeds 256 MB")
    except BaseException:
        os.close(descriptor)
        raise
    return descriptor, source, details.st_size


def _source_chunks(descriptor: int):
    """Yield the source in bounded chunks so a file growing after fstat cannot exhaust memory."""
    total = 0
    try:
        with os.fdopen(os.dup(descriptor), "rb", closefd=True) as reader:
            while chunk := reader.read(1024 * 1024):
                total += len(chunk)
                if total > MAX_UPLOAD_BYTES:
                    raise HTTPException(413, "CAD file exceeds 256 MB")
                yield chunk
    except OSError as error:
        raise HTTPException(400, f"server file could not be read: {error.strerror or 'unknown cause'}")


def _inspect_server_source(raw: str) -> tuple[CadServerInspection, str]:
    descriptor, source, size = _open_server_source(raw)
    digest = hashlib.sha256()
    try:
        for chunk in _source_chunks(descriptor):
            digest.update(chunk)
    finally:
        os.close(descriptor)
    content_digest = digest.hexdigest()
    return CadServerInspection(
        path=str(source),
        name=source.name,
        extension=source.suffix.lower(),
        size_bytes=size,
        receipt=_source_receipt(source, size, content_digest),
    ), content_digest


def _source_receipt(source: Path, size: int, digest: str) -> str:
    return hashlib.sha256(f"{source}\0{size}\0{digest}".encode("utf-8")).hexdigest()


def _os_error_detail(error: OSError, action: str) -> HTTPException:
    if error.errno == errno.ENOENT:
        return HTTPException(404, f"{action}: no such file or directory")
    if error.errno == errno.ENOTDIR:
        return HTTPException(400, "browse target must be a directory")
    if error.errno in (errno.EACCES, errno.EPERM):
        return HTTPException(403, f"{action}: permission denied")
    if error.errno == errno.ELOOP:
        return HTTPException(400, f"{action}: too many symbolic links")
    return HTTPException(400, f"{action}: {error.strerror or 'unknown cause'}")


def _open_server_directory(target: Path) -> int:
    """Open a browse target with the same ancestor-swap containment guarantee as a file read."""
    try:
        descriptor = os.open(target, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError as error:
        raise _os_error_detail(error, "server directory could not be opened")
    try:
        actual = _opened_path(descriptor)
        if not any(actual == root or actual.is_relative_to(root) for root in _cad_import_roots()):
            raise HTTPException(403, "the directory resolves outside the configured CAD import roots")
    except BaseException:
        os.close(descriptor)
        raise
    return descriptor


def _scan_cad_entries(descriptor: int, base: Path, cap: int) -> tuple[list[CadServerEntry], list[CadServerEntry], bool]:
    """Collect at most `cap` eligible entries plus one probe, so an oversized directory is
    never materialised and `truncated` is only true when an extra entry really exists."""
    directories: list[CadServerEntry] = []
    files: list[CadServerEntry] = []
    truncated = False
    with os.scandir(descriptor) as entries:
        for entry in entries:
            if entry.is_dir(follow_symlinks=False):
                candidate: CadServerEntry | None = CadServerEntry(
                    name=entry.name, path=str(base / entry.name), kind="directory")
            elif entry.is_file(follow_symlinks=False) and Path(entry.name).suffix.lower() in SUPPORTED_EXTENSIONS:
                try:
                    size = entry.stat(follow_symlinks=False).st_size
                except OSError:
                    continue
                candidate = CadServerEntry(name=entry.name, path=str(base / entry.name), kind="file", size_bytes=size)
            else:
                continue
            # Eligibility is settled first, so an unsupported file past the cap is not
            # reported as a truncated listing.
            if len(directories) + len(files) >= cap:
                truncated = True
                break
            directories.append(candidate) if candidate.kind == "directory" else files.append(candidate)
    directories.sort(key=lambda item: item.name.lower())
    files.sort(key=lambda item: item.name.lower())
    return directories, files, truncated


@router.get("/import-server/list", response_model=CadServerListing)
def list_server_cad_sources(path: str = "") -> CadServerListing:
    roots = _cad_import_roots()
    if not roots:
        raise HTTPException(503, "no CAD import roots are configured")
    if not path.strip():
        return CadServerListing(
            path="",
            parent=None,
            roots=[str(root) for root in roots],
            directories=[CadServerEntry(name=root.name, path=str(root), kind="directory") for root in roots],
            files=[],
            truncated=False,
        )
    target = _contained_server_path(path)
    descriptor = _open_server_directory(target)
    try:
        directories, files, truncated = _scan_cad_entries(descriptor, target, CAD_IMPORT_LISTING_CAP)
    except OSError as error:
        raise _os_error_detail(error, "server directory could not be read")
    finally:
        os.close(descriptor)
    return CadServerListing(
        path=str(target),
        parent=str(target.parent) if _parent_allowed(target) else None,
        roots=[str(root) for root in roots],
        directories=directories,
        files=files,
        truncated=truncated,
    )


def _parent_allowed(target: Path) -> bool:
    return any(target.is_relative_to(root) and target != root for root in _cad_import_roots())


@router.post("/import-server/inspect", response_model=CadServerInspection)
def inspect_server_cad_source(payload: CadServerInspectRequest) -> CadServerInspection:
    inspection, _ = _inspect_server_source(payload.path)
    return inspection


@router.post("/import-server", response_model=FreeCadImportResponse)
def import_freecad_case_from_server(payload: CadServerImportRequest) -> FreeCadImportResponse:
    inspection, content_digest = _inspect_server_source(payload.path)
    if inspection.receipt != payload.receipt:
        raise HTTPException(409, "the selected file changed since it was inspected; inspect it again")
    descriptor, _, _ = _open_server_source(payload.path)
    try:
        case = _allocate_case(payload.case_name)
        try:
            source_dir = case / FREECAD_RELATIVE / "source"
            source_dir.mkdir(parents=True, exist_ok=True)
            source = source_dir / Path(inspection.name).name
            digest = hashlib.sha256()
            with source.open("wb") as writer:
                for chunk in _source_chunks(descriptor):
                    digest.update(chunk)
                    writer.write(chunk)
            if digest.hexdigest() != content_digest:
                raise HTTPException(409, "the selected file changed while it was being copied; inspect it again")
            return _build_case_from_source(case, source)
        except Exception:
            shutil.rmtree(case, ignore_errors=True)
            raise
    finally:
        os.close(descriptor)


def _build_case_from_source(case: Path, source: Path) -> FreeCadImportResponse:
    """Shared upload -> worker -> revision lifecycle.

    The caller owns `case` and is responsible for removing it if this raises, so a
    failed import never leaves a half-built Case and never touches any other Case.
    """
    reference = source_ref_for_path(case, source, "initial_import")
    _write_json_atomic(case / FREECAD_SOURCE_REF, reference.model_dump(mode="json"))
    with tempfile.TemporaryDirectory(prefix="freecad-import-", dir=case / ".prepfoam") as directory:
        staged = Path(directory)
        _worker(source, staged, {})
        create_revision(
            case,
            operation=RevisionOperation(type="import", parameters={"source_name": source.name}),
            actor="user",
            patch_manifest=CadPatchManifest(),
            worker_output=staged,
            transforms={},
            source_ref=reference,
        )
    return _revision_response(case)


@router.post("/import", response_model=FreeCadImportResponse)
async def import_freecad_case(
    file: Annotated[UploadFile, File(...)],
    case_name: Annotated[str, Form()] = "freecad_case",
) -> FreeCadImportResponse:
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in SUPPORTED_EXTENSIONS:
        raise HTTPException(422, f"supported CAD types: {', '.join(sorted(SUPPORTED_EXTENSIONS))}")
    payload = await file.read(MAX_UPLOAD_BYTES + 1)
    if not payload:
        raise HTTPException(400, "empty FreeCAD/CAD upload")
    if len(payload) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "FreeCAD/CAD upload exceeds 256 MB")
    case = _allocate_case(case_name)
    try:
        source_dir = case / FREECAD_RELATIVE / "source"
        source_dir.mkdir(parents=True, exist_ok=True)
        source = source_dir / Path(file.filename or f"source{suffix}").name
        source.write_bytes(payload)
        return _build_case_from_source(case, source)
    except Exception:
        shutil.rmtree(case, ignore_errors=True)
        raise


@router.post("/reimport")
async def reimport_freecad_case(
    file: Annotated[UploadFile, File(...)],
    case_path: Annotated[str, Form()],
    base_revision_id: Annotated[str, Form()],
    reference_revision_id: Annotated[str | None, Form()] = None,
) -> dict:
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in SUPPORTED_EXTENSIONS:
        raise HTTPException(422, f"supported CAD types: {', '.join(sorted(SUPPORTED_EXTENSIONS))}")
    payload = await file.read(MAX_UPLOAD_BYTES + 1)
    if not payload:
        raise HTTPException(400, "empty FreeCAD/CAD upload")
    if len(payload) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "FreeCAD/CAD upload exceeds 256 MB")
    case = validate_case_path(case_path)
    try:
        with geometry_lock(case):
            ensure_revision_baseline(case)
            current_id = current_revision_id(case)
            if base_revision_id != current_id:
                raise RevisionConflictError(
                    f"stale geometry revision: expected {base_revision_id}, current {current_id}"
                )
            reference_id = reference_revision_id or current_id
            revision_metadata(case, reference_id)
            previous_manifest = load_freecad_manifest(case)
            previous_patches = load_patch_manifest(case)
            with tempfile.TemporaryDirectory(prefix="freecad-reimport-", dir=case / ".prepfoam") as directory:
                staging = Path(directory)
                safe_name = Path(file.filename or f"external{suffix}").name
                uploaded = staging / safe_name
                uploaded.write_bytes(payload)
                worker_output = staging / "worker"
                output_manifest = _worker(uploaded, worker_output, {}, CadModelSpec())
                patches = rematch_patch_manifest(previous_manifest, output_manifest, previous_patches)
                content_hash = hashlib.sha256(payload).hexdigest()
                source_dir = case / EXTERNAL_SOURCE_ROOT / content_hash
                source = source_dir / safe_name
                source_was_new = not source.is_file()
                if source_was_new:
                    source_dir.mkdir(parents=True, exist_ok=True)
                    temporary = source.with_name(f".{source.name}.upload")
                    temporary.write_bytes(payload)
                    temporary.replace(source)
                reference = source_ref_for_path(case, source, "external_freecad").model_copy(
                    update={"original_name": safe_name}
                )
                try:
                    transforms = {
                        body["name"]: canonical_transform(body.get("transform")).model_dump(mode="json") | {
                            "enabled": body.get("enabled", True),
                        }
                        for body in output_manifest["bodies"]
                    }
                    revision = create_revision(
                        case,
                        operation=RevisionOperation(type="external_reimport", parameters={
                            "filename": safe_name,
                            "source_sha256": reference.sha256,
                            "reference_revision_id": reference_id,
                        }),
                        actor="external_freecad",
                        patch_manifest=patches,
                        worker_output=worker_output,
                        transforms=transforms,
                        source_ref=reference,
                        expected_parent=current_id,
                    )
                except Exception:
                    if source_was_new:
                        shutil.rmtree(source_dir, ignore_errors=True)
                    raise
            response = _revision_response(case).model_dump(mode="json")
            response["revision_diff"] = revision_diff(case, reference_id, revision["revision_id"])
            response["source_ref"] = reference.model_dump(mode="json")
            return response
    except (RevisionConflictError, RevisionNotFoundError, ValueError) as exc:
        _raise_revision_error(exc, "freecad_reimport")


@router.post("/transform", response_model=FreeCadImportResponse)
def transform_freecad_case(req: FreeCadTransformRequest) -> FreeCadImportResponse:
    case = validate_case_path(req.case_path)
    try:
        with geometry_lock(case):
            ensure_revision_baseline(case)
            current_id = current_revision_id(case)
            if req.base_revision_id is not None and req.base_revision_id != current_id:
                raise RevisionConflictError(f"stale geometry revision: expected {req.base_revision_id}, current {current_id}")
            manifest = load_freecad_manifest(case)
            aliases = {
                alias: body["name"]
                for body in manifest["bodies"]
                for alias in {body["name"], body.get("entity_id", body["name"])}
            }
            unknown = sorted(set(req.transforms) - set(aliases))
            if unknown:
                raise HTTPException(422, {"stage": "freecad_transform", "unknown_bodies": unknown})
            source = active_source_path(case)
            requested_by_name = {aliases[key]: value for key, value in req.transforms.items()}
            transforms = _case_transforms(case, manifest)
            for name, body in {body["name"]: body for body in manifest["bodies"]}.items():
                current = canonical_transform(body.get("transform"))
                requested = requested_by_name.get(name)
                resolved = resolve_transform_input(requested, current) if requested else current
                transforms[name] = resolved.model_dump(mode="json") | {
                    "enabled": body.get("enabled", True) if requested is None or requested.enabled is None else requested.enabled,
                }
            with tempfile.TemporaryDirectory(prefix="freecad-transform-", dir=case / ".prepfoam") as directory:
                staged = Path(directory)
                _worker(source, staged, transforms, load_model_spec(case))
                create_revision(
                    case,
                    operation=RevisionOperation(type="transform3d", parameters={"transforms": transforms}),
                    actor=req.actor,
                    patch_manifest=load_patch_manifest(case),
                    worker_output=staged,
                    transforms=transforms,
                    expected_parent=current_id,
                )
            return _revision_response(case)
    except HTTPException:
        raise
    except (RevisionConflictError, RevisionNotFoundError, ValueError) as exc:
        _raise_revision_error(exc, "freecad_transform")


def _patch_id(name: str, existing: set[str]) -> str:
    base = "cad_patch_" + "".join(character.lower() if character.isalnum() else "_" for character in name).strip("_")
    base = (base or "cad_patch_group")[:74]
    candidate = base
    index = 2
    while candidate in existing:
        suffix = f"_{index}"
        candidate = base[:74 - len(suffix)] + suffix
        index += 1
    return candidate


def _case_transforms(case: Path, manifest: dict) -> dict:
    path = case / FREECAD_RELATIVE / "transforms.json"
    try:
        stored = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError("invalid FreeCAD transform manifest") from exc
    if not isinstance(stored, dict):
        raise ValueError("invalid FreeCAD transform manifest")
    result = dict(stored)
    for body in manifest["bodies"]:
        result[body["name"]] = canonical_transform(body.get("transform")).model_dump(mode="json") | {
            "enabled": body.get("enabled", True),
        }
    return result


def _preview_artifact_hash(path: Path) -> str:
    digest = hashlib.sha256()
    for artifact in sorted(item for item in path.rglob("*") if item.is_file() and item.name != "preview.json"):
        if artifact.name.endswith(".input.json"):
            continue
        digest.update(artifact.relative_to(path).as_posix().encode())
        digest.update(b"\0")
        digest.update(artifact.read_bytes())
    return digest.hexdigest()


def _boolean_preview(
    case: Path,
    *,
    base_revision_id: str,
    kind: Literal["cut", "fuse", "common", "extract_fluid_domain"],
    operand_entity_ids: tuple[str, ...],
    result_name: str,
) -> dict:
    ensure_revision_baseline(case)
    current_id = current_revision_id(case)
    if base_revision_id != current_id:
        raise RevisionConflictError(f"stale geometry revision: expected {base_revision_id}, current {current_id}")
    if len(set(operand_entity_ids)) != len(operand_entity_ids):
        raise ValueError("boolean operands must be unique")
    manifest = load_freecad_manifest(case)
    known = {str(body.get("entity_id")): body for body in manifest["bodies"]}
    missing = sorted(set(operand_entity_ids) - set(known))
    if missing:
        raise ValueError(f"unknown boolean operands: {', '.join(missing)}")
    identity_seed = json.dumps({
        "base_revision_id": base_revision_id,
        "kind": kind,
        "operand_entity_ids": operand_entity_ids,
        "result_name": result_name,
    }, sort_keys=True, separators=(",", ":")).encode()
    digest = hashlib.sha256(identity_seed).hexdigest()
    operation = CadBooleanOperation(
        operation_id=f"cad_op_{digest[:16]}",
        kind=kind,
        operand_entity_ids=operand_entity_ids,
        result_entity_id=f"cad_entity_{digest[16:32]}",
        result_name=result_name,
    )
    spec = load_model_spec(case)
    updated_spec = spec.model_copy(update={"operations": (*spec.operations, operation)})
    source = active_source_path(case)
    preview_root = case / FREECAD_RELATIVE / "previews"
    preview_root.mkdir(parents=True, exist_ok=True)
    preview_id = f"cad_preview_{digest[32:56]}"
    destination = preview_root / preview_id
    shutil.rmtree(destination, ignore_errors=True)
    stage = Path(tempfile.mkdtemp(prefix=".boolean-preview-", dir=preview_root))
    try:
        output_manifest = _worker(source, stage, _case_transforms(case, manifest), updated_spec)
        transforms = _case_transforms(case, manifest)
        for body in output_manifest["bodies"]:
            transforms.setdefault(body["name"], canonical_transform(body.get("transform")).model_dump(mode="json") | {
                "enabled": body.get("enabled", True),
            })
        (stage / "transforms.json").write_text(json.dumps(transforms, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        patches = rematch_patch_manifest(manifest, output_manifest, load_patch_manifest(case))
        (stage / "patches.json").write_text(patches.model_dump_json(indent=2) + "\n", encoding="utf-8")
        before_faces = manifest_face_ids(manifest)
        after_faces = manifest_face_ids(output_manifest)
        all_face_areas = [
            float(face.get("area_m2", 0))
            for body in output_manifest["bodies"] for face in body.get("faces", [])
        ]
        sliver_threshold = max(sum(all_face_areas) * 1.0e-8, 1.0e-12)
        sliver_faces = [
            face["face_id"] for body in output_manifest["bodies"] for face in body.get("faces", [])
            if float(face.get("area_m2", 0)) < sliver_threshold
        ]
        diagnostics = patch_diagnostics(output_manifest, patches)
        preview_modules = [
            (_preview_module(case, body["name"], stage / "geometry" / Path(body["stl_path"]).name) | {
                "entity_id": body.get("entity_id", body["name"]),
                "body_id": body.get("entity_id", body["name"]),
                "source_label": body.get("label", body["name"]),
                "faces": [
                    _preview_module(case, face["face_id"], stage / "faces" / Path(face["stl_path"]).name) | face
                    for face in body.get("faces", [])
                ],
            })
            for body in output_manifest["bodies"] if body.get("enabled") is not False
        ]
        for module in preview_modules:
            module["stl_url"] = module["stl_url"].replace(stage.name, preview_id)
            for face in module["faces"]:
                face["stl_url"] = face["stl_url"].replace(stage.name, preview_id)
        artifact_hash = _preview_artifact_hash(stage)
        report = {
            "schema_version": 1,
            "preview_id": preview_id,
            "base_revision_id": base_revision_id,
            "operation": operation.model_dump(mode="json"),
            "before": {
                "solid_count": len(manifest["bodies"]),
                "volume_m3": sum(float(body.get("volume_m3", 0)) for body in manifest["bodies"]),
            },
            "after": {
                "solid_count": len(output_manifest["bodies"]),
                "volume_m3": sum(float(body.get("volume_m3", 0)) for body in output_manifest["bodies"]),
                "shape_valid": all(body.get("valid") and body.get("closed") for body in output_manifest["bodies"]),
            },
            "faces": {
                "added": sorted(after_faces - before_faces),
                "removed": sorted(before_faces - after_faces),
                "sliver_threshold_m2": sliver_threshold,
                "sliver_face_ids": sliver_faces,
            },
            "patch_diagnostics": diagnostics,
            "apply_allowed": not diagnostics["ambiguous_rematches"] and not diagnostics["unresolved_rematches"] and not diagnostics["conflicts"] and not sliver_faces,
            "artifact_hash": artifact_hash,
            "preview_modules": preview_modules,
        }
        (stage / "preview.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        stage.replace(destination)
        return report
    except Exception:
        shutil.rmtree(stage, ignore_errors=True)
        raise


def _preview_dir(case: Path, preview_id: str) -> Path:
    if not re.fullmatch(r"cad_preview_[a-f0-9]{24}", preview_id):
        raise RevisionNotFoundError("invalid boolean preview ID")
    path = case / FREECAD_RELATIVE / "previews" / preview_id
    if not path.is_dir():
        raise RevisionNotFoundError(f"boolean preview not found: {preview_id}")
    return path


def _parameter_preview_dir(case: Path, preview_id: str) -> Path:
    if not re.fullmatch(r"cad_param_preview_[a-f0-9]{24}", preview_id):
        raise RevisionNotFoundError("invalid FreeCAD parameter preview ID")
    path = case / FREECAD_RELATIVE / "previews" / preview_id
    if not path.is_dir():
        raise RevisionNotFoundError(f"FreeCAD parameter preview not found: {preview_id}")
    return path


def _parameter_preview(case: Path, req: FreeCadParameterPreviewRequest) -> dict:
    ensure_revision_baseline(case)
    current_id = current_revision_id(case)
    if req.base_revision_id != current_id:
        raise RevisionConflictError(
            f"stale geometry revision: expected {req.base_revision_id}, current {current_id}"
        )
    manifest = load_freecad_manifest(case)
    updated_spec, old_value, new_value = edit_primitive_parameter(load_model_spec(case), req.edit)
    identity_seed = json.dumps({
        "base_revision_id": current_id,
        "edit": req.edit.model_dump(mode="json"),
    }, sort_keys=True, separators=(",", ":")).encode()
    digest = hashlib.sha256(identity_seed).hexdigest()
    preview_id = f"cad_param_preview_{digest[:24]}"
    preview_root = case / FREECAD_RELATIVE / "previews"
    preview_root.mkdir(parents=True, exist_ok=True)
    destination = preview_root / preview_id
    shutil.rmtree(destination, ignore_errors=True)
    stage = Path(tempfile.mkdtemp(prefix=".parameter-preview-", dir=preview_root))
    try:
        output_manifest = _worker(
            active_source_path(case), stage, _case_transforms(case, manifest), updated_spec,
        )
        transforms = _case_transforms(case, manifest)
        for body in output_manifest["bodies"]:
            transforms.setdefault(body["name"], canonical_transform(body.get("transform")).model_dump(mode="json") | {
                "enabled": body.get("enabled", True),
            })
        (stage / "transforms.json").write_text(json.dumps(transforms, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        patches = rematch_patch_manifest(manifest, output_manifest, load_patch_manifest(case))
        (stage / "patches.json").write_text(patches.model_dump_json(indent=2) + "\n", encoding="utf-8")
        before_faces = manifest_face_ids(manifest)
        after_faces = manifest_face_ids(output_manifest)
        all_face_areas = [
            float(face.get("area_m2", 0))
            for body in output_manifest["bodies"] for face in body.get("faces", [])
        ]
        sliver_threshold = max(sum(all_face_areas) * 1.0e-8, 1.0e-12)
        sliver_faces = [
            face["face_id"] for body in output_manifest["bodies"] for face in body.get("faces", [])
            if float(face.get("area_m2", 0)) < sliver_threshold
        ]
        diagnostics = patch_diagnostics(output_manifest, patches)
        preview_modules = [
            (_preview_module(case, body["name"], stage / "geometry" / Path(body["stl_path"]).name) | {
                "entity_id": body.get("entity_id", body["name"]),
                "body_id": body.get("entity_id", body["name"]),
                "source_label": body.get("label", body["name"]),
                "faces": [
                    _preview_module(case, face["face_id"], stage / "faces" / Path(face["stl_path"]).name) | face
                    for face in body.get("faces", [])
                ],
            })
            for body in output_manifest["bodies"] if body.get("enabled") is not False
        ]
        for module in preview_modules:
            module["stl_url"] = module["stl_url"].replace(stage.name, preview_id)
            for face in module["faces"]:
                face["stl_url"] = face["stl_url"].replace(stage.name, preview_id)
        report = {
            "schema_version": 1,
            "preview_id": preview_id,
            "preview_type": "edit_parameter",
            "base_revision_id": current_id,
            "edit": req.edit.model_dump(mode="json"),
            "old_value_m": old_value,
            "new_value_m": new_value,
            "before": {
                "solid_count": len(manifest["bodies"]),
                "volume_m3": sum(float(body.get("volume_m3", 0)) for body in manifest["bodies"]),
            },
            "after": {
                "solid_count": len(output_manifest["bodies"]),
                "volume_m3": sum(float(body.get("volume_m3", 0)) for body in output_manifest["bodies"]),
                "shape_valid": all(body.get("valid") and body.get("closed") for body in output_manifest["bodies"]),
            },
            "faces": {
                "added": sorted(after_faces - before_faces),
                "removed": sorted(before_faces - after_faces),
                "sliver_threshold_m2": sliver_threshold,
                "sliver_face_ids": sliver_faces,
            },
            "patch_diagnostics": diagnostics,
            "apply_allowed": not diagnostics["ambiguous_rematches"] and not diagnostics["unresolved_rematches"] and not diagnostics["conflicts"] and not sliver_faces,
            "artifact_hash": _preview_artifact_hash(stage),
            "preview_modules": preview_modules,
        }
        (stage / "preview.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        stage.replace(destination)
        return report
    except Exception:
        shutil.rmtree(stage, ignore_errors=True)
        raise


@router.post("/inspect")
def inspect_freecad_case(req: FreeCadInspectRequest) -> dict:
    case = validate_case_path(req.case_path)
    manifest = load_freecad_manifest(case)
    patches = load_patch_manifest(case)
    return {
        "case_path": str(case),
        "provider": "freecad",
        "bodies": manifest_body_descriptors(case, manifest),
        "entity_names": load_entity_names(case).model_dump(mode="json"),
        "patch_manifest": patches.model_dump(mode="json"),
        "patch_diagnostics": patch_diagnostics(manifest, patches),
        "revision_state": load_revision_state(case),
        "revisions": list_revisions(case),
    }


@router.post("/validate")
def validate_freecad_case(req: FreeCadInspectRequest) -> dict:
    case = validate_case_path(req.case_path)
    manifest = load_freecad_manifest(case)
    patches = load_patch_manifest(case)
    names = load_entity_names(case)
    errors: list[str] = []
    shape_errors: list[str] = []
    warnings: list[str] = []
    try:
        validate_entity_names(manifest, names)
    except ValueError as exc:
        errors.append(str(exc))
    for body in manifest["bodies"]:
        if body.get("valid") is False:
            shape_errors.append(f"{body.get('entity_id', body['name'])}: invalid B-rep shape")
        if body.get("closed") is False:
            shape_errors.append(f"{body.get('entity_id', body['name'])}: open B-rep shape")
        artifact = (case / str(body.get("stl_path") or "")).resolve()
        if not artifact.is_relative_to(case.resolve()) or not artifact.is_file():
            shape_errors.append(f"{body.get('entity_id', body['name'])}: body STL is missing")
        for face in body.get("faces", []):
            face_artifact = (case / str(face.get("stl_path") or "")).resolve()
            if not face_artifact.is_relative_to(case.resolve()) or not face_artifact.is_file():
                shape_errors.append(f"{face.get('face_id')}: face STL is missing")
    errors.extend(shape_errors)
    diagnostics = patch_diagnostics(manifest, patches)
    if diagnostics["conflicts"]:
        errors.append("patch manifest contains conflicting face assignments")
    if diagnostics["ambiguous_rematches"] or diagnostics["unresolved_rematches"]:
        warnings.append("patch rematching requires review")
    if diagnostics["unassigned_face_ids"]:
        warnings.append(f"{len(diagnostics['unassigned_face_ids'])} CAD faces are unassigned")
    return {
        "case_path": str(case),
        "status": "failed" if errors else "passed",
        "shape_valid": not shape_errors,
        "patch_ready": diagnostics["ready"],
        "revision_id": current_revision_id(case),
        "errors": errors,
        "warnings": warnings,
        "patch_diagnostics": diagnostics,
    }


@router.post("/entities/rename", response_model=FreeCadImportResponse)
def rename_freecad_entity(req: FreeCadEntityRenameRequest) -> FreeCadImportResponse:
    case = validate_case_path(req.case_path)
    try:
        with geometry_lock(case):
            ensure_revision_baseline(case)
            current_id = current_revision_id(case)
            if req.base_revision_id is not None and req.base_revision_id != current_id:
                raise RevisionConflictError(
                    f"stale geometry revision: expected {req.base_revision_id}, current {current_id}"
                )
            manifest = load_freecad_manifest(case)
            known = {str(body.get("entity_id") or "") for body in manifest["bodies"]}
            if req.entity_id not in known:
                raise ValueError("CAD entity does not exist")
            current_names = load_entity_names(case)
            updated = CadEntityNames(
                names={**current_names.names, req.entity_id: req.name},
                face_names=current_names.face_names,
            )
            validate_entity_names(manifest, updated)
            create_revision(
                case,
                operation=RevisionOperation(
                    type="rename_entity",
                    parameters={"entity_id": req.entity_id, "name": req.name},
                ),
                actor=req.actor,
                patch_manifest=load_patch_manifest(case),
                entity_names=updated,
                expected_parent=current_id,
            )
            return _revision_response(case)
    except (RevisionConflictError, RevisionNotFoundError, ValueError) as exc:
        _raise_revision_error(exc, "freecad_entity_rename")


@router.post("/faces/rename", response_model=FreeCadImportResponse)
def rename_freecad_face(req: FreeCadFaceRenameRequest) -> FreeCadImportResponse:
    case = validate_case_path(req.case_path)
    try:
        with geometry_lock(case):
            ensure_revision_baseline(case)
            current_id = current_revision_id(case)
            if req.base_revision_id is not None and req.base_revision_id != current_id:
                raise RevisionConflictError(
                    f"stale geometry revision: expected {req.base_revision_id}, current {current_id}"
                )
            manifest = load_freecad_manifest(case)
            if req.face_id not in manifest_face_ids(manifest):
                raise ValueError("CAD face does not exist")
            current_names = load_entity_names(case)
            updated = CadEntityNames(
                names=current_names.names,
                face_names={**current_names.face_names, req.face_id: req.name},
            )
            validate_entity_names(manifest, updated)
            create_revision(
                case,
                operation=RevisionOperation(
                    type="rename_face",
                    parameters={"face_id": req.face_id, "name": req.name},
                ),
                actor=req.actor,
                patch_manifest=load_patch_manifest(case),
                entity_names=updated,
                expected_parent=current_id,
            )
            return _revision_response(case)
    except (RevisionConflictError, RevisionNotFoundError, ValueError) as exc:
        _raise_revision_error(exc, "freecad_face_rename")


@router.post("/patches/upsert", response_model=FreeCadImportResponse)
def upsert_freecad_patch(req: FreeCadPatchUpsertRequest) -> FreeCadImportResponse:
    case = validate_case_path(req.case_path)
    try:
        with geometry_lock(case):
            ensure_revision_baseline(case)
            current_id = current_revision_id(case)
            if req.base_revision_id is not None and req.base_revision_id != current_id:
                raise RevisionConflictError(f"stale geometry revision: expected {req.base_revision_id}, current {current_id}")
            current = load_patch_manifest(case)
            existing_ids = {group.patch_id for group in current.groups}
            patch_id = req.patch_id or _patch_id(req.name, existing_ids)
            group = CadPatchGroup(
                patch_id=patch_id,
                name=req.name,
                semantic=req.semantic,
                face_ids=req.face_ids,
                selectors=req.selectors if req.selectors is not None else next((
                    item.selectors for item in current.groups if item.patch_id == patch_id
                ), ()),
            )
            groups = [item for item in current.groups if item.patch_id != patch_id]
            groups.append(group)
            updated = CadPatchManifest(groups=tuple(sorted(groups, key=lambda item: item.patch_id)))
            validate_patch_manifest(load_freecad_manifest(case), updated)
            create_revision(
                case,
                operation=RevisionOperation(type="assign_patch", parameters=group.model_dump(mode="json")),
                actor=req.actor,
                patch_manifest=updated,
                expected_parent=current_id,
            )
            return _revision_response(case)
    except (RevisionConflictError, RevisionNotFoundError, ValueError) as exc:
        _raise_revision_error(exc, "freecad_patch_validation")


@router.post("/patches/delete", response_model=FreeCadImportResponse)
def delete_freecad_patch(req: FreeCadPatchDeleteRequest) -> FreeCadImportResponse:
    case = validate_case_path(req.case_path)
    try:
        with geometry_lock(case):
            ensure_revision_baseline(case)
            current_id = current_revision_id(case)
            if req.base_revision_id is not None and req.base_revision_id != current_id:
                raise RevisionConflictError(f"stale geometry revision: expected {req.base_revision_id}, current {current_id}")
            current = load_patch_manifest(case)
            if not any(group.patch_id == req.patch_id for group in current.groups):
                raise HTTPException(404, {"stage": "freecad_patch_delete", "message": "patch group not found"})
            updated = CadPatchManifest(groups=tuple(
                group for group in current.groups if group.patch_id != req.patch_id
            ))
            create_revision(
                case,
                operation=RevisionOperation(type="delete_patch", parameters={"patch_id": req.patch_id}),
                actor=req.actor,
                patch_manifest=updated,
                expected_parent=current_id,
            )
            return _revision_response(case)
    except HTTPException:
        raise
    except (RevisionConflictError, RevisionNotFoundError, ValueError) as exc:
        _raise_revision_error(exc, "freecad_patch_delete")


@router.post("/patches/rematch/confirm", response_model=FreeCadImportResponse)
def confirm_freecad_patch_rematch(req: FreeCadPatchRematchConfirmRequest) -> FreeCadImportResponse:
    case = validate_case_path(req.case_path)
    try:
        with geometry_lock(case):
            ensure_revision_baseline(case)
            current_id = current_revision_id(case)
            if req.base_revision_id != current_id:
                raise RevisionConflictError(f"stale geometry revision: expected {req.base_revision_id}, current {current_id}")
            manifest = load_freecad_manifest(case)
            updated = confirm_patch_rematch(
                manifest,
                load_patch_manifest(case),
                source_face_id=req.source_face_id,
                target_face_id=req.target_face_id,
            )
            validate_patch_manifest(manifest, updated)
            create_revision(
                case,
                operation=RevisionOperation(type="confirm_patch_rematch", parameters={
                    "source_face_id": req.source_face_id,
                    "target_face_id": req.target_face_id,
                }),
                actor=req.actor,
                patch_manifest=updated,
                expected_parent=current_id,
            )
            return _revision_response(case)
    except (RevisionConflictError, RevisionNotFoundError, ValueError) as exc:
        _raise_revision_error(exc, "freecad_patch_rematch")


@router.post("/primitives", response_model=FreeCadImportResponse)
def create_freecad_primitive(req: FreeCadPrimitiveRequest) -> FreeCadImportResponse:
    case = validate_case_path(req.case_path)
    try:
        with geometry_lock(case):
            ensure_revision_baseline(case)
            current_id = current_revision_id(case)
            if req.base_revision_id is not None and req.base_revision_id != current_id:
                raise RevisionConflictError(f"stale geometry revision: expected {req.base_revision_id}, current {current_id}")
            manifest = load_freecad_manifest(case)
            spec = load_model_spec(case)
            names = {record.definition.name for record in spec.primitives}
            if req.primitive.name in names:
                raise ValueError(f"primitive name already exists: {req.primitive.name}")
            identity_payload = json.dumps({
                "parent": current_id,
                "primitive": req.primitive.model_dump(mode="json"),
            }, sort_keys=True, separators=(",", ":")).encode()
            entity_id = f"cad_entity_{hashlib.sha256(identity_payload).hexdigest()[:16]}"
            if entity_id in {body.get("entity_id") for body in manifest["bodies"]}:
                raise ValueError("primitive identity collides with an existing entity")
            updated_spec = spec.model_copy(update={
                "primitives": (*spec.primitives, CadPrimitiveRecord(entity_id=entity_id, definition=req.primitive)),
            })
            transforms = _case_transforms(case, manifest)
            source = active_source_path(case)
            with tempfile.TemporaryDirectory(prefix="freecad-primitive-", dir=case / ".prepfoam") as directory:
                staged = Path(directory)
                worker_manifest = _worker(source, staged, transforms, updated_spec)
                output_transforms = {
                    body["name"]: canonical_transform(body.get("transform")).model_dump(mode="json") | {
                        "enabled": body.get("enabled", True),
                    }
                    for body in worker_manifest["bodies"]
                }
                patches = rematch_patch_manifest(manifest, worker_manifest, load_patch_manifest(case))
                create_revision(
                    case,
                    operation=RevisionOperation(type="create_primitive", parameters={
                        "entity_id": entity_id,
                        "primitive": req.primitive.model_dump(mode="json"),
                    }),
                    actor=req.actor,
                    patch_manifest=patches,
                    worker_output=staged,
                    transforms=output_transforms,
                    expected_parent=current_id,
                )
            return _revision_response(case)
    except (RevisionConflictError, RevisionNotFoundError, ValueError) as exc:
        _raise_revision_error(exc, "freecad_primitive")


@router.post("/booleans/preview")
def preview_freecad_boolean(req: FreeCadBooleanPreviewRequest) -> dict:
    case = validate_case_path(req.case_path)
    try:
        with geometry_lock(case):
            return _boolean_preview(
                case,
                base_revision_id=req.base_revision_id,
                kind=req.kind,
                operand_entity_ids=req.operand_entity_ids,
                result_name=req.result_name,
            )
    except HTTPException:
        raise
    except (RevisionConflictError, RevisionNotFoundError, ValueError) as exc:
        _raise_revision_error(exc, "freecad_boolean_preview")


@router.post("/fluid-domain/preview")
def preview_freecad_fluid_domain(req: FreeCadFluidDomainPreviewRequest) -> dict:
    case = validate_case_path(req.case_path)
    try:
        operands = (req.enclosure_entity_id, *req.obstacle_entity_ids)
        with geometry_lock(case):
            return _boolean_preview(
                case,
                base_revision_id=req.base_revision_id,
                kind="extract_fluid_domain",
                operand_entity_ids=operands,
                result_name=req.result_name,
            )
    except HTTPException:
        raise
    except (RevisionConflictError, RevisionNotFoundError, ValueError) as exc:
        _raise_revision_error(exc, "freecad_fluid_domain_preview")


@router.post("/booleans/apply", response_model=FreeCadImportResponse)
def apply_freecad_boolean(req: FreeCadBooleanApplyRequest) -> FreeCadImportResponse:
    case = validate_case_path(req.case_path)
    try:
        with geometry_lock(case):
            ensure_revision_baseline(case)
            current_id = current_revision_id(case)
            if req.base_revision_id != current_id:
                raise RevisionConflictError(f"stale geometry revision: expected {req.base_revision_id}, current {current_id}")
            preview = _preview_dir(case, req.preview_id)
            report = json.loads((preview / "preview.json").read_text(encoding="utf-8"))
            if report.get("base_revision_id") != current_id:
                raise RevisionConflictError("boolean preview was created from a different geometry revision")
            if report.get("artifact_hash") != _preview_artifact_hash(preview):
                raise RevisionConflictError("boolean preview artifacts changed after validation")
            output_manifest = json.loads((preview / "manifest.json").read_text(encoding="utf-8"))
            patches = CadPatchManifest.model_validate_json((preview / "patches.json").read_text(encoding="utf-8"))
            for source_face_id, target_face_id in sorted(req.rematch_confirmations.items()):
                patches = confirm_patch_rematch(
                    output_manifest, patches,
                    source_face_id=source_face_id, target_face_id=target_face_id,
                )
            diagnostics = patch_diagnostics(output_manifest, patches)
            if diagnostics["ambiguous_rematches"] or diagnostics["unresolved_rematches"] or diagnostics["unresolved_assignments"]:
                raise RevisionConflictError("boolean preview has unresolved patch rematches")
            if diagnostics["conflicts"]:
                raise RevisionConflictError("boolean preview has conflicting patch assignments")
            if report["faces"]["sliver_face_ids"]:
                raise RevisionConflictError("boolean preview contains faces below the sliver-area gate")
            transforms = json.loads((preview / "transforms.json").read_text(encoding="utf-8"))
            create_revision(
                case,
                operation=RevisionOperation(type=report["operation"]["kind"], parameters={
                    "preview_id": req.preview_id,
                    "operation": report["operation"],
                    "rematch_confirmations": req.rematch_confirmations,
                }),
                actor=req.actor,
                patch_manifest=patches,
                worker_output=preview,
                transforms=transforms,
                expected_parent=current_id,
            )
            return _revision_response(case)
    except (OSError, json.JSONDecodeError) as exc:
        _raise_revision_error(ValueError("invalid boolean preview artifacts"), "freecad_boolean_apply")
    except (RevisionConflictError, RevisionNotFoundError, ValueError) as exc:
        _raise_revision_error(exc, "freecad_boolean_apply")


@router.post("/parameters/preview")
def preview_freecad_parameter(req: FreeCadParameterPreviewRequest) -> dict:
    case = validate_case_path(req.case_path)
    try:
        with geometry_lock(case):
            return _parameter_preview(case, req)
    except HTTPException:
        raise
    except (RevisionConflictError, RevisionNotFoundError, ValueError) as exc:
        _raise_revision_error(exc, "freecad_parameter_preview")


@router.post("/parameters/apply", response_model=FreeCadImportResponse)
def apply_freecad_parameter(req: FreeCadParameterApplyRequest) -> FreeCadImportResponse:
    case = validate_case_path(req.case_path)
    try:
        with geometry_lock(case):
            ensure_revision_baseline(case)
            current_id = current_revision_id(case)
            if req.base_revision_id != current_id:
                raise RevisionConflictError(
                    f"stale geometry revision: expected {req.base_revision_id}, current {current_id}"
                )
            preview = _parameter_preview_dir(case, req.preview_id)
            report = json.loads((preview / "preview.json").read_text(encoding="utf-8"))
            if report.get("preview_type") != "edit_parameter" or report.get("base_revision_id") != current_id:
                raise RevisionConflictError("parameter preview was created from a different geometry revision")
            if report.get("artifact_hash") != _preview_artifact_hash(preview):
                raise RevisionConflictError("parameter preview artifacts changed after validation")
            output_manifest = json.loads((preview / "manifest.json").read_text(encoding="utf-8"))
            patches = CadPatchManifest.model_validate_json((preview / "patches.json").read_text(encoding="utf-8"))
            for source_face_id, target_face_id in sorted(req.rematch_confirmations.items()):
                patches = confirm_patch_rematch(
                    output_manifest, patches,
                    source_face_id=source_face_id, target_face_id=target_face_id,
                )
            diagnostics = patch_diagnostics(output_manifest, patches)
            if diagnostics["ambiguous_rematches"] or diagnostics["unresolved_rematches"] or diagnostics["unresolved_assignments"]:
                raise RevisionConflictError("parameter preview has unresolved patch rematches")
            if diagnostics["conflicts"]:
                raise RevisionConflictError("parameter preview has conflicting patch assignments")
            if report["faces"]["sliver_face_ids"]:
                raise RevisionConflictError("parameter preview contains faces below the sliver-area gate")
            transforms = json.loads((preview / "transforms.json").read_text(encoding="utf-8"))
            create_revision(
                case,
                operation=RevisionOperation(type="edit_parameter", parameters={
                    "preview_id": req.preview_id,
                    "edit": report["edit"],
                    "old_value_m": report["old_value_m"],
                    "new_value_m": report["new_value_m"],
                    "rematch_confirmations": req.rematch_confirmations,
                }),
                actor=req.actor,
                patch_manifest=patches,
                worker_output=preview,
                transforms=transforms,
                expected_parent=current_id,
            )
            return _revision_response(case)
    except (OSError, json.JSONDecodeError) as exc:
        _raise_revision_error(ValueError("invalid parameter preview artifacts"), "freecad_parameter_apply")
    except (RevisionConflictError, RevisionNotFoundError, ValueError) as exc:
        _raise_revision_error(exc, "freecad_parameter_apply")


@router.post("/revisions")
def freecad_revisions(req: FreeCadRevisionRequest) -> dict:
    case = validate_case_path(req.case_path)
    with geometry_lock(case):
        ensure_revision_baseline(case)
        return {"state": load_revision_state(case), "revisions": list_revisions(case)}


@router.post("/revisions/switch", response_model=FreeCadImportResponse)
def activate_freecad_revision(req: FreeCadRevisionSwitchRequest) -> FreeCadImportResponse:
    case = validate_case_path(req.case_path)
    try:
        with geometry_lock(case):
            ensure_revision_baseline(case)
            current_id = current_revision_id(case)
            if req.base_revision_id is not None and req.base_revision_id != current_id:
                raise RevisionConflictError(f"stale geometry revision: expected {req.base_revision_id}, current {current_id}")
            switch_revision(case, req.revision_id, redo_stack=[])
            return _revision_response(case)
    except (RevisionConflictError, RevisionNotFoundError, ValueError) as exc:
        _raise_revision_error(exc, "freecad_revision_switch")


@router.post("/revisions/undo", response_model=FreeCadImportResponse)
def undo_freecad_revision(req: FreeCadRevisionRequest) -> FreeCadImportResponse:
    case = validate_case_path(req.case_path)
    try:
        with geometry_lock(case):
            ensure_revision_baseline(case)
            current_id = current_revision_id(case)
            if req.base_revision_id is not None and req.base_revision_id != current_id:
                raise RevisionConflictError(f"stale geometry revision: expected {req.base_revision_id}, current {current_id}")
            undo_revision(case)
            return _revision_response(case)
    except (RevisionConflictError, RevisionNotFoundError, ValueError) as exc:
        _raise_revision_error(exc, "freecad_revision_undo")


@router.post("/revisions/redo", response_model=FreeCadImportResponse)
def redo_freecad_revision_endpoint(req: FreeCadRevisionRequest) -> FreeCadImportResponse:
    case = validate_case_path(req.case_path)
    try:
        with geometry_lock(case):
            ensure_revision_baseline(case)
            current_id = current_revision_id(case)
            if req.base_revision_id is not None and req.base_revision_id != current_id:
                raise RevisionConflictError(f"stale geometry revision: expected {req.base_revision_id}, current {current_id}")
            redo_revision(case)
            return _revision_response(case)
    except (RevisionConflictError, RevisionNotFoundError, ValueError) as exc:
        _raise_revision_error(exc, "freecad_revision_redo")


@router.post("/revisions/diff")
def diff_freecad_revisions(req: FreeCadRevisionDiffRequest) -> dict:
    case = validate_case_path(req.case_path)
    try:
        return revision_diff(case, req.left_revision_id, req.right_revision_id)
    except (RevisionConflictError, RevisionNotFoundError, ValueError) as exc:
        _raise_revision_error(exc, "freecad_revision_diff")
