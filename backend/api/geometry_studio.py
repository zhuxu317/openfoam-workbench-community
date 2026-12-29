from __future__ import annotations

import json
import hashlib
import re
import shutil
from pathlib import Path
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, model_validator

from core.case_access import case_lock, check_idle
from core.case_paths import is_openfoam_case, validate_case_path
from core.geometry_studio import (
    EXAMPLES, GeometrySession, ModelSpec, Operation, SourceParameter, active, adapters,
    import_revision, open_session, read_json, revision_dir, session_catalog, legacy_sources,
)
from core.geometry_workbench import workflow_patch
from core import geometry_mesh, jobs

router = APIRouter(prefix="/geometry-studio", tags=["geometry-studio"])


def studio_case(case_path: str):
    case = validate_case_path(case_path)
    draft = (case / '.prepfoam_configuration.json').is_file() and (case / '.viscfd_metadata.json').is_file()
    if not is_openfoam_case(case) and not draft:
        raise HTTPException(400, 'Select an existing Workbench engineering draft or OpenFOAM Case')
    return case


class OpenRequest(BaseModel):
    case_path: str
    case_id: str = Field(min_length=1, max_length=200)
    adapter: str = "build123d"
    revision_id: str | None = None


class MeshPreviewRequest(BaseModel):
    case_path: str
    plan: geometry_mesh.MeshPlan


class MeshStartRequest(BaseModel):
    case_path: str
    preview_id: str
    expected_revision: str
    confirm: bool = False


@router.post('/mesh/preview')
def preview_mesh(req: MeshPreviewRequest):
    case = studio_case(req.case_path)
    with case_lock(case):
        return geometry_mesh.preview(case, req.plan)


@router.post('/mesh/start')
def start_mesh(req: MeshStartRequest, tasks: BackgroundTasks):
    case = studio_case(req.case_path)
    record, created = geometry_mesh.start(case, req.preview_id, req.expected_revision, req.confirm)
    if created: tasks.add_task(geometry_mesh.execute, case, record.id)
    return {'job_id': record.id, 'status': record.status}


@router.get('/flow-context')
def flow_context(case_path: str):
    case = studio_case(case_path)
    with case_lock(case):
        current = active(case)
        if not current.get('revision'):
            raise HTTPException(409, 'Adopt a CAD revision first.')
        geometry = workflow_patch(case)['geometry']
        return geometry['params']


@router.get('/mesh/status')
def mesh_status(case_path: str, job_id: str | None = None):
    case = studio_case(case_path)
    result = geometry_mesh.status(case)
    bashrc = geometry_mesh.settings.prepfoam_geometry_mesh_bashrc
    result['runtime_configured'] = bool(bashrc and Path(bashrc).is_file())
    record = jobs.get(job_id) if job_id else jobs.latest_for_case(case, kinds={'geometry-mesh'})
    if record or job_id:
        if not record or record.case_path != str(case) or record.extra.get('kind') != 'geometry-mesh':
            raise HTTPException(404, 'Geometry mesh task not found for this Case')
        published = result.get('evidence', {}).get('job_id') == record.id
        incomplete = record.status == 'done' and not published
        result['job'] = {'job_id': record.id, 'status': 'failed' if incomplete else record.status,
                         'stage': record.extra.get('stage'), 'published': published,
                         'error': 'Native process ended without its publication receipt; the prior mesh is retained.' if incomplete else record.error}
    return result


class SessionRequest(BaseModel):
    case_path: str
    session_id: str
    version: int


class OperationRequest(SessionRequest):
    operation: Operation


class SettingsRequest(SessionRequest):
    spec: ModelSpec


class SourceRequest(SessionRequest):
    model_config = {'extra': 'forbid', 'allow_inf_nan': False}
    source_code: str = Field(min_length=1, max_length=64000)
    source_parameters: dict[str, SourceParameter] = Field(default_factory=dict, max_length=100)
    tolerance: float | None = Field(None, gt=0, le=100)


class LegacySourceSelection(BaseModel):
    id: str = Field(max_length=240)
    sha256: str = Field(pattern=r'^[a-f0-9]{64}$')


class MigrateRequest(SessionRequest):
    sources: list[LegacySourceSelection] = Field(min_length=1, max_length=50)
    confirm: bool = False


@router.get('/legacy-sources')
def get_legacy_sources(case_path: str):
    case = studio_case(case_path)
    return {'sources': legacy_sources(case), 'notice': 'Original files are retained. CAD feature history, old semantic groups and triangle selections are not inferred; review the new draft before adopting.'}


