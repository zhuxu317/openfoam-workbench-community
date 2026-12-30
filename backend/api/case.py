"""Case bundle export / import.

A "case bundle" is a single .zip that contains an entire OpenFOAM case
(geometry mesh, time snapshots, controlDict, logs, optional VTK output)
plus a `metadata.json` capturing the workflow state (labels, monitors,
solver config) that drove the run. Reimporting recreates the case under
`data/cases/` and restores the workflow so the Vue UI can pick up where
the user left off — typically just to view results.
"""

from __future__ import annotations

import io
import hashlib
import json
import os
import re
import struct
import shutil
import subprocess
import threading
import tempfile
from contextlib import contextmanager
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Literal, Optional
from uuid import uuid4

from fastapi import APIRouter, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from core import jobs, native_preview
from core.benchmark_seeds import (
    BenchmarkSeedSelections,
    available_benchmark_seeds,
    import_benchmark_seed,
)
from core.case_artifacts import (
    geometry_source,
    migrate_legacy_geometry_artifacts,
    uses_blockmesh_geometry,
)
from core.blockmesh_import import (
    PITZDAILY_SOURCE,
    create_pitzdaily_case,
    inspect_case as inspect_blockmesh_case,
    register_installed_tutorial_case,
    register_installed_tutorial_root,
    register_installed_tutorial_source,
    openfoam_identity,
    parse_blockmesh_summary,
    patch_catalog as blockmesh_patch_catalog,
    state_for_case as blockmesh_state_for_case,
    tutorial_source_fingerprint,
)
from core.case_deployment import SaveDeploymentRequest, read_deployment, save_deployment
from core.case_documents import read_bytes
from core.case_paths import (
    DEFAULT_CASES_ROOT,
    case_path_from_name,
    current_workspace_trusted,
    is_openfoam_case,
    validate_case_path,
)
from core.case_validation import validation_status
from core.case_context import get_case_context_service
from core.config import PROJECT_ROOT, settings
from core import learning_tutorial
from core.room_capture import NormalizedRoom, room_interior_mesh_seed
from core.firefoam_v2306 import detect_firefoam_profile
from core.openfoam_compatibility import version_name
from core.example_cases import (
    COVERS_ROOT,
    example_case_key,
    load_example_case_state,
    remove_example_case,
    restore_builtin_example_case,
    set_example_case_favorite,
    upsert_example_case,
)
from core.solvers import (
    DEFAULT_FIRE_PROFILE,
    FM_CHARRING_RACK_BUNDLE,
    FM_V2306_TUTORIAL,
    LEGACY_FIRE_PROFILE,
    get_solver,
)
from core.solver_context import migrate_workflow_context
from core.simulation_plan import SavePlanRequest, read_plan, save_plan
from core import simulation_plan_changes
from core import interactive_plan
from core import plan_cad, plan_preparation, project_trial
from core.tutorial_evidence import chemkin_inputs, chemkin_hashes

router = APIRouter(prefix="/case", tags=["case"])

CASES_ROOT = DEFAULT_CASES_ROOT
EXPORTS_ROOT = PROJECT_ROOT / "data" / "exports"
PRACTICE_CASE_NAME = "pool_fire_roof_practice"

BUNDLE_SCHEMA = "1"
BUNDLE_SUFFIX = ".viscfd.zip"
METADATA_SIDECAR = ".viscfd_metadata.json"
COPILOT_HISTORY = ".prepfoam_copilot.json"
REVISION_HISTORY = ".prepfoam_revisions.json"
EXPORT_MESH_SCRIPT = PROJECT_ROOT / "scripts" / "export_mesh_data.py"
VIZ_PYTHON = settings.prepfoam_viz_python


@router.get('/guide/references')
def case_guide_references(preset: str = ''):
    from core.case_guide import references_for
    return {'references': references_for(preset), 'scope': 'related_examples_not_compatibility'}


@router.get('/guide', response_class=HTMLResponse)
def case_setup_guide(case_path: str, download: bool = False):
    from core.case_access import case_lock
    from core.case_guide import render
    from core.case_paths import safe_case_file
    case = validate_case_path(case_path)
    if not is_openfoam_case(case) and not safe_case_file(case, '.prepfoam_configuration.json').is_file():
        raise HTTPException(400, 'Select a saved Workbench or OpenFOAM Case')
    with case_lock(case):
        html = render(case)
    headers = {'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff',
               'Content-Security-Policy': "default-src 'none'; img-src data:; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; frame-ancestors 'self'; sandbox allow-popups allow-popups-to-escape-sandbox allow-downloads"}
    if download:
        from urllib.parse import quote
        headers['Content-Disposition'] = "attachment; filename=case-guide.html; filename*=UTF-8''" + quote(case.name + '-guide.html', safe='')
    return HTMLResponse(html, headers=headers)


def _plan_case(case_path: str):
    from core.case_paths import safe_case_file
    case = validate_case_path(case_path)
    if not is_openfoam_case(case) and not safe_case_file(case, '.prepfoam_configuration.json').is_file():
        raise HTTPException(400, 'Select a saved Workbench or OpenFOAM Case')
    return case


@router.get('/input-fingerprint')
def input_fingerprint(case_path: str):
    from core.case_access import portable_manifest
    return portable_manifest(_plan_case(case_path))


@router.get('/deployment')
def case_deployment(case_path: str):
    return read_deployment(_plan_case(case_path))


@router.put('/deployment')
def update_case_deployment(req: SaveDeploymentRequest):
    return save_deployment(_plan_case(req.case_path), req.document, req.expected_revision)


from core.project_environment import Selection as EnvironmentSelection
from core.project_environment import recorded_case_version


class EnvironmentRequest(BaseModel):
    case_path: str
    selection: EnvironmentSelection
    expected_revision: str = ''
    case_revision: str = ''
    preview_hash: str = ''


@router.get('/environment')
def project_environment(case_path: str = ''):
    from core.project_environment import get, catalog
    if not case_path:
        import socket
        from core.openfoam_compatibility import runtime_inventory
        return {'status': 'no_case', 'target': {'host': socket.gethostname()}, 'catalog': catalog(),
                'setup': {'status': 'no_case'}, 'inventory': runtime_inventory()}
    return get(_plan_case(case_path))


@router.get('/environment/inspect')
def inspect_environment(runtime_id: str, case_path: str = '', application: str = ''):
    from core.project_environment import inspect_installation
    return inspect_installation(_plan_case(case_path) if case_path else None, runtime_id, application)


@router.post('/environment/preview')
def preview_environment(req: EnvironmentRequest):
    from core import case_access
    from core.project_environment import preview
    case = _plan_case(req.case_path)
    with case_access.case_lock(case):
        if req.case_revision:
            case_access.check_revision(case, req.case_revision)
        result = preview(case, req.selection)
        if req.case_revision and result['case_revision'] != req.case_revision:
            raise HTTPException(409, 'Case inputs changed. Refresh the environment and preview again.')
        return result


@router.post('/environment/save')
def save_environment(req: EnvironmentRequest):
    from core.project_environment import save, Selection
    return save(_plan_case(req.case_path), req.selection, req.expected_revision, req.case_revision, req.preview_hash)


@router.get('/environment/knowledge')
def environment_knowledge(case_path: str):
    from core.project_environment import knowledge_context
    return knowledge_context(_plan_case(case_path))


@router.get('/plan')
def simulation_plan(case_path: str):
    from core.case_access import case_lock
    case = _plan_case(case_path)
    with case_lock(case):
        return read_plan(case)


@router.get('/plan/changes')
def plan_changes(case_path: str, change_id: str = '', offset: int = Query(0, ge=0)):
    return simulation_plan_changes.observe(_plan_case(case_path), change_id, offset)


@router.get('/plan/interactive')
def interactive_document(case_path: str):
    return interactive_plan.context(_plan_case(case_path))


@router.post('/plan/car-preview')
def preview_car(req: plan_cad.CarPreview, request: Request):
    from api.codex_bridge import local_owner
    local_owner(request)
    return plan_cad.preview(_plan_case(req.case_path), req)


@router.post('/plan/trial')
def trial_step(req: project_trial.Trial, request: Request):
    from api.codex_bridge import local_owner
    local_owner(request)
    return project_trial.trial(_plan_case(req.case_path), req)


@router.post('/plan/prepare')
def prepare_plan(req: plan_preparation.PlanPreparation, request: Request):
    from api.codex_bridge import local_owner
    local_owner(request)
    return plan_preparation.prepare(_plan_case(req.case_path), req)


@router.post('/plan/sketch')
def save_plan_sketch(req: interactive_plan.SketchRequest, request: Request):
    from api.codex_bridge import local_owner
    from core import case_access, geometry_annotations
    local_owner(request)
    case = _plan_case(req.case_path)
    with case_access.case_lock(case):
        return geometry_annotations.save_plan_sketch(case, req.case_revision,
            req.model_dump(exclude={'case_path', 'case_revision'}))


@router.get('/plan/sketch')
def read_plan_sketch(case_path: str, annotation_id: str, request: Request):
    from api.codex_bridge import local_owner
    from core.geometry_annotations import get_annotation
    local_owner(request)
    result = get_annotation(_plan_case(case_path), annotation_id, include_images=True)
    if result['geometry_context'].get('source') != 'simulation-plan':
        raise HTTPException(404, 'Plan sketch not found')
    return result


@router.put('/plan/share')
def share_design(req: interactive_plan.ShareRequest, request: Request):
    from api.codex_bridge import local_owner
    local_owner(request)
    return interactive_plan.share(_plan_case(req.case_path), req)


@router.put('/plan/changes')
def decide_plan_change(review: simulation_plan_changes.Review, request: Request):
    from api.codex_bridge import local_owner
    local_owner(request)
    return simulation_plan_changes.decide(_plan_case(review.case_path), review)


@router.get('/schematic')
def case_schematic(case_path: str):
    from core.case_access import case_lock
    from core.case_schematic import observe
    case = _plan_case(case_path)
    with case_lock(case):
        return observe(case)


@router.get('/diagrams')
def project_diagrams(case_path: str):
    from core.case_access import case_lock
    from core.project_diagrams import status
    case=_plan_case(case_path)
    with case_lock(case):return status(case)


@router.get('/status-assessment')
def status_assessment(case_path: str, target_id: str):
    from core.case_access import case_lock
    from core.status_assessment import latest
    case=_plan_case(case_path)
    try:
        with case_lock(case):return latest(case,target_id)
    except ValueError as error:raise HTTPException(422,str(error))


class DiagramRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    case_path: str
    expected_revision: str = Field(pattern=r'^[a-f0-9]{64}$')
    command: dict


@router.post('/diagrams')
def update_project_diagrams(req: DiagramRequest):
    from core.project_diagrams import execute, DiagramCommand
    from pydantic import ValidationError
    try:command=DiagramCommand.model_validate(req.command)
    except ValidationError as error:raise HTTPException(422,str(error))
    return execute(_plan_case(req.case_path),command.model_dump(),req.expected_revision)


@router.get('/diagrams/artifact')
def diagram_artifact(case_path: str, name: str):
    from fastapi.responses import Response
    from core.case_access import case_lock
    from core.project_diagrams import artifact
    case=_plan_case(case_path)
    with case_lock(case):content=artifact(case,name)
    return Response(content,media_type='image/svg+xml' if name.endswith('.svg') else 'application/xml',headers={
        'Content-Disposition':f'attachment; filename="{name}"','Cache-Control':'no-store','X-Content-Type-Options':'nosniff',
        'Content-Security-Policy':"default-src 'none'; img-src data:; style-src 'unsafe-inline'; sandbox"})


@router.get('/diagrams/image')
def diagram_image(case_path: str, sha256: str):
    from fastapi.responses import Response
    from core.project_diagrams import image_asset
    from core.case_access import case_lock
    case=_plan_case(case_path)
    with case_lock(case):raw=image_asset(case,sha256)
    return Response(raw,media_type='image/png',headers={'Cache-Control':'private, max-age=31536000, immutable',
        'X-Content-Type-Options':'nosniff','Content-Security-Policy':"default-src 'none'; sandbox"})


@router.get('/physics-presets')
def case_physics_presets(case_path: str, expected_revision: str):
    from core.case_access import case_lock, revision
    from core.physics_presets import physics_presets
    case = _plan_case(case_path)
    with case_lock(case):
        if revision(case) != expected_revision:
            raise HTTPException(409, 'Case changed. Refresh the saved inputs before editing physics.')
        data = physics_presets(case)
        if revision(case) != expected_revision:
            raise HTTPException(409, 'Case changed during physics inspection.')
        return {**data, 'revision': expected_revision}


@router.get('/regions')
def case_regions(case_path: str, time_name: str | None = None):
    from core.case_access import case_lock, revision
    from core.region_model import region_context
    case = _plan_case(case_path)
    with case_lock(case):
        return {**region_context(case, time_name=time_name), 'revision': revision(case)}


@router.put('/plan')
def save_simulation_plan(req: SavePlanRequest):
    return save_plan(_plan_case(req.case_path), req.document, req.expected_revision,
                     case_revision=req.case_revision, shared_revision=req.shared_revision)


@router.get('/plan/reference', response_class=HTMLResponse)
def simulation_plan_reference(case_id: str):
    from core.plugin_workspace import resolve_case
    return case_setup_guide(str(resolve_case(case_id)))


@router.get('/plan/cases')
def simulation_plan_cases():
    from core import plugin_workspace as workspace
    with workspace.db() as connection:
        records = workspace.rows(connection, 'case')
    choices = []
    for record in records:
        try:
            path = workspace.resolve_case(record['case_id'])
        except HTTPException:
            continue
        choices.append({'case_id': record['case_id'], 'name': path.name})
    return {'cases': sorted(choices, key=lambda row: row['name'].lower())}

# Skip junk + huge intermediates that are easy to regenerate.
SKIP_DIRS = {"__pycache__", "meshVTK", "processor0", "processor1", "processor2", "processor3"}
SKIP_EXTS = {".pyc", ".pyo"}


class ExportRequest(BaseModel):
    case_path: str = Field(..., description="Absolute path to the case directory")
    workflow: dict = Field(default_factory=dict, description="Workflow state snapshot to embed")
    include_vtk: bool = Field(True, description="Include the foamToVTK output (can be large)")
    include_time_dirs: bool = Field(True, description="Include OpenFOAM time directories (the results)")