@router.post('/sessions/migrate')
def migrate_saved_sources(req: MigrateRequest):
    def migrate(studio):
        from core.case_paths import safe_case_file
        if not req.confirm: raise HTTPException(409, 'Choose and confirm the exact saved sources to copy into this draft')
        if studio.spec.get('source'): raise HTTPException(409, 'This draft has a CAD construction source; use an empty draft for source migration')
        choices = {item['id']: item for item in legacy_sources(studio.case)}
        spec = json.loads(json.dumps(studio.spec))
        copied = []
        try:
            for selected in req.sources:
                item = choices.get(selected.id)
                if not item or item['sha256'] != selected.sha256: raise HTTPException(409, 'Saved geometry changed; inspect its source catalog again')
                info = adapters()[studio.state['adapter']].get_capabilities().get('import_formats', {}).get(item['format'], {})
                if not info.get('available'): raise HTTPException(503, 'Configured build123d worker cannot read this saved format')
                filename = 'migration-' + uuid4().hex + '.' + item['format']
                target = studio.directory / 'assets' / filename
                target.parent.mkdir(exist_ok=True)
                shutil.copy2(safe_case_file(studio.case, selected.id), target); copied.append(target)
                if hashlib.sha256(target.read_bytes()).hexdigest() != item['sha256']: raise HTTPException(409, 'Saved geometry changed during copy')
                spec.setdefault('assets', []).append({'id': 'asset_' + uuid4().hex, 'file': filename,
                    'format': item['format'], 'label': item['label'], 'units': item['units'], 'sha256': item['sha256']})
            result = studio.apply(spec, 'Copy saved legacy geometry')
            return {**result, 'migration_notice': 'Old files and Case inputs retained. Review shape placement and assign new CAD faces explicitly before Commit/adoption.'}
        except Exception:
            for target in copied: target.unlink(missing_ok=True)
            raise
    return session(req, migrate)


class LoadRequest(SessionRequest):
    example: str | None = None
    usd_text: str | None = Field(None, max_length=20_000_000)


class CommitRequest(SessionRequest):
    confirm: bool = False


class AnnotationRequest(SessionRequest):
    annotation_id: str = Field(pattern=r'^ga_[a-f0-9]{32}$')
    packet: dict


class ImportRequest(BaseModel):
    case_path: str
    revision: str
    expected_revision: str | None = None
    confirm: bool = False
    session_id: str | None = None
    version: int | None = Field(None, ge=1)

    @model_validator(mode="after")
    def session_scope(self):
        if (self.session_id is None) != (self.version is None):
            raise ValueError("Adopting a draft requires both session_id and version")
        return self


def session(req: SessionRequest, callback):
    case = studio_case(req.case_path)
    with case_lock(case):
        studio = GeometrySession(case, req.session_id)
        studio.check_version(req.version)
        return callback(studio)


@router.get("/capabilities")
def capabilities():
    workers = [adapter.get_capabilities() for adapter in adapters().values()]
    formats = workers[0].get('import_formats', {})
    return {"adapters": workers, "studio": "yacv-build123d", "viewer": "yacv", "geometry_source": "build123d", "import_formats": [name for name, info in formats.items() if info['available']], "import_capabilities": formats, "arbitrary_usd_import": False, "reason": "YACV displays revision-scoped GLB artifacts; build123d owns authoring and supported source imports"}


@router.get("/current")
def current(case_path: str):
    case = validate_case_path(case_path)
    return active(case)


@router.get('/revisions/{revision}/artifact/model.glb')
@router.head('/revisions/{revision}/artifact/model.glb')
def saved_geometry_artifact(revision: str, case_path: str):
    case = studio_case(case_path)
    with case_lock(case):
        directory = revision_dir(case, revision)
        manifest = read_json(directory / 'manifest.json')
        from core.case_paths import safe_case_file
        artifact = safe_case_file(case, f'geometry/revisions/{revision}/model.glb')
        if not artifact.is_file() or hashlib.sha256(artifact.read_bytes()).hexdigest() != manifest['artifact_hashes'].get('model.glb'):
            raise HTTPException(409, 'Saved geometry artifact changed or is unavailable')
        return FileResponse(artifact, media_type='model/gltf-binary')