class CaseTreeRequest(BaseModel):
    case_path: str = Field(..., description="Absolute path to the active OpenFOAM case")
    max_depth: int = Field(3, ge=1, le=5)
    max_entries: int = Field(500, ge=20, le=2000)


class TutorialSourceRequest(BaseModel):
    source_case_path: str = Field(..., min_length=1)


class TutorialInitializeRequest(TutorialSourceRequest):
    case_name: str = Field(..., min_length=1, max_length=80)
    destination_parent: str | None = None


class PracticeCreateRequest(BaseModel):
    case_name: str = Field(PRACTICE_CASE_NAME, min_length=1, max_length=80)


class PracticeAdvanceRequest(BaseModel):
    case_path: str
    expected_step: str


class GalleryAddRequest(BaseModel):
    source_type: Literal["case", "tutorial"] = "case"
    source_path: str = Field(..., min_length=1)
    title: str | None = Field(None, max_length=120)
    favorite: bool = False


class GalleryFavoriteRequest(BaseModel):
    favorite: bool


class GalleryReferenceRequest(BaseModel):
    entry_key: str | None = None
    source_type: Literal["case", "tutorial"] = "case"
    source_path: str | None = None
    favorite: bool = True
    builtin: bool = False

    def resolved_key(self) -> str:
        if self.entry_key:
            return self.entry_key
        if self.source_path:
            return example_case_key(self.source_type, self.source_path)
        raise HTTPException(422, "entry_key or source_path is required")


_KNOWN_TUTORIALS = (
    ("FM burningBoxesSuppression v2306", FM_V2306_TUTORIAL),
    ("pitzDaily", PITZDAILY_SOURCE),
    ("smallPoolFire2D", Path(settings.prepfoam_openfoam_root) / "tutorials/combustion/fireFoam/LES/smallPoolFire2D"),
    ("smallPoolFire3D", Path(settings.prepfoam_openfoam_root) / "tutorials/combustion/fireFoam/LES/smallPoolFire3D"),
    ("damBreak", Path(settings.prepfoam_openfoam_root) / "tutorials/multiphase/interFoam/laminar/damBreak/damBreak"),
)


def _tutorial_source_roots() -> list[Path]:
    configured = [
        Path(value).expanduser().resolve()
        for value in settings.prepfoam_tutorial_roots.split(os.pathsep)
        if value.strip()
    ]
    configured.extend((CASES_ROOT, CASES_ROOT / "Templates" / "OpenFOAM", FM_V2306_TUTORIAL))
    return list(dict.fromkeys(path for path in configured if path.is_dir()))


def _installed_tutorial_roots() -> list[Path]:
    return list(dict.fromkeys(
        Path(value).expanduser().resolve()
        for value in settings.prepfoam_tutorial_roots.split(os.pathsep)
        if value.strip() and Path(value).expanduser().is_dir()
    ))


def _installed_tutorial_root(source: Path) -> Path | None:
    source = source.resolve()
    candidates = [
        root for root in _installed_tutorial_roots()
        if source == root or source.is_relative_to(root)
    ]
    return max(candidates, key=lambda root: len(root.parts)) if candidates else None


def _case_destination_roots() -> list[Path]:
    configured = [
        Path(value).expanduser().resolve()
        for value in settings.prepfoam_case_destination_roots.split(os.pathsep)
        if value.strip()
    ]
    configured.insert(0, CASES_ROOT)
    return list(dict.fromkeys(configured))


def _tutorial_target(case_name: str, destination_parent: str | None) -> Path:
    validated_name = case_path_from_name(case_name).name
    if not destination_parent:
        return CASES_ROOT / validated_name
    parent = Path(destination_parent).expanduser()
    if not parent.is_absolute():
        raise HTTPException(400, "destination parent must be an absolute server path")
    parent = parent.resolve()
    roots = _case_destination_roots()
    if not any(parent == root or parent.is_relative_to(root) for root in roots):
        raise HTTPException(400, "destination parent is outside PREPFOAM_CASE_DESTINATION_ROOTS")
    if not parent.is_dir():
        raise HTTPException(400, f"destination parent does not exist: {parent}")
    return parent / validated_name


def _tutorial_source(raw_path: str) -> Path:
    source = Path(raw_path).expanduser().resolve()
    roots = _tutorial_source_roots()
    if not any(source == root or source.is_relative_to(root) for root in roots):
        raise HTTPException(
            400,
            "tutorial source must be inside PREPFOAM_TUTORIAL_ROOTS or the configured prepFoam cases root",
        )
    if not is_openfoam_case(source):
        raise HTTPException(
            400,
            "tutorial source must contain constant/ and system/controlDict",
        )
    for directory in ("0", "0.orig", "constant", "system"):
        root = source / directory
        if not root.exists():
            continue
        for item in root.rglob("*"):
            if item.is_symlink() and not item.resolve().is_relative_to(source):
                raise HTTPException(
                    400,
                    f"tutorial source contains a link outside the selected case: {item.relative_to(source)}",
                )
    return source


def _tutorial_version(source: Path) -> str:
    if source.resolve() == FM_V2306_TUTORIAL.resolve():
        return "OpenFOAM-v2306"
    for part in reversed(source.parts):
        match = re.fullmatch(r"OpenFOAM[-_]?v?([0-9A-Za-z.]+)", part, re.IGNORECASE)
        if match:
            return f"OpenFOAM-v{match.group(1)}"
    for relative in ("system/controlDict", "constant/polyMesh/boundary", "0/U"):
        path = source / relative
        if not path.is_file():
            continue
        header = path.read_text(errors="replace")[:3000]
        match = re.search(r"OpenFOAM:.*?Version:\s*v?([0-9A-Za-z.]+)", header, re.DOTALL)
        if match:
            return f"OpenFOAM-v{match.group(1)}"
    return "unknown"


def _tutorial_input_files(source: Path) -> list[Path]:
    files = [source / name for name in chemkin_inputs(source)]
    for directory in ("0", "0.orig", "constant", "system"):
        root = source / directory
        if root.is_dir():
            files.extend(
                path
                for path in root.rglob("*")
                if path.is_file()
                and "polyMesh" not in path.relative_to(source).parts
            )
    return sorted(files, key=lambda path: path.relative_to(source).as_posix())


def _tutorial_fingerprint(source: Path) -> str:
    return tutorial_source_fingerprint(source)