@router.get("/examples")
def examples():
    return {"examples": [{"id": path.name, "label": path.name.replace('-', ' ').title()} for path in sorted(EXAMPLES.iterdir()) if (path / "model-spec.json").is_file()] if EXAMPLES.is_dir() else []}


@router.post("/sessions/open")
def open_geometry(req: OpenRequest):
    case = studio_case(req.case_path)
    with case_lock(case):
        return open_session(case, req.case_id, req.adapter, req.revision_id)


@router.get("/sessions/{session_id}")
def get_session(session_id: str, case_path: str):
    case = validate_case_path(case_path)
    with case_lock(case):
        return GeometrySession(case, session_id).response()


@router.get('/sessions')
def list_sessions(case_path: str):
    case = validate_case_path(case_path)
    with case_lock(case):
        return {'sessions': session_catalog(case), 'retention': 'Open drafts are retained until explicitly discarded; closed artifacts may be pruned after seven days.'}


@router.post("/sessions/operation")
def apply_operation(req: OperationRequest):
    return session(req, lambda studio: studio.operation(req.operation))


@router.post("/sessions/settings")
def apply_settings(req: SettingsRequest):
    return session(req, lambda studio: studio.apply(studio.settings_spec(req.spec), 'Settings / patch map'))


@router.post('/sessions/source')
def apply_source(req: SourceRequest):
    parameters = {name: value.model_dump(mode='json') for name, value in req.source_parameters.items()}
    return session(req, lambda studio: studio.apply_source(req.source_code, parameters, req.tolerance))


@router.post("/sessions/import")
def import_geometry(case_path: str = Form(...), session_id: str = Form(...), version: int = Form(...), mode: Literal["append", "replace"] = Form("append"), source_units: Literal["m", "mm", "cm"] | None = Form(None), file: UploadFile = File(...)):
    case = studio_case(case_path)
    suffix = Path(file.filename or "").suffix.lower().lstrip(".")
    aliases = {"stp": "stp", "step": "step", "brep": "brep", "iges": "iges", "igs": "igs", "stl": "stl", "obj": "obj", "3mf": "3mf", "ply": "ply", "vtk": "vtk", "vtu": "vtu"}
    if suffix not in aliases:
        raise HTTPException(415, "Supported geometry formats: STEP, BREP, IGES, STL, OBJ, 3MF, PLY, VTK")
    if not file.filename or len(file.filename) > 200:
        raise HTTPException(400, "Invalid geometry filename")
    with case_lock(case):
        studio = GeometrySession(case, session_id)
        studio.check_version(version)
        info = adapters()[studio.state['adapter']].get_capabilities().get('import_formats', {}).get(suffix, {})
        if not info.get('available'):
            raise HTTPException(503, {'stage': 'import_capability', 'message': info.get('reason') or 'Configured worker cannot read this format'})
        assets = studio.directory / "assets"
        assets.mkdir(exist_ok=True)
        asset_name = "source-" + uuid4().hex + "." + suffix
        target = assets / asset_name
        size = 0
        digest = hashlib.sha256()
        try:
            with target.open("wb") as stream:
                while True:
                    chunk = file.file.read(1024 * 1024)
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > 250 * 1024 * 1024:
                        raise HTTPException(413, "Geometry source is larger than 250 MiB")
                    digest.update(chunk)
                    stream.write(chunk)
        except Exception:
            target.unlink(missing_ok=True)
            raise
        spec = json.loads(json.dumps(studio.spec))
        if mode == "replace":
            spec.pop('source', None)
            spec["operations"] = []
            spec["patches"] = {}
            spec["groups"] = {}
            spec["unresolved_patches"] = []
            spec["assets"] = []
        spec.setdefault("assets", []).append({"id": "asset_" + uuid4().hex, "file": asset_name, "format": aliases[suffix], "label": Path(file.filename.replace("\\", "/")).name, "units": source_units or spec["units"], "sha256": digest.hexdigest()})
        try:
            return studio.apply(spec, ("Append " if mode == "append" else "Replace with ") + file.filename)
        except Exception:
            target.unlink(missing_ok=True)
            raise