def _tutorial_descriptor(source: Path) -> dict:
    from core.case_fields import literal_dictionary
    try:
        dependencies = chemkin_hashes(source, strict=True)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    control, _ = literal_dictionary(source, "system/controlDict")
    application = control.get(("application",), "unknown")
    start = control.get(("startTime",), "")
    # The initializer copies only the initial directories, never a continuation field.
    restart_time = None
    if control.get(("startFrom",)) == "startTime" and re.fullmatch(
            r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?", start) and float(start) != 0:
        restart_time = start
    source_version = _tutorial_version(source)
    profile_key = (
        DEFAULT_FIRE_PROFILE
        if application == "fireFoam" and detect_firefoam_profile(source) == DEFAULT_FIRE_PROFILE
        else LEGACY_FIRE_PROFILE
        if source_version == "OpenFOAM-v2206" and application == "fireFoam"
        else None
    )
    profile = get_solver(profile_key) if profile_key else None
    runtime = openfoam_identity()
    runtime_version = f"OpenFOAM-{profile.openfoam_version}" if profile else f"OpenFOAM-{runtime['version']}"
    version_match = None if source_version == "unknown" else source_version == runtime_version
    return {
        "case_name": source.name,
        "case_path": str(source),
        "openfoam_version": source_version,
        "runtime_version": runtime_version,
        "runtime_bashrc": profile.bashrc if profile else runtime["bashrc"],
        "solver_profile": profile.key if profile else None,
        "capability_bundle": (
            FM_CHARRING_RACK_BUNDLE if source.resolve() == FM_V2306_TUTORIAL.resolve() else None
        ),
        "runtime_available": profile.available() if profile else Path(runtime["bashrc"]).is_file(),
        "restart_time": restart_time,
        "version_match": version_match,
        "application": application,
        "has_zero": (source / "0").is_dir() or (source / "0.orig").is_dir(),
        "has_blockmesh": (source / "system/blockMeshDict").is_file(),
        "has_snappyhexmesh": (source / "system/snappyHexMeshDict").is_file(),
        "has_polymesh": (source / "constant/polyMesh/points").is_file(),
        "input_files": len(_tutorial_input_files(source)),
        "chemkin_sha256": dependencies,
        "source_fingerprint": _tutorial_fingerprint(source),
    }


def _register_installed_source(source: Path, descriptor: dict) -> dict | None:
    root = _installed_tutorial_root(source)
    if root is None or descriptor.get("version_match") is not True:
        return None
    return register_installed_tutorial_source(
        source,
        root,
        descriptor["source_fingerprint"],
        descriptor["openfoam_version"],
    )


def install_known_tutorial_registry() -> dict:
    registered = []
    errors = []
    runtime_version = f"OpenFOAM-{openfoam_identity()['version']}"
    for root in _installed_tutorial_roots():
        source_version = _tutorial_version(root)
        if source_version != runtime_version:
            errors.append({
                "root": str(root),
                "error": f"Tutorial root {source_version} does not match runtime {runtime_version}",
            })
            continue
        register_installed_tutorial_root(root, source_version)
    for label, path in _KNOWN_TUTORIALS:
        try:
            source = _tutorial_source(str(path))
            descriptor = _tutorial_descriptor(source)
            record = _register_installed_source(source, descriptor)
            if record:
                registered.append({"label": label, **record})
        except (HTTPException, OSError, ValueError) as exc:
            errors.append({"label": label, "error": str(exc)})
    return {"registered": registered, "errors": errors}


@router.get("/tutorial/sources")
def tutorial_sources() -> dict:
    tutorials = []
    for label, path in _KNOWN_TUTORIALS:
        try:
            descriptor = _tutorial_descriptor(_tutorial_source(str(path)))
            descriptor["label"] = label
            tutorials.append(descriptor)
        except HTTPException:
            continue
    return {
        "roots": [str(path) for path in _tutorial_source_roots()],
        "cases_root": str(CASES_ROOT),
        "destination_roots": [str(path) for path in _case_destination_roots()],
        "default_source": str(PITZDAILY_SOURCE) if PITZDAILY_SOURCE.is_dir() else "",
        "tutorials": tutorials,
    }


@router.post("/tutorial/inspect")
def inspect_tutorial_source(req: TutorialSourceRequest) -> dict:
    return _tutorial_descriptor(_tutorial_source(req.source_case_path))


@router.post("/tutorial/initialize")
def initialize_from_tutorial(req: TutorialInitializeRequest) -> dict:
    source = _tutorial_source(req.source_case_path)
    target = _tutorial_target(req.case_name, req.destination_parent)
    if target.exists():
        raise HTTPException(409, f"case already exists: {target.name}")
    descriptor = _tutorial_descriptor(source)
    source_record = _register_installed_source(source, descriptor)
    if source == PITZDAILY_SOURCE.resolve():
        provenance = create_pitzdaily_case(target)
    else:
        staging = target.parent / f".prepfoam-tutorial-{uuid4().hex}"
        try:
            staging.mkdir(parents=True, exist_ok=False)
            for name in ("0", "0.orig", "constant", "system"):
                item = source / name
                if item.is_dir():
                    shutil.copytree(item, staging / name, symlinks=False)
            if descriptor["chemkin_sha256"]:
                (staging / "chemkin").mkdir()
                for relative, data in chemkin_inputs(source).items():
                    with (staging / relative).open("xb") as handle:
                        handle.write(data)
                if (chemkin_hashes(staging) != descriptor["chemkin_sha256"]
                        or _tutorial_fingerprint(staging) != descriptor["source_fingerprint"]):
                    raise HTTPException(409, "Tutorial inputs changed during import. Inspect and retry.")
            metadata = {
                "schema_version": 1,
                "source": "openfoam-official-tutorial" if source_record else "server-tutorial-copy",
                "source_path": str(source),
                "source_fingerprint": descriptor["source_fingerprint"],
                "openfoam_version": descriptor["openfoam_version"],
                "runtime_version_at_import": descriptor["runtime_version"],
                "created_at": datetime.now().isoformat(timespec="seconds"),
                "created_by": "prepfoam-browser",
            }
            if descriptor["chemkin_sha256"]:
                metadata["chemkin_sha256"] = descriptor["chemkin_sha256"]
            if source_record:
                metadata.update({
                    "template_id": source_record["template_id"],
                    "tutorial_root": source_record["tutorial_root"],
                    "mesh_recipe": source_record["mesh_recipe"],
                    "registered_by": "prepfoam-installed-tutorial-registry",
                })
            sidecar = staging / ".prepfoam/tutorial-source.json"
            sidecar.parent.mkdir(parents=True, exist_ok=True)
            sidecar.write_text(json.dumps(metadata, indent=2) + "\n")
            from core.case_guide import write_initial_guide
            write_initial_guide(staging, name=target.name, case_path=str(target))
            staging.replace(target)
            provenance = metadata
            if source_record:
                register_installed_tutorial_case(target, source_record)
        except Exception:
            shutil.rmtree(staging, ignore_errors=True)
            raise
    if source == PITZDAILY_SOURCE.resolve():
        from core.case_guide import write_initial_guide
        write_initial_guide(target)
    return {
        "case_name": target.name,
        "case_path": str(target),
        "source": descriptor,
        "provenance": provenance,
    }


def _practice_source() -> dict:
    lesson = learning_tutorial.LESSON
    source = Path(settings.prepfoam_openfoam_root) / "tutorials" / lesson["source"]["relative_path"]
    descriptor = _tutorial_descriptor(_tutorial_source(str(source)))
    if (descriptor["openfoam_version"] != lesson["source"]["version"]
            or descriptor.get("version_match") is not True
            or descriptor.get("runtime_available") is not True
            or descriptor["application"] != lesson["source"]["application"]):
        raise HTTPException(409, "This practice lesson requires the configured stock v2206 smallPoolFire2D installation and matching runtime.")
    return descriptor


def _available_practice_name() -> str:
    name, suffix = PRACTICE_CASE_NAME, 1
    while os.path.lexists(CASES_ROOT / name):
        suffix += 1
        name = f"{PRACTICE_CASE_NAME}_{suffix}"
    return name


@router.get("/practice")
def list_practice_cases() -> dict:
    # Gallery visibility is not ownership of the Case-local lesson progress.
    candidates = set()
    if CASES_ROOT.is_dir():
        candidates.update(path for path in CASES_ROOT.iterdir()
                          if path.name != "Templates" and not path.name.startswith(".")
                          and not path.is_symlink() and path.is_dir())
    for entry in load_example_case_state()["entries"].values():
        if entry.get("lesson_id") == learning_tutorial.LESSON["id"]:
            if entry.get("case_path"):
                candidates.add(Path(entry["case_path"]))
    rows = {}
    for candidate in candidates:
        if candidate.is_symlink() or "Templates" in candidate.parts:
            continue
        try:
            case = validate_case_path(str(candidate))
            if learning_tutorial.read_progress(case):
                rows[str(case)] = {"case_path": str(case), "case_name": case.name}
        except (HTTPException, OSError):
            continue
    try:
        _practice_source()
        available, issue = True, ""
    except HTTPException as error:
        available, issue = False, str(error.detail)
    return {"cases": sorted(rows.values(), key=lambda row: row["case_name"]),
            "source_available": available, "issue": issue,
            "suggested_case_name": _available_practice_name()}


@router.post("/practice/create")
def create_practice_case(req: PracticeCreateRequest) -> dict:
    target = _tutorial_target(req.case_name, None)
    if os.path.lexists(target):
        raise HTTPException(409, {
            "stage": "practice-name-conflict",
            "message": f"Case name '{target.name}' is already in use. Choose a different name; the existing Case is unchanged.",
            "case_name": target.name,
            "suggested_case_name": _available_practice_name(),
        })
    source = _practice_source()
    created = initialize_from_tutorial(TutorialInitializeRequest(source_case_path=source["case_path"], case_name=req.case_name))
    case = Path(created["case_path"])
    learning_tutorial.initialize_progress(case)
    entry = _case_gallery_entry(case, f"Pool fire 2D practice · {case.name}")
    entry.update(lesson_id=learning_tutorial.LESSON["id"], caption="Hands-on: annotate a roof, add temperature probes, then inspect a short transient.")
    upsert_example_case(entry)
    return created


@router.get("/practice/status")
def practice_status(case_path: str) -> dict:
    return learning_tutorial.lesson_status(validate_case_path(case_path))


@router.post("/practice/advance")
def advance_practice(req: PracticeAdvanceRequest) -> dict:
    return learning_tutorial.advance(validate_case_path(req.case_path), req.expected_step)


def _gallery_static_asset(case: Path) -> str:
    if not case.is_relative_to(CASES_ROOT):
        return ""
    key = example_case_key("case", str(case))
    cover = COVERS_ROOT / f"{key}.png"
    manifest = COVERS_ROOT / f"{key}.json"
    if cover.is_file() and not cover.is_symlink() and manifest.is_file() and not manifest.is_symlink():
        try:
            from core.case_access import revision
            record = json.loads(manifest.read_text())
            if record.get("source_revision") == revision(case) and record.get("case_name") == case.name:
                return f"/case/gallery/cover/{key}?v={record['source_revision'][:12]}"
        except (OSError, ValueError, TypeError, KeyError):
            pass
    for relative in (
        "preview/cover.webp",
        "preview/cover.png",
        "preview/preview_three_quarter.png",
        "postProcessing/report/result.png",
    ):
        if (case / relative).is_file():
            case_relative = case.relative_to(CASES_ROOT).as_posix()
            return f"/results/static/{case_relative}/{relative}"
    return ""


def _control_application(case: Path) -> str:
    control = case / "system/controlDict"
    if not control.is_file():
        return ""
    match = re.search(
        r"(?m)^\s*application\s+([^;]+);",
        control.read_text(errors="replace"),
    )
    return match.group(1).strip() if match else ""


def _gallery_validation_scope(case: Path) -> str:
    channel = case / '.prepfoam/channel-teaching/validation.json'
    if channel.is_file() and channel.stat().st_size < 100_000:
        try:
            report = json.loads(channel.read_text())
            log = case / '.prepfoam/channel-teaching/pimpleFoam.log'
            if report.get('case_name') == case.name and log.is_file() and log.stat().st_size < 1_000_000 and re.search(r'(?m)^End\s*$', log.read_text(errors='replace')):
                return 'Bounded channel startup to 0.04 s; not a general flow validation.'
        except (OSError, ValueError, TypeError):
            pass
    pilot_log = case / 'log.fireFoam.pilot-smoke'
    if pilot_log.is_file() and pilot_log.stat().st_size < 1_000_000:
        content = pilot_log.read_text(errors='replace')
        times = re.findall(r'(?m)^Time =\s*([0-9.eE+-]+)\s*$', content)
        if times and re.search(r'(?m)^End\s*$', content):
            return f'{len(times)}-step startup to {times[-1]} s; not full fire or suppression validation.'
    return 'Source validation scope has not been indexed; inspect the Case before running.'


def _gallery_source_version(case: Path, tutorial_version: str) -> str:
    from core.case_documents import read_bytes
    from core.openfoam_compatibility import version_name
    from core.project_environment import stored

    try:
        imported = json.loads(read_bytes(case, ".prepfoam/import-provenance.json") or "{}")
    except (HTTPException, OSError, ValueError, RecursionError):
        imported = None
    version = imported.get("openfoam_version") if isinstance(imported, dict) else None
    if isinstance(version, str):
        openfoam_com = version_name(version)
        if openfoam_com != "unknown":
            return openfoam_com
        foundation = re.fullmatch(r"(?:OpenFOAM-|(?:OpenFOAM )?Foundation )?v?([1-9][0-9]?(?:\.[0-9]{1,2}){0,2}(?:\.x)?)", version.strip())
        if foundation:
            return foundation[1]
    if tutorial_version and tutorial_version != "unknown":
        return tutorial_version
    try:
        environment = stored(case)
    except (HTTPException, OSError, RecursionError):
        return ""
    return environment["binding"]["version"] if environment else ""


class _MissingLiteralVertices(HTTPException):
    """A dictionary can be listed even when its bounds cannot be read."""


def _case_gallery_entry(case: Path, title: str | None = None) -> dict:
    try:
        metadata = _case_metadata(case)
    except (ValueError, _MissingLiteralVertices):
        # Native tutorial blockMesh dictionaries may use expressions rather than
        # literal vertices; the gallery does not need reconstructed geometry.
        metadata = {}
    workflow = metadata.get("workflow", metadata) if isinstance(metadata, dict) else {}
    solver_config = workflow.get("solverConfig") if isinstance(workflow, dict) else None
    solver_config = solver_config if isinstance(solver_config, dict) else {}
    from core.case_configuration import read_config
    configuration = read_config(case)
    provenance_path = case / ".prepfoam/tutorial-source.json"
    provenance = {}
    if provenance_path.is_file():
        try:
            provenance = json.loads(provenance_path.read_text())
        except (OSError, json.JSONDecodeError):
            pass
    profile_id = str(
        solver_config.get("profile")
        or solver_config.get("solver_profile")
        or (configuration.solver_profile if configuration else "")
        or ""
    )
    profile = get_solver(profile_id) if profile_id else None
    application = str(solver_config.get("application") or _control_application(case) or (profile.application if profile else ""))
    openfoam_version = str(
        _gallery_source_version(case, provenance.get("openfoam_version", ""))
        or solver_config.get("openfoam_version")
        or (profile.openfoam_version if profile else "")
        or "unknown"
    )
    tutorial_derived = bool(provenance)
    return {
        "name": title or case.name,
        "caption": (
            "Registered editable copy derived from an OpenFOAM Tutorial."
            if tutorial_derived
            else "User-registered internal OpenFOAM Case."
        ),
        "thumbnail_url": _gallery_static_asset(case),
        "cover_animation_url": "",
        "params": {},
        "kind": "user_case",
        "example_prompt": "",
        "solver": application,
        "category": str(solver_config.get("simulation_type") or "Internal Case"),
        "case_path": str(case),
        "report_url": "",
        "result_url": "",
        "source_type": "case",
        "badge_label": "Tutorial" if tutorial_derived else "Case",
        "tutorial_derived": tutorial_derived,
        "openfoam_version": openfoam_version,
        "runtime_version": "",
        "version_match": None,
        "foam_distribution": "FM FireFOAM" if profile_id.startswith("fm-") else "OpenFOAM",
        "source_validation_scope": _gallery_validation_scope(case),
    }


def _tutorial_gallery_entry(source: Path, title: str | None = None) -> dict:
    descriptor = _tutorial_descriptor(source)
    profile_id = str(descriptor.get("solver_profile") or "")
    return {
        "name": title or descriptor["case_name"],
        "caption": "Registered server Tutorial source; opening it creates an editable Case copy.",
        "thumbnail_url": _gallery_static_asset(source),
        "cover_animation_url": "",
        "params": {},
        "kind": "user_tutorial",
        "example_prompt": "",
        "solver": descriptor["application"],
        "category": "Tutorial",
        "case_path": str(source),
        "report_url": "",
        "result_url": "",
        "source_type": "tutorial",
        "badge_label": "Tutorial",
        "openfoam_version": descriptor["openfoam_version"],
        "runtime_version": descriptor["runtime_version"],
        "version_match": descriptor["version_match"],
        "foam_distribution": "FM FireFOAM" if profile_id.startswith("fm-") else "OpenFOAM",
    }


@router.get("/gallery")
def gallery_state() -> dict:
    state = load_example_case_state()
    entries = []
    for entry in state['entries'].values():
        current = dict(entry)
        if current.get('source_type') == 'case':
            try:
                source = validate_case_path(current['case_path'])
                details = _case_gallery_entry(source)
                current.update(solver=details['solver'], openfoam_version=details['openfoam_version'],
                    foam_distribution=details['foam_distribution'], source_validation_scope=details['source_validation_scope'],
                    thumbnail_url=details['thumbnail_url'])
            except (HTTPException, OSError, ValueError, KeyError):
                current['source_validation_scope'] = 'Source unavailable; do not create a copy.'
        entries.append(current)
    return {
        "user_entries": entries,
        "favorites": state["favorites"],
        "hidden_builtin": state["hidden_builtin"],
    }


@router.get("/gallery/cover/{entry_key}")
def gallery_cover(entry_key: str):
    if not re.fullmatch(r"user_case_[0-9a-f]{16}", entry_key):
        raise HTTPException(404, "Gallery cover not found")
    entry = load_example_case_state()["entries"].get(entry_key)
    if not entry or entry.get("source_type") != "case":
        raise HTTPException(404, "Gallery cover not found")
    try:
        source = validate_case_path(entry["case_path"])
    except (HTTPException, KeyError):
        raise HTTPException(404, "Gallery cover not found") from None
    expected = _gallery_static_asset(source).split("?", 1)[0]
    if expected != f"/case/gallery/cover/{entry_key}":
        raise HTTPException(404, "Gallery cover is no longer current")
    return FileResponse(COVERS_ROOT / f"{entry_key}.png", media_type="image/png",
                        headers={"Cache-Control": "no-cache"})


@router.post("/gallery")
def add_gallery_entry(req: GalleryAddRequest) -> dict:
    if req.source_type == "tutorial":
        source = _tutorial_source(req.source_path)
        entry = _tutorial_gallery_entry(source, req.title)
    else:
        source = validate_case_path(req.source_path)
        entry = _case_gallery_entry(source, req.title)
    saved = upsert_example_case(entry)
    if req.favorite:
        set_example_case_favorite(saved["key"], True)
        saved["favorite"] = True
    return {"entry": saved}


@router.patch("/gallery/{entry_key}/favorite")
def favorite_gallery_entry(entry_key: str, req: GalleryFavoriteRequest) -> dict:
    result = set_example_case_favorite(entry_key, req.favorite, builtin=False)
    if not result["found"]:
        raise HTTPException(404, "Example Cases entry not found")
    return result


@router.post("/gallery/favorite")
def favorite_gallery_entry_by_reference(req: GalleryReferenceRequest) -> dict:
    result = set_example_case_favorite(
        req.resolved_key(),
        req.favorite,
        builtin=req.builtin,
    )
    if not result["found"]:
        raise HTTPException(404, "Example Cases entry not found")
    return result


@router.delete("/gallery/{entry_key}")
def delete_gallery_entry(entry_key: str, builtin: bool = False) -> dict:
    result = remove_example_case(entry_key, builtin=builtin)
    if not result["found"]:
        raise HTTPException(404, "Example Cases entry not found")
    return result


@router.post("/gallery/remove")
def delete_gallery_entry_by_reference(req: GalleryReferenceRequest) -> dict:
    result = remove_example_case(req.resolved_key(), builtin=req.builtin)
    if not result["found"]:
        raise HTTPException(404, "Example Cases entry not found")
    return result


@router.post("/gallery/{entry_key}/restore")
def restore_gallery_entry(entry_key: str) -> dict:
    return restore_builtin_example_case(entry_key)


def _case_tree_node(path: Path, case: Path, depth: int, budget: list[int]) -> dict:
    relative = path.relative_to(case).as_posix() if path != case else "."
    node = {
        "name": case.name if path == case else path.name,
        "relative_path": relative,
        "type": "directory" if path.is_dir() else "file",
    }
    if path.is_symlink():
        node["type"] = "symlink"
        return node
    if path.is_file():
        try:
            node["size_bytes"] = path.stat().st_size
        except OSError:
            node["size_bytes"] = None
        return node
    if depth <= 0 or budget[0] <= 0:
        node["truncated"] = True
        return node
    try:
        children = sorted(path.iterdir(), key=lambda child: (not child.is_dir(), child.name.lower()))
    except OSError as exc:
        node["warning"] = str(exc)
        return node
    rows = []
    for child in children:
        if budget[0] <= 0:
            node["truncated"] = True
            break
        budget[0] -= 1
        rows.append(_case_tree_node(child, case, depth - 1, budget))
    node["children"] = rows
    return node


@router.post("/tree")
def case_tree(req: CaseTreeRequest) -> dict:
    case = _validate_case(req.case_path)
    budget = [req.max_entries]
    tree = _case_tree_node(case, case, req.max_depth, budget)
    return {
        "case_name": case.name,
        "case_path": str(case),
        "tree": tree,
        "max_depth": req.max_depth,
        "entries_returned": req.max_entries - budget[0],
        "truncated": budget[0] == 0,
    }


def _bundle_files(case: Path, include_vtk: bool, include_time_dirs: bool) -> list[Path]:
    from core.native_geometry_preview import PREVIEW_ROOT
    files = []
    for path in sorted(case.rglob("*")):
        if path.is_dir():
            continue
        rel = path.relative_to(case)
        if rel.is_relative_to(PREVIEW_ROOT) or rel.parts[0].startswith(".prepfoam-vtk-"):
            continue
        if rel.is_relative_to("postProcessing/resultPreview"):
            if any(part.startswith(".prepfoam-preview-") for part in rel.parts):
                continue
            if path.name in {"internal_surface.vtp", "internal_surface_v2.vtp"}:
                # Extraction resets mtimes. Do not make an obsolete surface
                # appear current by writing it after the new volume.
                native = case / "VTK" / path.parent.name / "internal.vtu"
                if (not include_vtk or not native.is_file() or native.is_symlink()
                        or path.is_symlink() or path.stat().st_mtime_ns < native.stat().st_mtime_ns):
                    continue
                if path.name == "internal_surface.vtp" and path.with_name("internal_surface_v2.vtp").exists():
                    continue
        if any(part in SKIP_DIRS or re.fullmatch(r"processor\d+", part) for part in rel.parts):
            continue
        if path.suffix in SKIP_EXTS:
            continue
        if not include_vtk and rel.parts and rel.parts[0].startswith("VTK"):
            continue
        if not include_time_dirs and _is_result_time_dir(rel.parts[0]):
            continue
        files.append(path)
    return files


def _write_prepfoam_bundle(case: Path, req: ExportRequest, target) -> tuple[int, int]:
    # Coordinate with the converter for the full enumeration and ZIP write.
    # Readers may run together. Never package a mixture of old and new files.
    import fcntl

    fd = os.open(case, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            raise HTTPException(409, "VTK export in progress. Save the archive after it finishes.")
        if not os.path.samestat(os.fstat(fd), case.lstat()):
            raise HTTPException(409, "Case changed during archive preparation. Reopen and retry.")
        return _write_locked_bundle(case, req, target)
    finally:
        os.close(fd)


def _write_locked_bundle(case: Path, req: ExportRequest, target) -> tuple[int, int]:
    from core.result_runs import archived_vtk_name

    files = _bundle_files(case, req.include_vtk, req.include_time_dirs)
    total_bytes = sum(path.stat().st_size for path in files)
    metadata = {
        "schema_version": BUNDLE_SCHEMA,
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "case_name": case.name,
        "workflow": req.workflow,
        "options": {
            "include_vtk": req.include_vtk,
            "include_time_dirs": req.include_time_dirs,
        },
        "files_included": len(files),
        "raw_bytes": total_bytes,
    }
    if req.include_vtk and (original := archived_vtk_name(case)) and original != case.name:
        # A fresh export in the renamed Case supersedes the series it imported.
        # Never carry a stale prefix into the next archive, even for another region.
        if not any(
            path.name == f"{case.name}.vtm.series"
            and path.relative_to(case).parts[0].startswith("VTK")
            for path in files
        ):
            metadata["vtk_series_name"] = original
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        zf.writestr("metadata.json", json.dumps(metadata, indent=2))
        for path in files:
            rel = path.relative_to(case)
            zf.write(path, "case/" + rel.as_posix())
    return len(files), total_bytes


@router.post("/export")
def export_case(req: ExportRequest):
    case = _validate_case(req.case_path)

    buf = io.BytesIO()
    n_files, total_bytes = _write_prepfoam_bundle(case, req, buf)
    buf.seek(0)
    headers = {
        "Content-Disposition": f'attachment; filename="{case.name}{BUNDLE_SUFFIX}"',
        "X-prepFoam-Files": str(n_files),
        "X-prepFoam-RawBytes": str(total_bytes),
    }
    return StreamingResponse(buf, media_type="application/zip", headers=headers)


class ServerSaveResponse(BaseModel):
    case_name: str
    archive_name: str
    archive_path: str
    files_included: int
    raw_bytes: int
    archive_bytes: int


@router.post("/save_server", response_model=ServerSaveResponse)
def save_case_on_server(req: ExportRequest) -> ServerSaveResponse:
    case = _validate_case(req.case_path)
    EXPORTS_ROOT.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    suffix = "" if req.include_time_dirs else "_setup"
    archive = EXPORTS_ROOT / f"{case.name}{suffix}_{timestamp}{BUNDLE_SUFFIX}"
    if archive.exists():
        archive = EXPORTS_ROOT / f"{case.name}{suffix}_{timestamp}_{uuid4().hex[:8]}{BUNDLE_SUFFIX}"
    n_files, raw_bytes = _write_prepfoam_bundle(case, req, archive)
    return ServerSaveResponse(
        case_name=case.name,
        archive_name=archive.name,
        archive_path=str(archive),
        files_included=n_files,
        raw_bytes=raw_bytes,
        archive_bytes=archive.stat().st_size,
    )


class OpenFolderRequest(BaseModel):
    case_path: str = Field(..., description="Absolute path to an existing case directory")
    workflow: dict = Field(default_factory=dict)


class OpenFolderResponse(BaseModel):
    case_name: str
    case_path: str
    opened: bool
    editor: str
    mode: Literal["vscode_remote_ssh", "vscode_local", "unavailable"]
    message: str


def _process_start_ticks(process: Path) -> int:
    try:
        return int((process / "stat").read_text().split()[21])
    except (OSError, IndexError, ValueError):
        return 0


def _unix_socket_paths() -> dict[str, str]:
    rows: dict[str, str] = {}
    try:
        lines = Path("/proc/net/unix").read_text().splitlines()[1:]
    except OSError:
        return rows
    for line in lines:
        parts = line.split()
        if len(parts) >= 8:
            rows[parts[6]] = parts[7]
    return rows


def _process_vscode_sockets(process: Path, socket_paths: dict[str, str]) -> list[Path]:
    inodes = set()
    try:
        descriptors = list((process / "fd").iterdir())
    except OSError:
        return []
    for descriptor in descriptors:
        try:
            target = os.readlink(descriptor)
        except OSError:
            continue
        match = re.fullmatch(r"socket:\[(\d+)]", target)
        if match:
            inodes.add(match.group(1))
    paths = [
        Path(socket_paths[inode])
        for inode in inodes
        if inode in socket_paths
        and Path(socket_paths[inode]).name.startswith("vscode-ipc-")
    ]
    return sorted(paths, key=lambda path: path.stat().st_mtime_ns, reverse=True)


def _active_remote_vscode() -> tuple[Path, Path] | None:
    sessions = []
    socket_paths = _unix_socket_paths()
    for process in Path("/proc").iterdir():
        if not process.name.isdigit():
            continue
        try:
            command = (process / "cmdline").read_bytes().split(b"\0")
        except OSError:
            continue
        scripts = [
            Path(token.decode(errors="replace"))
            for token in command
            if token.endswith(b"/server/out/server-main.js")
        ]
        if not scripts:
            continue
        server = scripts[0].parent.parent
        executable = server / "bin" / "remote-cli" / "code"
        sockets = _process_vscode_sockets(process, socket_paths)
        if executable.is_file() and sockets:
            sessions.append((_process_start_ticks(process), executable, sockets[0]))
    if not sessions:
        return None
    _, executable, socket = max(sessions, key=lambda row: row[0])
    return executable, socket


def _reap_vscode_cli(process: subprocess.Popen) -> None:
    try:
        process.wait(timeout=15)
        return
    except subprocess.TimeoutExpired:
        process.terminate()
    try:
        process.wait(timeout=2)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


def _request_vscode_folder(command: list[str], environment: dict[str, str]) -> None:
    process = subprocess.Popen(
        command,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env=environment,
        close_fds=True,
        start_new_session=True,
    )
    threading.Thread(
        target=_reap_vscode_cli,
        args=(process,),
        daemon=True,
        name=f"prepfoam-vscode-open-{process.pid}",
    ).start()


@router.post("/open_folder", response_model=OpenFolderResponse)
def open_case_folder(req: OpenFolderRequest) -> OpenFolderResponse:
    case = _validate_case(req.case_path)
    if req.workflow:
        metadata = _case_metadata(case)
        metadata["case_name"] = case.name
        metadata["schema_version"] = BUNDLE_SCHEMA
        metadata["workflow"] = req.workflow
        _write_json_atomic(case / METADATA_SIDECAR, metadata)

    environment = os.environ.copy()
    remote_ssh = bool(environment.get("SSH_CONNECTION") or environment.get("SSH_CLIENT"))
    remote = _active_remote_vscode() if remote_ssh else None
    if remote_ssh and remote is None:
        return OpenFolderResponse(
            case_name=case.name,
            case_path=str(case),
            opened=False,
            editor="",
            mode="unavailable",
            message=(
                "Remote-SSH was detected, but no active VS Code Server session "
                "could be reached; use the returned server path."
            ),
        )
    if remote is not None:
        executable, socket = remote
        environment["VSCODE_IPC_HOOK_CLI"] = str(socket)
        mode = "vscode_remote_ssh"
        command = [str(executable), "--new-window", str(case)]
    else:
        executable = shutil.which("code")
        if not executable:
            return OpenFolderResponse(
                case_name=case.name,
                case_path=str(case),
                opened=False,
                editor="",
                mode="unavailable",
                message="VS Code CLI is unavailable; use the returned server path.",
            )
        mode = "vscode_local"
        command = [executable, "--new-window", str(case)]
    try:
        _request_vscode_folder(command, environment)
    except OSError as exc:
        return OpenFolderResponse(
            case_name=case.name,
            case_path=str(case),
            opened=False,
            editor=str(executable),
            mode=mode,
            message=f"VS Code could not be reached: {exc}",
        )
    return OpenFolderResponse(
        case_name=case.name,
        case_path=str(case),
        opened=True,
        editor=str(executable),
        mode=mode,
        message=(
            "Opening requested in a new VS Code Remote-SSH window."
            if mode == "vscode_remote_ssh"
            else "Opening requested in a new local VS Code window."
        ),
    )


class ImportResponse(BaseModel):
    case_name: str
    case_path: str
    metadata: dict
    workflow_patch: dict
    files_extracted: int
    schema_version: str
    source_schema_version: str
    compatibility: str


@contextmanager
def _import_destination(target: Path, overwrite: bool):
    """Share the directory lock with bundle readers and VTK writers."""
    import fcntl
    if not overwrite or not target.exists():
        yield None
        return
    try:
        fd = os.open(target, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError as exc:
        raise HTTPException(409, "The destination is not a local Case directory.") from exc
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise HTTPException(409, "Case is busy. Wait for the active save or export and retry.") from exc
        original = os.fstat(fd)
        if not os.path.samestat(original, target.lstat()):
            raise HTTPException(409, "Case changed before import. Refresh and retry.")
        yield original
    finally:
        os.close(fd)


def _import_paths(value, staged: Path, target: Path):
    """Relocate derived paths without re-running hydration on a published Case."""
    if isinstance(value, str):
        return value.replace(str(staged), str(target)).replace(
            f"/results/static/{staged.relative_to(CASES_ROOT).as_posix()}/",
            f"/results/static/{target.name}/",
        )
    if isinstance(value, list):
        return [_import_paths(item, staged, target) for item in value]
    if isinstance(value, dict):
        return {k: _import_paths(v, staged, target) for k, v in value.items()}
    return value


@router.post("/import", response_model=ImportResponse)
async def import_case(
    file: UploadFile = File(..., description="A .viscfd.zip bundle"),
    rename_to: Optional[str] = Form(None, description="Optional new case name"),
    overwrite: bool = Form(False, description="If true, replace an existing case with the same name"),
) -> ImportResponse:
    data = await file.read()
    if not data:
        raise HTTPException(400, "empty upload")

    try:
        zf = zipfile.ZipFile(io.BytesIO(data), "r")
    except zipfile.BadZipFile:
        raise HTTPException(400, "not a valid zip bundle")

    try:
        metadata_raw = zf.read("metadata.json")
    except KeyError:
        raise HTTPException(400, "metadata.json missing — not a prepFoam bundle")
    metadata = json.loads(metadata_raw.decode("utf-8"))
    metadata, source_schema, compatibility = _migrate_metadata(metadata)

    base_name = rename_to or metadata.get("case_name") or "imported_case"
    base_name = _sanitize_case_name(base_name)
    if base_name in {".", ".."}:
        raise HTTPException(400, "Invalid Case name.")
    target = CASES_ROOT / base_name
    if target.exists() and not overwrite:
        target = _next_free_name(CASES_ROOT, base_name)

    from core.case_access import case_lock, check_idle
    from core.geometry_mesh import rename
    from core.project_diagrams import initialize as initialize_diagrams
    from core.native_preview_jobs import request_native_preview

    CASES_ROOT.mkdir(parents=True, exist_ok=True)
    with zf, _import_destination(target, overwrite) as original, tempfile.TemporaryDirectory(
        prefix=".case-import-", dir=CASES_ROOT, ignore_cleanup_errors=True
    ) as temporary:
        # Keep the final basename: OpenFOAM series and some profiles depend on it.
        staged = Path(temporary) / target.name
        staged.mkdir()
        n = 0
        for name in zf.namelist():
            if not name.startswith("case/") or name.endswith("/"):
                continue
            rel = Path(name[len("case/"):])
            if rel.is_absolute() or ".." in rel.parts:
                continue
            dst = staged / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(zf.read(name))
            n += 1

        workflow = _build_workflow_patch(staged, metadata, adopt_tutorial=False)
        if metadata.get("case_name") != target.name:
            metadata.setdefault("vtk_series_name", metadata.get("case_name"))
        metadata = _import_paths(metadata, staged, target)
        _write_json_atomic(staged / METADATA_SIDECAR, metadata)
        initialize_diagrams(staged)
        response = ImportResponse(
            case_name=target.name, case_path=str(target), metadata=metadata,
            workflow_patch=_import_paths(workflow, staged, target), files_extracted=n,
            schema_version=BUNDLE_SCHEMA, source_schema_version=source_schema,
            compatibility=compatibility,
        )
        with case_lock(target):
            if original:
                if not target.exists() or not os.path.samestat(original, target.lstat()):
                    raise HTTPException(409, "Case changed during import. Refresh and retry.")
                check_idle(target)
            try:
                # Exchange keeps the old tree in our temporary directory until cleanup.
                rename(staged, target, 2 if original else 1)
            except FileExistsError as exc:
                raise HTTPException(409, "Case already exists. Refresh and retry.") from exc
            except (ValueError, OSError) as exc:
                raise HTTPException(500, "Cannot publish the imported Case atomically.") from exc

    request_native_preview(target)
    return response


# --- load (from server-side path) ------------------------------------------

class LoadRequest(BaseModel):
    case_path: str = Field(..., description="Absolute path to an existing case directory")


def _case_metadata(case: Path) -> dict:
    sidecar = case / METADATA_SIDECAR
    if sidecar.is_file():
        try:
            metadata = _migrate_metadata(json.loads(sidecar.read_text()))[0]
            return _portable_case_asset_urls(case, metadata)
        except (OSError, json.JSONDecodeError, HTTPException):
            pass
    return _reconstruct_metadata(case)


def _portable_case_asset_urls(case: Path, value):
    if not case.is_relative_to(CASES_ROOT):
        return value
    case_prefix = f"/results/static/{case.relative_to(CASES_ROOT).as_posix()}/"
    if isinstance(value, str):
        if value.startswith("/api/results/workspace-static/"):
            return f"/api{case_prefix}{value.removeprefix('/api/results/workspace-static/')}"
        if value.startswith("/results/workspace-static/"):
            return f"{case_prefix}{value.removeprefix('/results/workspace-static/')}"
        return value
    if isinstance(value, list):
        return [_portable_case_asset_urls(case, item) for item in value]
    if isinstance(value, dict):
        return {
            key: _portable_case_asset_urls(case, item)
            for key, item in value.items()
        }
    return value


def _persist_portable_case_asset_urls(case: Path, metadata: dict) -> bool:
    portable = _portable_case_asset_urls(case, metadata)
    if portable == metadata:
        return False
    _write_json_atomic(case / METADATA_SIDECAR, portable)
    metadata.clear()
    metadata.update(portable)
    return True


class CopilotHistoryRequest(BaseModel):
    case_path: str = Field(..., description="Absolute path to an existing case directory")
    messages: list[dict] = Field(default_factory=list, max_length=240)


class WorkflowCheckpointRequest(BaseModel):
    case_path: str
    workflow: dict
    label: str = Field("workflow edit", max_length=160)
    expected_revision: str | None = None


class BenchmarkSeedImportRequest(BaseModel):
    case_path: str
    benchmark_id: str = Field(..., pattern=r"^[a-z0-9_]+$")
    selections: BenchmarkSeedSelections = Field(default_factory=BenchmarkSeedSelections)
    patch_overrides: dict[str, str] = Field(default_factory=dict)
    apply: bool = False


def _read_revisions(case: Path) -> dict:
    path = case / REVISION_HISTORY
    if not path.is_file():
        return {"schema_version": 1, "case_name": case.name, "revisions": []}
    try:
        payload = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        raise HTTPException(500, f"invalid workflow revision history: {path}") from exc
    payload.setdefault("revisions", [])
    return payload


def _write_json_atomic(path: Path, payload: dict) -> None:
    temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    try:
        temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


@router.post("/checkpoint")
def checkpoint_workflow(req: WorkflowCheckpointRequest) -> dict:
    from core.case_access import case_lock, check_revision, revision
    case = _validate_case(req.case_path)
    with case_lock(case):
        if req.expected_revision is not None:
            check_revision(case, req.expected_revision)
        from core.case_configuration import CONFIG_FILE
        if (case / CONFIG_FILE).is_file():
            if req.label == 'case loaded':
                return {'case_path': str(case), 'changed': False, 'saved_revision': revision(case)}
            raise HTTPException(409, {'code': 'configuration_editor_required',
                'message': 'Use Engineering draft or the workspace configuration tool for this versioned Case, not a legacy workflow checkpoint.'})
        from core.input_changes import record_write
        with record_write(case, "workbench", paths={METADATA_SIDECAR}):
            response = _checkpoint_workflow(req, case)
        return {**response, "saved_revision": revision(case)}


def _checkpoint_workflow(req: WorkflowCheckpointRequest, case: Path) -> dict:
    workflow = _portable_case_asset_urls(case, req.workflow)
    canonical = json.dumps(workflow, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    digest = hashlib.sha256(canonical.encode()).hexdigest()
    history = _read_revisions(case)
    revisions = history["revisions"]
    changed = not revisions or revisions[-1].get("digest") != digest
    if changed:
        revisions.append({
            "id": uuid4().hex,
            "created_at": datetime.now().isoformat(timespec="seconds"),
            "label": req.label,
            "digest": digest,
            "workflow": workflow,
        })
        del revisions[:-60]
        history["case_name"] = case.name
        _write_json_atomic(case / REVISION_HISTORY, history)

    metadata = _case_metadata(case)
    metadata["case_name"] = case.name
    metadata["schema_version"] = BUNDLE_SCHEMA
    metadata["workflow"] = workflow
    _write_json_atomic(case / METADATA_SIDECAR, metadata)
    get_case_context_service().ensure(case, origin="workbench")
    return {
        "case_path": str(case),
        "revision_id": revisions[-1]["id"],
        "revision_count": len(revisions),
        "changed": changed,
    }


@router.get("/benchmark-seeds")
def list_benchmark_seeds() -> dict:
    return {
        "schema_version": 1,
        "seeds": available_benchmark_seeds(PROJECT_ROOT / "database"),
    }


@router.post("/benchmark-seed/import")
def import_case_benchmark_seed(req: BenchmarkSeedImportRequest) -> dict:
    case = _validate_case(req.case_path)
    try:
        result = import_benchmark_seed(
            case=case,
            database_root=PROJECT_ROOT / "database",
            benchmark_id=req.benchmark_id,
            selections=req.selections,
            patch_overrides=req.patch_overrides,
        )
    except (ValueError, KeyError, json.JSONDecodeError) as exc:
        raise HTTPException(422, str(exc)) from exc
    payload = result.model_dump(mode="json")
    if not req.apply:
        return {**payload, "applied": False}

    metadata = _case_metadata(case)
    workflow = dict(metadata.get("workflow") or {})
    workflow.update(result.workflow_patch)
    metadata["schema_version"] = BUNDLE_SCHEMA
    metadata["case_name"] = case.name
    metadata["workflow"] = workflow
    _write_json_atomic(case / METADATA_SIDECAR, metadata)

    artifact_dir = case / ".prepfoam" / "benchmark"
    artifact_dir.mkdir(parents=True, exist_ok=True)
    source_seed = Path(result.seed_path)
    (artifact_dir / "seed.json").write_bytes(source_seed.read_bytes())
    _write_json_atomic(artifact_dir / "import.json", payload)
    _write_json_atomic(case / ".prepfoam_sources.json", {
        "schema_version": 1,
        "sources": result.workflow_patch.get("sources", []),
    })
    return {
        **payload,
        "applied": True,
        "workflow_patch": _build_workflow_patch(case, metadata),
        "artifact_dir": str(artifact_dir),
    }


@router.get("/revisions")
def list_workflow_revisions(case_path: str) -> dict:
    case = _validate_case(case_path)
    revisions = _read_revisions(case)["revisions"]
    return {
        "case_path": str(case),
        "revisions": [
            {key: row.get(key) for key in ("id", "created_at", "label", "digest")}
            for row in reversed(revisions)
        ],
    }


@router.post("/restore_revision")
def restore_workflow_revision(case_path: str, revision_id: str) -> dict:
    case = _validate_case(case_path)
    revisions = _read_revisions(case)["revisions"]
    revision = next((row for row in revisions if row.get("id") == revision_id), None)
    if revision is None:
        raise HTTPException(404, f"workflow revision not found: {revision_id}")
    metadata = _case_metadata(case)
    metadata["case_name"] = case.name
    metadata["schema_version"] = BUNDLE_SCHEMA
    metadata["workflow"] = revision["workflow"]
    _write_json_atomic(case / METADATA_SIDECAR, metadata)
    return {
        "case_path": str(case),
        "revision_id": revision_id,
        "workflow_patch": _build_workflow_patch(case, metadata),
        "scope": "workflow settings only; OpenSCAD and OpenFOAM source files are not rewritten",
    }


def _clean_copilot_messages(messages: list[dict]) -> list[dict]:
    cleaned = []
    total_chars = 0
    for raw in messages[-240:]:
        role = str(raw.get("role") or "")
        content = str(raw.get("content") or "").strip()
        if role not in {"user", "agent", "assistant"} or not content:
            continue
        total_chars += len(content)
        if total_chars > 2_000_000:
            raise HTTPException(413, "Co-Pilot history exceeds 2,000,000 characters")
        message = {"role": role, "content": content}
        source = str(raw.get("source") or "").strip()
        if source:
            message["source"] = source[:80]
        if raw.get("startedAt") is not None:
            message["startedAt"] = int(raw["startedAt"])
            message["elapsedMs"] = max(0, int(raw.get("elapsedMs") or 0))
            message["turnActive"] = False
            message["phase"] = ""
        suggestions = raw.get("annotationSuggestions")
        if isinstance(suggestions, dict):
            encoded = json.dumps(suggestions, ensure_ascii=False)
            if len(encoded) > 100_000:
                raise HTTPException(413, "One annotation suggestion exceeds 100,000 characters")
            total_chars += len(encoded)
            if total_chars > 2_000_000:
                raise HTTPException(413, "Co-Pilot history exceeds 2,000,000 characters")
            message["annotationSuggestions"] = suggestions
            message["annotationApplied"] = bool(raw.get("annotationApplied", False))
            message["annotationModel"] = str(raw.get("annotationModel") or "")[:160]
            annotation_error = str(raw.get("annotationError") or "").strip()
            if annotation_error:
                message["annotationError"] = annotation_error[:2000]
        cleaned.append(message)
    return cleaned


@router.get("/copilot_history")
def read_copilot_history(case_path: str) -> dict:
    case = _validate_case(case_path)
    path = case / COPILOT_HISTORY
    if not path.is_file():
        return {"case_path": str(case), "messages": []}
    try:
        payload = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        raise HTTPException(500, f"invalid Co-Pilot history: {path}")
    return {
        "case_path": str(case),
        "messages": _clean_copilot_messages(payload.get("messages", [])),
    }


@router.put("/copilot_history")
def write_copilot_history(req: CopilotHistoryRequest) -> dict:
    case = _validate_case(req.case_path)
    messages = _clean_copilot_messages(req.messages)
    path = case / COPILOT_HISTORY
    temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    try:
        temporary.write_text(json.dumps({
            "schema_version": 1,
            "case_name": case.name,
            "updated_at": datetime.now().isoformat(timespec="seconds"),
            "messages": messages,
        }, ensure_ascii=False, indent=2) + "\n")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
    return {"case_path": str(case), "message_count": len(messages)}


class LoadResponse(BaseModel):
    case_name: str
    case_path: str
    has_results: bool
    n_time_dirs: int
    n_vtk_snapshots: int
    bytes_on_disk: int
    workflow_patch: dict
    metadata_source: str  # 'sidecar' | 'reconstructed'
    schema_version: str
    source_schema_version: str
    compatibility: str


def _regional_mesh_cells(case: Path) -> int | None:
    """Return None for an incomplete mesh and 0 for an unknown total."""
    if not (case / "constant/regionProperties").is_file():
        return None
    import gzip
    import zlib
    from core.case_fields import native_regions
    from core.native_geometry_preview import native_mesh_files

    try:
        regions = native_regions(case)
    except (HTTPException, OSError):
        # An unreadable or oversized region list should not prevent opening the Case.
        return None
    if not regions or any(row["source"] != "constant/regionProperties" for row in regions):
        return None
    owners = []
    for region in regions:
        paths = native_mesh_files(case, region=region['name'])
        if not paths:
            return None
        owners.append(next(path for path in paths if path.stem == 'owner'))
    # A reconstructed or saved total may reflect only the first checkMesh region.
    total = 0
    for owner in owners:
        try:
            with (gzip.open if owner.suffix == ".gz" else open)(owner, "rb") as stream:
                match = re.search(rb"\bnCells\s*:\s*(\d{1,18})\b", stream.read(8192))
        except (OSError, EOFError, zlib.error):
            return 0
        if not match:
            return 0
        total += int(match[1])
    return total


@router.post("/load", response_model=LoadResponse)
def load_case(req: LoadRequest) -> LoadResponse:
    """Hydrate workflow state from a case that already exists on disk."""
    case = _validate_case(req.case_path)
    scad_path = case / "freeform.scad"
    if scad_path.is_file():
        try:
            module_names = re.findall(
                r"^\s*module\s+([A-Za-z_]\w*)\s*\(",
                scad_path.read_text(),
                re.MULTILINE,
            )
        except OSError:
            module_names = []
        migrate_legacy_geometry_artifacts(case, module_names)
    sidecar = case / METADATA_SIDECAR
    metadata: dict
    source: str

    if sidecar.exists():
        try:
            metadata = json.loads(sidecar.read_text())
            metadata, source_schema, compatibility = _migrate_metadata(metadata)
            source = "sidecar"
        except HTTPException:
            raise
        except Exception:
            metadata, source = _reconstruct_metadata(case), "reconstructed"
            source_schema, compatibility = BUNDLE_SCHEMA, "reconstructed"
    else:
        metadata, source = _reconstruct_metadata(case), "reconstructed"
        source_schema, compatibility = BUNDLE_SCHEMA, "reconstructed"

    if source == "sidecar":
        _persist_portable_case_asset_urls(case, metadata)
    workflow_patch = _build_workflow_patch(case, metadata)
    if source == "sidecar":
        _persist_reconciled_geometry(case, metadata, workflow_patch)

    # On-disk fingerprint
    time_dirs = [d for d in case.iterdir() if d.is_dir() and _is_time_dir(d.name)]
    n_vtk = _vtk_snapshot_count(case)
    bytes_on_disk = _du_bytes(case) or 0
    has_results = any(float(directory.name) > 0 for directory in time_dirs)
    initial_root = case / "0" if (case / "0").is_dir() else case / "0.orig"
    initial_fields = sorted(
        path.name
        for path in initial_root.iterdir()
        if path.is_file() and not path.name.startswith(".")
    ) if initial_root.is_dir() else []
    geometry = workflow_patch.get("geometry") or {}
    from core.fm_mesh_publish import publication_status
    from core.fm_native_inputs import native_trial_status
    from core.channel_verification import teaching
    mesh_publication = publication_status(case)
    native_status = native_trial_status(case, workflow_patch.get("configurationDraft"))
    studio_params = geometry.get("params") or {}
    studio_active = studio_params.get("source") == "geometry-studio"
    if studio_params.get("source") in {"native-mesh", "imported-polyMesh", "native-blockMesh"}:
        from core.native_geometry_preview import preview_path
        from core.native_preview_jobs import request_native_preview
        request_native_preview(case)
        try:
            target = preview_path(case)
            studio_params["mesh_fingerprint"] = target.stem.removeprefix("surface-") if target else ""
        except OSError:
            studio_params["mesh_fingerprint"] = ""
    if not studio_active and mesh_publication["status"] == "current" and isinstance(geometry.get("params"), dict):
        geometry["params"]["mesh_pending"] = False
    mesh_boundary = case / "constant" / "polyMesh" / "boundary"
    if mesh_boundary.is_file() and all((mesh_boundary.parent / name).is_file() for name in ("points", "faces", "owner")):
        from core.case_check import _patch_catalog
        actual_patches = _patch_catalog(case)
    else:
        actual_patches = []
    from core.case_check import _field_catalog
    field_root = '0' if (case / '0').is_dir() else '0.orig'
    field_catalog = _field_catalog(case, actual_patches) if actual_patches else []
    native_boundary_conditions = {
        patch['name']: {
            field['name']: {'type': field['boundary_types'][patch['name']], 'source': f"{field_root}/{field['name']}"}
            for field in field_catalog if patch['name'] in field['boundary_types']
        }
        for patch in actual_patches
    }
    managed_mesh = (geometry.get("params") or {}).get("managed_mesh") or {}
    has_mesh = (case / "mesh.msh").is_file() or (case / "constant/polyMesh/points").is_file()
    regional_mesh_only = False
    if not has_mesh and (regional_cells := _regional_mesh_cells(case)) is not None:
        regional_mesh_only = True
        has_mesh = True
        geometry["tets"] = regional_cells
    from core.boundary_review import boundary_review
    from core.ventola_mesh import evidence
    boundaries = boundary_review(case, include_surfaces=True)
    regional_evidence = evidence(case)
    checked = bool(regional_evidence and regional_evidence.get('preview'))
    if checked:
        geometry['nodes'] = regional_evidence['points']
        studio_params['mesh_pending'] = False
    workflow_patch["caseStatus"] = {
        'boundary_review': boundaries,
        # Select the fixed channel panel on the first paint, before the
        # binding arrives. Generic queue reads require native dictionaries.
        "channel_verification": (case / ".prepfoam_configuration.json").is_file()
                                and teaching(workflow_patch.get("configurationDraft")),
        "has_blockmesh": (case / "system/blockMeshDict").is_file(),
        "mesh_boundary_patches": actual_patches,
        "native_boundary_conditions": native_boundary_conditions,
        "has_geometry": studio_active or has_mesh or (
            (case / "freeform.scad").is_file()
            or (case / "system" / "blockMeshDict").is_file()
            or any((case / "constant" / "triSurface").glob("*.stl"))
        ),
        "has_mesh": has_mesh,
        "regional_mesh_only": regional_mesh_only,
        "mesh_cells": _mesh_cell_count(case, geometry),
        "mesh_points": _mesh_point_count(case),
        "mesh_freshness": studio_params.get('mesh_freshness', 'stale') if studio_active else managed_mesh.get("status", mesh_publication["status"]),
        **({"geometry_studio_revision": studio_params["studio_revision"], "mesh_synchronization": studio_params.get('mesh_freshness', 'stale')} if studio_active else {}),
        **({"managed_mesh": managed_mesh} if managed_mesh else {}),
        "mesh_publication": mesh_publication,
        "native_trial": native_status,
        "validation": validation_status(case),
        "initial_fields": initial_fields,
        "n_initial_fields": len(initial_fields),
        "has_results": has_results,
        "n_time_dirs": len(time_dirs),
        "n_vtk_snapshots": n_vtk,
        **({'mesh_evidence': regional_evidence, 'mesh_synchronization': regional_evidence['freshness']}
           if regional_evidence else {}),
        **({'mesh_cells': regional_evidence['cells'], 'mesh_points': regional_evidence['points'],
            'mesh_freshness': 'current', 'mesh_quality': 'observed_pass'} if checked else {}),
    }
    try:
        agent_context = get_case_context_service().ensure(case, origin="case-load")
        workflow_patch["agentContext"] = {
            "case_id": agent_context.manifest.case_id,
            "context_revision": agent_context.context.context_revision,
            "binding_disposition": agent_context.binding_disposition,
        }
    except (OSError, ValueError) as exc:
        workflow_patch["agentContext"] = {
            "status": "unavailable",
            "error": str(exc),
        }

    return LoadResponse(
        case_name=case.name,
        case_path=str(case),
        has_results=has_results,
        n_time_dirs=len(time_dirs),
        n_vtk_snapshots=n_vtk,
        bytes_on_disk=bytes_on_disk,
        workflow_patch=workflow_patch,
        metadata_source=source,
        schema_version=BUNDLE_SCHEMA,
        source_schema_version=source_schema,
        compatibility=compatibility,
    )


def _mesh_cell_count(case: Path, geometry: dict) -> int:
    recorded = int(geometry.get("tets") or 0)
    if recorded > 0:
        return recorded
    owner = case / "constant" / "polyMesh" / "owner"
    if not owner.is_file():
        return 0
    try:
        with owner.open("rb") as stream:
            header = stream.read(8192).decode("ascii", errors="replace")
    except OSError:
        return 0
    match = re.search(r"\bnCells\s*:\s*(\d+)", header)
    return int(match.group(1)) if match else 0


def _mesh_point_count(case: Path) -> int | None:
    points = case / "constant" / "polyMesh" / "points"
    if not points.is_file():
        return None
    try:
        with points.open("rb") as stream:
            header = stream.read(8192).decode("ascii", errors="replace")
    except OSError:
        return None
    match = re.search(r"(?m)^\s*(\d+)\s*\n\s*\(", header)
    return int(match.group(1)) if match else None


def _vtk_snapshot_count(case: Path) -> int:
    count = 0
    for root in case.glob("VTK*"):
        if not root.is_dir():
            continue
        try:
            snapshots = [path for path in root.iterdir() if path.is_dir()]
        except OSError:
            continue
        for snapshot in snapshots:
            if (snapshot / "internal.vtu").is_file():
                count += 1
                continue
            try:
                count += sum(
                    1 for region in snapshot.iterdir()
                    if region.is_dir() and (region / "internal.vtu").is_file()
                )
            except OSError:
                continue
    return count


@router.get("/native-preview")
def preview_native_case(case_path: str, entry: str = "", check_mesh: bool = False) -> dict:
    case = validate_case_path(case_path, require_openfoam_case=True)
    if Path(case_path).absolute() != case or case.parent != CASES_ROOT.resolve():
        raise HTTPException(400, "Choose a listed native Case")
    if check_mesh:
        return {"browse_first": native_preview.browse_first(case)}
    return native_preview.preview(case, entry)


@router.get("/list")
def list_loadable_cases() -> dict:
    """List cases on the server with a small fingerprint each.

    Avoids `rglob("*")` over the whole case directory — large fireFoam runs
    can easily reach 100k+ files (161 time dirs × 30 fields × (1 main +
    32 processor dirs)), which makes a naive Python stat-walk take 5–30 s
    *per case*. Instead:
      * size  ← omitted from the bulk list; the picker computes it on
                demand for one case at a time via /case/size.
      * mtime ← case directory's own st_mtime (instant; updates whenever a
                file is added or removed at the top level — accurate enough
                for "which case did I last touch?").
    """
    if not CASES_ROOT.exists():
        return {"cases": []}
    cases = []
    for child in sorted(CASES_ROOT.iterdir()):
        if child.is_symlink() or not child.is_dir() or child.name.startswith("_tpl_"):
            continue
        has_msh = (child / "mesh.msh").exists()
        has_polymesh = (child / "constant" / "polyMesh" / "points").exists()
        has_blockmesh = (
            native_preview.mesh_source(child) is not None
            and (child / "system" / "controlDict").is_file()
            and (child / "constant").is_dir()
        )
        sidecar = child / METADATA_SIDECAR
        has_geometry = sidecar.is_file() and (
            (child / "freeform.scad").is_file()
            or any((child / ".prepfoam" / "geometry").glob("*.stl"))
        )
        has_configuration = sidecar.is_file() and (child / '.prepfoam_configuration.json').is_file()
        has_regions = (child / "constant/regionProperties").is_file() and (child / "system/controlDict").is_file()
        if not (has_msh or has_polymesh or has_geometry or has_blockmesh or has_configuration or has_regions):
            continue
        if geometry_source(child) == "room_capture":
            continue
        # n_time_dirs only walks the case's top level — cheap.
        time_dirs = [d for d in child.iterdir() if d.is_dir() and _is_time_dir(d.name)]
        has_results = len(time_dirs) > 1
        vtk_roots = [path for path in child.glob("VTK*") if path.is_dir()]
        mesh_kind_marker = child / ".viscfd_mesh_kind"
        mesh_kind = mesh_kind_marker.read_text(errors="replace").strip() \
            if mesh_kind_marker.is_file() else ""
        if not mesh_kind:
            if has_blockmesh:
                mesh_kind = "blockMesh"
            elif has_polymesh and not has_msh:
                mesh_kind = "imported-polyMesh"
            elif has_msh:
                mesh_kind = "gmsh"
            elif has_configuration and not has_geometry:
                mesh_kind = "configuration-draft"
            elif has_regions and not has_geometry:
                mesh_kind = "multi-region"
            else:
                mesh_kind = "geometry-only"
        version, version_source = recorded_case_version(child)
        cases.append({
            "name": child.name,
            "path": str(child),
            "has_results": has_results,
            "n_time_dirs": len(time_dirs),
            "has_vtk": bool(vtk_roots),
            "has_metadata": sidecar.exists(),
            "native_browse": (child / "system/controlDict").is_file() and (child / "constant").is_dir(),
            "mesh_kind": mesh_kind,
            "bytes_on_disk": None,
            "modified_at": child.stat().st_mtime,
            "openfoam_version": version,
            "version_source": version_source,
        })
    cases.sort(key=lambda c: c["modified_at"], reverse=True)
    return {"cases": cases}


def _du_bytes(path: Path) -> int | None:
    """Fast disk-usage via `du -sb`; returns None if it takes > 1.5 s."""
    try:
        out = subprocess.run(
            ["du", "-sb", str(path)],
            capture_output=True, text=True, timeout=1.5,
        )
        if out.returncode != 0:
            return None
        return int(out.stdout.split()[0])
    except (subprocess.TimeoutExpired, ValueError, OSError):
        return None


@router.get("/size")
def case_size(case_path: str) -> dict:
    """On-demand disk usage for a single case (no timeout — for cases that
    were too big to size in the bulk list and the user wants the number)."""
    case = _validate_case(case_path)
    try:
        out = subprocess.run(
            ["du", "-sb", str(case)],
            capture_output=True, text=True, timeout=120,
        )
        if out.returncode != 0:
            raise HTTPException(500, f"du failed: {out.stderr}")
        return {"case_path": str(case), "bytes_on_disk": int(out.stdout.split()[0])}
    except subprocess.TimeoutExpired:
        raise HTTPException(504, "du timed out — case is enormous")


@router.delete("/delete")
def delete_case(case_path: str) -> dict:
    case = _validate_case(case_path)
    if case.name.startswith("_tpl_"):
        raise HTTPException(400, "template cases cannot be deleted from the picker")

    running = [
        j for j in jobs.all_jobs()
        if j.status == "running" and Path(j.case_path).resolve() == case
    ]
    if running:
        raise HTTPException(409, "case has a running solver job; pause/stop it before deleting")

    shutil.rmtree(case)
    return {"deleted": True, "case_path": str(case), "case_name": case.name}


# `which` aliases → ordered list of candidate filenames. The first one
# that exists in the case wins. Solver name varies by solver, so we try
# the unified job log first and fall back to OpenFOAM's `log.<application>`.
_LOG_FILE_CANDIDATES: dict[str, list[str]] = {
    "solver":     ["log.solver.txt", "log.fireFoam", "log.simpleFoam",
                   "log.pisoFoam", "log.chtMultiRegionFoam", "log.icoFoam"],
    "snappy":     ["log.snappyHexMesh"],
    "blockMesh":  ["log.blockMesh"],
    "gmshToFoam": ["log.gmshToFoam"],
    "checkMesh":  ["log.checkMesh"],
    "foamToVTK":  ["log.foamToVTK"],
    "decompose":  ["log.decomposePar"],
    "reconstruct":["log.reconstructPar"],
}


@router.get("/log_tail")
def case_log_tail(case_path: str, which: str = "auto", n: int = 200) -> dict:
    """Return the last N lines of a case log.

    `which` selects a log family:
      - `auto`       → most-recently-modified `log.*` in the case
      - `solver`     → unified job log (or fallback to `log.<application>`)
      - `snappy`, `blockMesh`, `gmshToFoam`, `checkMesh`, `foamToVTK`,
        `decompose`, `reconstruct` → the OpenFOAM-native log of that step

    Used by the Co-Pilot dispatcher to feed failure context to the LLM when
    an action errors out — the LLM then proposes a recovery plan based on
    what the log actually shows.
    """
    case = _validate_case(case_path)
    n = max(20, min(int(n), 1000))

    log_file: Path | None = None

    if which == "auto":
        logs = sorted(case.glob("log.*"), key=lambda p: p.stat().st_mtime, reverse=True)
        if logs:
            log_file = logs[0]
    elif which in _LOG_FILE_CANDIDATES:
        for fname in _LOG_FILE_CANDIDATES[which]:
            p = case / fname
            if p.exists():
                log_file = p
                break
    else:
        raise HTTPException(400, f"unknown log kind: {which!r}")

    if log_file is None:
        return {
            "case_path": str(case), "which": which, "log_file": None,
            "text": "", "n_lines": 0, "size_bytes": 0, "mtime": None,
            "available": sorted(p.name for p in case.glob("log.*")),
        }

    # `tail -n` handles giant files without slurping the whole thing.
    try:
        out = subprocess.run(
            ["tail", "-n", str(n), str(log_file)],
            capture_output=True, text=True, timeout=10,
        )
        text = out.stdout
    except (subprocess.TimeoutExpired, OSError) as e:
        text = f"(tail failed: {e})"

    st = log_file.stat()
    return {
        "case_path": str(case),
        "which": which,
        "log_file": log_file.name,
        "n_lines": n,
        "text": text,
        "size_bytes": st.st_size,
        "mtime": st.st_mtime,
    }


# --- helpers ---------------------------------------------------------------

def _validate_case(case_path: str) -> Path:
    return validate_case_path(case_path)


def _is_time_dir(name: str) -> bool:
    """Heuristic: an OpenFOAM time directory is a number like '0', '0.5', '1', '1e-3'."""
    try:
        float(name)
        return True
    except ValueError:
        return False


def _is_result_time_dir(name: str) -> bool:
    try:
        return float(name) != 0.0
    except ValueError:
        return False


def _sanitize_case_name(name: str) -> str:
    out = "".join(c if c.isalnum() or c in "._-" else "_" for c in name)
    if not out or out.startswith("_tpl_"):
        out = "imported_case"
    return out


def _next_free_name(root: Path, base: str) -> Path:
    n = 2
    while (root / f"{base}_{n}").exists():
        n += 1
    return root / f"{base}_{n}"


def _migrate_metadata(metadata: dict) -> tuple[dict, str, str]:
    if not isinstance(metadata, dict):
        raise HTTPException(400, "case metadata must be a JSON object")
    raw_version = metadata.get("schema_version")
    source_version = "legacy" if raw_version in (None, "") else str(raw_version)
    try:
        version = 0 if source_version == "legacy" else int(source_version)
        current = int(BUNDLE_SCHEMA)
    except ValueError as exc:
        raise HTTPException(400, f"invalid prepFoam case schema version: {source_version!r}") from exc
    if version > current:
        raise HTTPException(
            409,
            f"case schema v{version} is newer than this prepFoam build (supports v{current}); update prepFoam before loading it",
        )
    migrated = dict(metadata)
    migrated["schema_version"] = BUNDLE_SCHEMA
    return migrated, source_version, "current" if version == current else "migrated"


def _build_workflow_patch(case: Path, metadata: dict, *, adopt_tutorial: bool = True) -> dict:
    """Re-point case_path to the live extracted/loaded location and add caseName."""
    workflow_patch = dict(metadata.get("workflow") or {})
    from core.case_configuration import hydrate_workflow
    workflow_patch = hydrate_workflow(case, workflow_patch)
    from core.geometry_workbench import workflow_patch as studio_workflow_patch
    studio_patch = studio_workflow_patch(case)
    if studio_patch:
        workflow_patch.update(studio_patch)
        workflow_patch["caseName"] = case.name
    resolved_source = geometry_source(case, metadata)
    existing_params = ((workflow_patch.get("geometry") or {}).get("params") or {})
    if not studio_patch and resolved_source == "openscad" and existing_params.get("source") != "openscad":
        reconstructed_workflow = (_reconstruct_metadata(case, adopt_tutorial=adopt_tutorial).get("workflow") or {})
        workflow_patch["geometry"] = reconstructed_workflow.get("geometry")
        workflow_patch.pop("labels", None)
    elif resolved_source == "freecad":
        reconstructed_workflow = (_reconstruct_metadata(case, adopt_tutorial=adopt_tutorial).get("workflow") or {})
        reconstructed_geometry = dict(reconstructed_workflow.get("geometry") or {})
        stored_geometry = dict(workflow_patch.get("geometry") or {})
        reconstructed_params = dict(reconstructed_geometry.get("params") or {})
        stored_params = dict(stored_geometry.get("params") or {})
        workflow_patch["geometry"] = {
            **reconstructed_geometry,
            **stored_geometry,
            "params": {**stored_params, **reconstructed_params},
        }
    elif uses_blockmesh_geometry(case, metadata) and not (workflow_patch.get("configurationDraft") or {}).get("backward_step"):
        reconstructed_workflow = (_reconstruct_metadata(case, adopt_tutorial=adopt_tutorial).get("workflow") or {})
        workflow_patch["geometry"] = reconstructed_workflow.get("geometry")
        workflow_patch["labels"] = reconstructed_workflow.get("labels", [])
    geom = workflow_patch.get("geometry")
    if not isinstance(geom, dict):
        reconstructed = _reconstruct_metadata(case, adopt_tutorial=adopt_tutorial)
        geom = dict((reconstructed.get("workflow") or {}).get("geometry") or {})
    if isinstance(geom, dict):
        geom = dict(geom)
        geom["case_path"] = str(case)
        mesh = case / "mesh.msh"
        if mesh.exists():
            geom["mesh_path"] = str(mesh)
        _hydrate_openscad_preview(case, geom)
        progress = learning_tutorial.read_progress(case)
        if progress:
            geom["params"] = {**(geom.get("params") or {}), "learning_lesson": {
                "id": progress.lesson_id, "version": progress.version,
            }}
        params = geom.get("params")
        if (
            isinstance(params, dict)
            and params.get("source") == "room_capture"
            and not isinstance(params.get("location_in_mesh"), list)
        ):
            normalized_path = case / ".prepfoam" / "room_capture" / "normalized-room.json"
            try:
                room = NormalizedRoom.model_validate_json(normalized_path.read_text())
                seed = room_interior_mesh_seed(
                    room,
                    minimum_confidence=params.get("minimum_confidence", "low"),
                )
            except (KeyError, OSError, ValueError):
                seed = None
            if seed is not None:
                params["location_in_mesh"] = seed
                params["location_in_mesh_mode"] = "custom"
                params["location_in_mesh_source"] = "room_capture_interior"
            else:
                params["location_in_mesh_mode"] = "unset"
                params["location_in_mesh_source"] = "user_required"
        workflow_patch["geometry"] = geom
    paper_spec = case / ".prepfoam_paper_specification.json"
    if paper_spec.is_file():
        try:
            workflow_patch["paperSpecification"] = json.loads(paper_spec.read_text())
        except json.JSONDecodeError:
            pass
    sources = case / ".prepfoam_sources.json"
    if sources.is_file():
        try:
            workflow_patch["sources"] = json.loads(sources.read_text()).get("sources", [])
        except json.JSONDecodeError:
            pass
    solver_config = workflow_patch.get("solverConfig")
    control = case / "system/controlDict"
    if control.is_file() and not isinstance(workflow_patch.get("controlDict"), dict):
        workflow_patch["controlDict"] = _control_dict_state(control)
    if (
        (not isinstance(solver_config, dict) or not solver_config.get("profile"))
        and control.is_file()
    ):
        application_match = re.search(
            r"(?m)^\s*application\s+([^;]+);",
            control.read_text(errors="replace"),
        )
        application = application_match.group(1).strip() if application_match else ""
        if application == "fireFoam":
            profile_key = detect_firefoam_profile(case)
            profile = get_solver(profile_key)
            tutorial_source = case / ".prepfoam/tutorial-source.json"
            try:
                tutorial_source_path = Path(
                    str(json.loads(tutorial_source.read_text()).get("source_path", ""))
                ) if tutorial_source.is_file() else Path()
            except (json.JSONDecodeError, OSError):
                tutorial_source_path = Path()
            is_fm_regression = (
                profile_key == DEFAULT_FIRE_PROFILE
                and tutorial_source_path.name == "burningBoxesSuppression"
            )
            workflow_patch["solverConfig"] = {
                **(solver_config if isinstance(solver_config, dict) else {}),
                "application": application,
                "profile": profile_key,
                "openfoam_version": profile.openfoam_version if profile else "unknown",
                "capability_bundle": (
                    FM_CHARRING_RACK_BUNDLE
                    if profile_key == DEFAULT_FIRE_PROFILE
                    else None
                ),
                "fire_phase": (
                    "regression"
                    if is_fm_regression or (
                        profile_key == DEFAULT_FIRE_PROFILE
                        and case.name == "burningBoxesSuppression"
                    )
                    else "free_burn"
                    if profile_key == DEFAULT_FIRE_PROFILE
                    else None
                ),
                "transient": True,
                "description": profile.description if profile else "",
            }
    workflow_patch = migrate_workflow_context(workflow_patch, case=case)
    from core.tutorial_projects import read_project
    workflow_patch['projectDescription'] = read_project(case)
    workflow_patch["caseName"] = case.name
    return _portable_case_asset_urls(case, workflow_patch)


def _control_dict_state(path: Path) -> dict:
    try:
        text = path.read_text(errors="replace")
    except OSError:
        return {}

    def entry(key: str) -> str | None:
        match = re.search(rf"(?m)^\s*{re.escape(key)}\s+([^;]+);", text)
        return match.group(1).strip() if match else None

    def number(key: str, *, integer: bool = False):
        value = entry(key)
        if value is None:
            return None
        try:
            parsed = float(value)
        except ValueError:
            return None
        return int(parsed) if integer else parsed

    values = {
        "application": entry("application"),
        "start_from": entry("startFrom"),
        "start_time": number("startTime"),
        "end_time": number("endTime"),
        "delta_t": number("deltaT"),
        "write_control": entry("writeControl"),
        "write_interval": number("writeInterval"),
        "purge_write": number("purgeWrite", integer=True),
        "write_format": entry("writeFormat"),
        "write_precision": number("writePrecision", integer=True),
        "max_co": number("maxCo"),
        "max_di": number("maxDi"),
        "max_delta_t": number("maxDeltaT"),
    }
    adjust_time_step = entry("adjustTimeStep")
    if adjust_time_step is not None:
        values["adjust_time_step"] = adjust_time_step.lower() in {"yes", "true", "on", "1"}
    return {key: value for key, value in values.items() if value is not None}


def _persist_reconciled_geometry(
    case: Path,
    metadata: dict,
    workflow_patch: dict,
) -> bool:
    stored_workflow = metadata.get("workflow") or {}
    stored_geometry = stored_workflow.get("geometry") or {}
    resolved_geometry = workflow_patch.get("geometry") or {}
    # Native blockMesh previews include changing viewer state. Persisting them
    # on load invalidates the input revision pinned by a parameter study.
    if (resolved_geometry.get("params") or {}).get("source") == "openfoam-blockmesh":
        return False
    # Hydration adds STL preview keys and bounds. They are not Ventola mesh inputs.
    if (resolved_geometry.get('params') or {}).get('source') == 'openscad':
        from core.tutorial_projects import read_project
        if (read_project(case) or {}).get('tutorial_id') == 'electronics-cooling-ventola':
            return False
    if not resolved_geometry or stored_geometry == resolved_geometry:
        return False
    updated = dict(metadata)
    updated_workflow = dict(stored_workflow)
    updated_workflow["geometry"] = resolved_geometry
    updated["workflow"] = updated_workflow
    _write_json_atomic(case / METADATA_SIDECAR, updated)
    metadata.clear()
    metadata.update(updated)
    return True


def _stl_summary(stl_path: Path) -> tuple[list[float], list[float], int]:
    data = stl_path.read_bytes()
    head = data[:512].lower()
    is_ascii = head.startswith(b"solid") and b"facet" in head

    points: list[tuple[float, float, float]] = []
    if is_ascii:
        text = data.decode("ascii", errors="ignore")
        for line in text.splitlines():
            line = line.strip()
            if line.startswith("vertex"):
                _, x, y, z = line.split()
                points.append((float(x), float(y), float(z)))
        if not points:
            raise ValueError(f"{stl_path.name}: declared ASCII but no vertex lines")
        n_triangles = len(points) // 3
        arr = [list(coord) for coord in zip(*points)]
        return (
            [float(min(axis)) for axis in arr],
            [float(max(axis)) for axis in arr],
            int(n_triangles),
        )

    if len(data) < 84:
        raise ValueError(f"{stl_path.name}: too short for binary STL")
    (n_triangles,) = struct.unpack_from("<I", data, 80)
    if 84 + 50 * n_triangles != len(data):
        raise ValueError(f"{stl_path.name}: binary STL size mismatch")
    pts: list[float] = []
    for i in range(n_triangles):
        off = 84 + i * 50 + 12
        for _ in range(3):
            x, y, z = struct.unpack_from("<fff", data, off)
            pts.extend([x, y, z])
            off += 12
    xs = pts[0::3]
    ys = pts[1::3]
    zs = pts[2::3]
    return ([float(min(xs)), float(min(ys)), float(min(zs))],
            [float(max(xs)), float(max(ys)), float(max(zs))],
            int(n_triangles))


def _hydrate_openscad_preview(case: Path, geom: dict) -> None:
    params = geom.get("params")
    if not isinstance(params, dict) or params.get("source") not in {"openscad", "freecad"}:
        return
    modules = params.get("modules")
    if not isinstance(modules, list) or not modules:
        return

    tri_dir = case / "constant" / "triSurface"
    enriched = []
    for raw in modules:
        if not isinstance(raw, dict):
            continue
        name = raw.get("name")
        if not name:
            continue
        stl = case / ".prepfoam" / "geometry" / f"{name}.stl"
        if not stl.exists():
            stl = case / f"{name}.stl"
        if not stl.exists() and tri_dir.exists():
            stl = tri_dir / f"{name}.stl"
        if not stl.exists():
            csg = case / ".prepfoam" / "geometry" / f"{name}.preview.csg"
            if not csg.is_file():
                continue
            try:
                from core.openscad_csg import parse_csg_primitives

                primitives, bbox_min, bbox_max = parse_csg_primitives(csg.read_text())
            except (OSError, ValueError):
                continue
            mod = dict(raw)
            mod.update({
                "stl_url": "",
                "preview_key": str(csg.stat().st_mtime_ns),
                "bbox_min": bbox_min,
                "bbox_max": bbox_max,
                "n_triangles": 0,
                "primitives": primitives,
            })
            enriched.append(mod)
            continue
        bbox_min, bbox_max, n_triangles = _stl_summary(stl)
        mod = dict(raw)
        rel = stl.relative_to(case).as_posix()
        mod["stl_url"] = (
            f"/results/static/{case.relative_to(CASES_ROOT).as_posix()}/{rel}"
            if case.is_relative_to(CASES_ROOT)
            else f"/results/workspace-static/{rel}"
        )
        mod["preview_key"] = stl.stat().st_mtime_ns
        mod["bbox_min"] = bbox_min
        mod["bbox_max"] = bbox_max
        mod["n_triangles"] = n_triangles
        mod["primitives"] = []
        if params.get("source") == "freecad" and isinstance(raw.get("faces"), list):
            faces = []
            for face in raw["faces"]:
                if not isinstance(face, dict):
                    continue
                face_path = (case / str(face.get("stl_path") or "")).resolve()
                if not face_path.is_relative_to(case.resolve()) or not face_path.is_file():
                    continue
                face_rel = face_path.relative_to(case).as_posix()
                face_record = dict(face)
                face_record["stl_url"] = (
                    f"/results/static/{case.relative_to(CASES_ROOT).as_posix()}/{face_rel}?v={face_path.stat().st_mtime_ns}"
                    if case.is_relative_to(CASES_ROOT)
                    else f"/results/workspace-static/{face_rel}?v={face_path.stat().st_mtime_ns}"
                )
                faces.append(face_record)
            mod["faces"] = faces
        enriched.append(mod)

    if enriched:
        params = dict(params)
        params["modules"] = enriched
        preview_min = [min(module["bbox_min"][axis] for module in enriched) for axis in range(3)]
        preview_max = [max(module["bbox_max"][axis] for module in enriched) for axis in range(3)]
        params["preview_bounds"] = {"min": preview_min, "max": preview_max}
        domain = geom.get("domain")
        if (
            params.get("domain_bounds_mode") != "fixed"
            and isinstance(domain, list)
            and len(domain) == 3
            and all(float(value) > 0 for value in domain)
        ):
            center_x = (preview_min[0] + preview_max[0]) * 0.5
            center_y = (preview_min[1] + preview_max[1]) * 0.5
            z_min = preview_min[2] - float(params.get("pad_z_bottom", 0) or 0)
            params["domain_bounds"] = {
                "min": [center_x - float(domain[0]) * 0.5,
                        center_y - float(domain[1]) * 0.5,
                        z_min],
                "max": [center_x + float(domain[0]) * 0.5,
                        center_y + float(domain[1]) * 0.5,
                        z_min + float(domain[2])],
            }
        scad = case / "freeform.scad"
        if params.get("source") == "openscad" and scad.exists():
            params["geometry_parameters"] = _scad_number_parameters(scad.read_text())
        geom["params"] = params


def _scad_number_parameters(scad: str) -> list[dict]:
    pattern = re.compile(
        r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*"
        r"([-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?)\s*;"
    )
    result = []
    depth = 0
    for line in scad.splitlines():
        if depth == 0:
            match = pattern.match(line)
            if match and match.group(1) != "MICRO_GAP":
                raw = match.group(2)
                value = float(raw)
                integer = "." not in raw and "e" not in raw.lower()
                magnitude = abs(value)
                step = 1.0 if integer else (0.05 if magnitude >= 1 else 0.01 if magnitude >= 0.1 else 0.005)
                result.append({
                    "name": match.group(1),
                    "value": value,
                    "step": step,
                    "integer": integer,
                })
        depth += line.count("{") - line.count("}")
    return result


def _reconstruct_openscad_params(case: Path) -> dict:
    scad = case / "freeform.scad"
    if not scad.exists():
        return {}
    try:
        names = re.findall(r"^\s*module\s+([A-Za-z_]\w*)\s*\(", scad.read_text(), re.MULTILINE)
    except OSError:
        names = []
    modules = []
    tri_dir = case / "constant" / "triSurface"
    for name in dict.fromkeys(names):
        stl = case / ".prepfoam" / "geometry" / f"{name}.stl"
        if not stl.exists():
            stl = case / f"{name}.stl"
        if not stl.exists():
            stl = tri_dir / f"{name}.stl"
        if not stl.exists():
            continue
        parts = name.split("_", 2)
        mod = {
            "name": name,
            "role": parts[0] if parts else "Solid",
            "material": parts[1] if len(parts) > 1 else "Generic",
        }
        try:
            bbox_min, bbox_max, n_triangles = _stl_summary(stl)
            mod.update({
                "bbox_min": bbox_min,
                "bbox_max": bbox_max,
                "n_triangles": n_triangles,
            })
        except (OSError, ValueError, struct.error):
            pass
        modules.append(mod)
    scad_text = scad.read_text()
    return {
        "source": "openscad",
        "scad_path": str(scad),
        "modules": modules,
        "module_count": len(modules),
        "geometry_parameters": _scad_number_parameters(scad_text),
        "pad_xy": 1.5,
        "pad_z_bottom": 0.5,
        "pad_z_top": 2.0,
        "cell_size": 0.2,
        "surf_lo": 2,
        "surf_hi": 3,
    }


def _reconstruct_metadata(case: Path, *, adopt_tutorial: bool = True) -> dict:
    """For cases that pre-date the sidecar (or imports without one) — rebuild
    a minimal `workflow.geometry` either by reading the gmsh source mesh
    (export_mesh_data) or by parsing the polyMesh bounds (for snappyHexMesh
    cases that have no `mesh.msh`).
    """
    has_msh = (case / "mesh.msh").exists()
    blockmesh = case / "system" / "blockMeshDict"
    if uses_blockmesh_geometry(case):
        summary = parse_blockmesh_summary(blockmesh)
        vertices = summary["vertices"]
        if not vertices:
            raise _MissingLiteralVertices(422, {
                "stage": "parse",
                "msg": "No literal vertex coordinates found in blockMeshDict. Check the vertices or use a copy with numeric coordinates.",
            })
        catalog = blockmesh_patch_catalog(case, summary)
        bounds_min = [min(vertex[axis] for vertex in vertices) for axis in range(3)]
        bounds_max = [max(vertex[axis] for vertex in vertices) for axis in range(3)]
        inspection = inspect_blockmesh_case(case, current_workspace_trusted(), adopt_tutorial=adopt_tutorial)
        state = blockmesh_state_for_case(case)
        geometry = {
            "case_path": str(case),
            "mesh_path": "",
            "nodes": summary["vertex_count"],
            "tets": _mesh_cell_count(case, {}),
            "domain": [bounds_max[i] - bounds_min[i] for i in range(3)],
            "bounds": {"min": bounds_min, "max": bounds_max},
            "stack": [0.0, 0.0, 0.0],
            "patches": [patch["name"] for patch in catalog],
            "patch_catalog": catalog,
            "params": {
                "source": "openfoam-blockmesh",
                "source_file": "system/blockMeshDict",
                "source_fingerprint": inspection["source_fingerprint"],
                "editability": "dictionary",
                "dimensionality": inspection["dimensionality"],
                "blockmesh_summary": summary if summary.get("preview_kind") else inspection["summary"],
                "checked_mesh": (
                    state.get("last_check_mesh") if state["mesh_freshness"] == "fresh"
                    and inspection["mesh"]["fingerprint"]
                    and state.get("checked_mesh_fingerprint") == inspection["mesh"]["fingerprint"]
                    else None
                ),
                "geometry_preview_stale": state["geometry_preview_stale"],
                "preview_mesh_stale": state["preview_mesh_stale"],
                "mesh_freshness": state["mesh_freshness"],
                "mesh_source": inspection["mesh"]["source"],
                "mesh_fingerprint": inspection["mesh"]["fingerprint"],
                "trust": inspection["trust"],
            },
            "mesh_kind": "blockMesh",
        }
        labels = []
        for patch in catalog:
            field_types = patch.get("field_boundary_conditions") or {}
            labels.append({
                "patch": patch["name"],
                "patch_id": patch["id"],
                "mesh_patch_type": patch["mesh_patch_type"],
                "bc_type": field_types.get("U") or next(iter(field_types.values()), "Unassigned"),
                "field_boundary_conditions": field_types,
                "role": "OpenFOAM boundary",
            })
        return {
            "schema_version": BUNDLE_SCHEMA,
            "case_name": case.name,
            "workflow": {"caseName": case.name, "geometry": geometry, "labels": labels},
        }
    source = geometry_source(case)
    reconstructed_params = _reconstruct_openscad_params(case)
    if source == "freecad":
        try:
            from core.freecad_geometry import (
                FREECAD_CAPABILITIES,
                FREECAD_CAPABILITY_PROFILE,
                load_freecad_manifest,
                freecad_source_summary,
                manifest_body_descriptors,
                load_patch_manifest,
                patch_diagnostics,
            )
            from core.freecad_revisions import (
                current_revision_id,
                list_revisions,
                load_revision_state,
                revision_metadata,
            )

            manifest = load_freecad_manifest(case)
            body_descriptors = manifest_body_descriptors(case, manifest)
            patch_manifest = load_patch_manifest(case)
            revision_state = load_revision_state(case)
            revisions = list_revisions(case)
            active_revision = revision_metadata(case, current_revision_id(case))
            reconstructed_params = {
                "source": "freecad",
                "provider_status": "experimental",
                "freecad_manifest_path": str(case / ".prepfoam" / "freecad" / "manifest.json"),
                "freecad_model_path": str(case / ".prepfoam" / "freecad" / "model.FCStd"),
                "freecad_source_name": manifest.get("source_name", ""),
                "freecad_version": manifest.get("freecad_version", ""),
                "freecad_source": freecad_source_summary(
                    case, manifest, bodies=body_descriptors, patches=patch_manifest,
                ),
                "capability_profile": FREECAD_CAPABILITY_PROFILE,
                "capabilities": sorted(FREECAD_CAPABILITIES),
                "modules": body_descriptors,
                "module_count": len(body_descriptors),
                "cad_patch_manifest": patch_manifest.model_dump(mode="json"),
                "cad_patch_diagnostics": patch_diagnostics(manifest, patch_manifest),
                "cad_revision_id": revision_state.get("current_revision_id"),
                "cad_revisions": revisions,
                "cad_can_undo": bool(active_revision.get("parent_revision_id")),
                "cad_can_redo": bool(revision_state.get("redo_stack")),
                "mesh_pending": not (case / "constant" / "polyMesh" / "points").is_file(),
            }
        except ValueError:
            reconstructed_params = {"source": "freecad", "provider_status": "experimental"}
    geometry = {
        "case_path": str(case),
        "mesh_path": str(case / "mesh.msh") if has_msh else "",
        "nodes": 0,
        "tets": 0,
        "domain": [0.0, 0.0, 0.0],
        "stack": [0.0, 0.0, 0.0],
        "patches": [],
        "params": reconstructed_params,
        "mesh_kind": (
            "gmsh" if has_msh
            else "snappyHexMesh" if source in {"openscad", "room_capture", "freecad", "snappyHexMesh"}
            else "imported-polyMesh"
        ),
    }
    if has_msh:
        try:
            out = subprocess.run(
                [VIZ_PYTHON, str(EXPORT_MESH_SCRIPT), "--case", str(case)],
                capture_output=True, text=True, timeout=60,
            )
            if out.returncode == 0:
                data = json.loads(out.stdout)
                patches = [p["name"] for p in data.get("patches", [])]
                if patches:
                    geometry["patches"] = patches
                bounds = data.get("bounds") or {}
                mn, mx = bounds.get("min") or [0]*3, bounds.get("max") or [0]*3
                geometry["domain"] = [float(mx[i] - mn[i]) for i in range(3)]
                geometry["nodes"] = int(data.get("n_nodes", 0))
                geometry["tets"] = int(data.get("n_tets", 0))
        except Exception:
            pass
    else:
        # Snappy case — parse polyMesh/boundary for patches and read the
        # bounding box from points header.
        _hydrate_from_polymesh(case, geometry)
    _hydrate_openscad_preview(case, geometry)
    return {
        "schema_version": BUNDLE_SCHEMA,
        "case_name": case.name,
        "workflow": {"caseName": case.name, "geometry": geometry},
    }


# Make subprocess available to _reconstruct_metadata
import subprocess  # noqa: E402  (intentionally late for tidy top-of-file)


def _hydrate_from_polymesh(case: Path, geometry: dict) -> None:
    """Read polyMesh patch names + checkMesh bounds (best effort)."""
    bdy = case / "constant" / "polyMesh" / "boundary"
    if bdy.exists():
        import re as _re
        names = []
        for m in _re.finditer(r"^\s{4}([A-Za-z_][\w_]*)\s*$",
                              bdy.read_text(), flags=_re.MULTILINE):
            names.append(m.group(1))
        if names:
            geometry["patches"] = names
    # Try to read bounds from log.checkMesh if present
    for log_name in ("log.checkMesh", "log.snappyHexMesh", "log.blockMesh"):
        log = case / log_name
        if not log.exists():
            continue
        text = log.read_text(errors="replace")
        import re as _re
        number = r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?"
        vector = rf"({number})\s+({number})\s+({number})"
        m = _re.search(
            rf"bounding box[^\n]*\(\s*{vector}\s*\)\s*\(\s*{vector}\s*\)",
            text,
            flags=_re.IGNORECASE,
        )
        if m:
            mn = [float(m.group(i)) for i in range(1, 4)]
            mx = [float(m.group(i)) for i in range(4, 7)]
            geometry["domain"] = [mx[i] - mn[i] for i in range(3)]
            break
    # Cell count from log.checkMesh
    log = case / "log.checkMesh"
    if log.exists():
        import re as _re
        m = _re.search(r"cells:\s*(\d+)", log.read_text(errors="replace"))
        if m:
            geometry["tets"] = int(m.group(1))