@router.post("/sessions/load")
def load_geometry(req: LoadRequest):
    def load(studio):
        if req.example:
            if not re.fullmatch(r"[a-z][a-z-]{0,63}", req.example):
                raise HTTPException(400, "Invalid example ID")
            path = EXAMPLES / req.example / "model-spec.json"
            if not path.is_file():
                raise HTTPException(404, "Geometry example not found")
            spec = ModelSpec.model_validate(read_json(path)).model_dump(mode='json', exclude_none=True)
            source_files = spec.get('assets', []) + ([spec['source']] if spec.get('source') else [])
            for asset in source_files:
                source = path.parent / asset['file']
                if not source.is_file() or source.is_symlink() or hashlib.sha256(source.read_bytes()).hexdigest() != asset['sha256']:
                    raise HTTPException(409, 'Example source artifact is unavailable or changed')
                target = studio.directory / 'assets' / asset['file']; target.parent.mkdir(exist_ok=True)
                if target.exists() and hashlib.sha256(target.read_bytes()).hexdigest() != asset['sha256']:
                    raise HTTPException(409, 'Draft example source changed')
                if not target.exists(): shutil.copy2(source, target)
        elif req.usd_text:
            marker = re.search(r"^# workbench-model-spec: (.+)$", req.usd_text, re.MULTILINE)
            if not req.usd_text.startswith("#usda 1.0") or not marker:
                raise HTTPException(422, "Only self-contained Geometry Studio USDA recipes can be loaded in the MVP; external BRep/USD compositions require a validated native importer")
            try:
                spec = json.loads(marker.group(1))
            except json.JSONDecodeError as error:
                raise HTTPException(422, "Malformed USDA recipe") from error
        else:
            raise HTTPException(422, "Choose an example or a Geometry Studio USDA file")
        return studio.apply(spec, "Load " + (req.example or "USD recipe"))
    return session(req, load)


@router.post("/sessions/undo")
def undo(req: SessionRequest):
    return session(req, lambda studio: studio.undo_redo(-1))


@router.post("/sessions/redo")
def redo(req: SessionRequest):
    return session(req, lambda studio: studio.undo_redo(1))


@router.post("/sessions/validate")
def validate(req: SessionRequest):
    return session(req, lambda studio: studio.response()["validation"])


@router.post("/sessions/export")
def export(req: SessionRequest):
    def result(studio):
        if not studio.preview()["triangles"]:
            raise HTTPException(422, "No surface to export")
        files = ["surface.stl", "patch-map.json"]
        if (studio.draft / "model.glb").is_file():
            files.append("model.glb")
        files.append("model.usdc" if studio.state["adapter"] == "usd-brep" else "model.usda")
        return {"files": files, "validation": studio.response()["validation"]}
    return session(req, result)


@router.post("/sessions/commit")
def commit(req: CommitRequest):
    if not req.confirm:
        raise HTTPException(400, "Explicit confirmation is required to create a geometry revision")
    return session(req, lambda studio: studio.commit())


@router.post("/revisions/import")
def adopt(req: ImportRequest):
    if not req.confirm:
        raise HTTPException(400, "Explicit confirmation is required to import geometry and invalidate the mesh")
    case = studio_case(req.case_path)
    with case_lock(case):
        studio = GeometrySession(case, req.session_id) if req.session_id else None
        if studio:
            studio.check_version(req.version)
            if studio.state.get("committed_revision") != req.revision:
                raise HTTPException(409, "This draft changed after Commit; review and commit it again")
        result = import_revision(case, req.revision, req.expected_revision)
        if studio:
            studio.state["base_revision"] = req.revision
            studio.persist()
            result["session"] = studio.response()
        return {**result, "workflow_patch": workflow_patch(case)}


@router.post("/sessions/close")
def close(req: SessionRequest):
    def closed(studio):
        studio.state["status"] = "closed"
        studio.persist()
        return {"status": "closed"}
    return session(req, closed)


@router.post('/sessions/annotations')
def save_annotation(req: AnnotationRequest):
    from core.geometry_annotations import save_annotation
    case = studio_case(req.case_path)
    with case_lock(case):
        return save_annotation(case, req.session_id, req.version, req.annotation_id, req.packet)


@router.get("/sessions/{session_id}/artifact/{name}")
@router.head("/sessions/{session_id}/artifact/{name}")
def artifact(session_id: str, name: str, case_path: str, revision: int = Query(..., ge=1)):
    case = validate_case_path(case_path)
    with case_lock(case):
        path = GeometrySession(case, session_id, require_open=False).artifact_path(name, revision)
    media_type = 'model/gltf-binary' if name == 'model.glb' else None
    return FileResponse(path, media_type=media_type, headers={"Cache-Control": "private, max-age=31536000, immutable"})
