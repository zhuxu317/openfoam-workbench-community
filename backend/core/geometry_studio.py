from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Literal, Protocol
from uuid import uuid4

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from core.case_access import case_lock, check_idle
from core.case_paths import safe_case_file
from core.config import PROJECT_ROOT, settings
from core.geometry_context import geometry_groups, geometry_parameters, revision_impact

WORKER = PROJECT_ROOT / "scripts/geometry_studio_worker.py"
EXAMPLES = PROJECT_ROOT / "examples/geometry-studio"
DISPLAY_ARTIFACTS = ("surface.stl", "patch-map.json", "model.glb", "model.usda", "model.usdc", "model.brep")
_source_definition = importlib.util.spec_from_file_location('workbench_cad_source', PROJECT_ROOT / 'scripts/geometry_source.py')
SOURCE_ENGINE = importlib.util.module_from_spec(_source_definition)
_source_definition.loader.exec_module(SOURCE_ENGINE)
BODY_OPERATIONS = frozenset({'translate', 'rotate', 'scale', 'clean', 'remove', 'union', 'cut', 'intersection'})


class Operation(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    type: Literal["box", "cylinder", "sphere", "gear", "extrude", "translate", "rotate", "scale", "clean", "remove", "union", "cut", "intersection"]
    id: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_]{0,63}$")
    origin: tuple[float, float, float] = (0, 0, 0)
    size: tuple[float, float, float] = (1, 1, 1)
    radius: float = Field(0.5, gt=0, le=100000)
    height: float = Field(1, gt=0, le=100000)
    teeth: int = Field(20, ge=3, le=1000)
    module: float = Field(1, gt=0, le=100000)
    pressure_angle: float = Field(20, gt=0, lt=45)
    bore_radius: float = Field(0, ge=0, le=100000)
    direction: tuple[float, float, float] | None = None
    target: str | None = None
    vector: tuple[float, float, float] = (0, 0, 0)
    axis: tuple[float, float, float] = (0, 0, 1)
    angle: float = 0
    operands: list[str] = Field(default_factory=list, max_length=50)

    @model_validator(mode="after")
    def valid(self):
        if self.type in {"box", "extrude"} and any(x <= 0 or x > 100000 for x in self.size):
            raise ValueError("Box/extrude dimensions must be positive and bounded")
        if self.type == "scale" and any(x <= 0 or x > 100 for x in self.vector):
            raise ValueError("Scale factors must be positive and at most 100")
        if self.type == "rotate" and not any(self.axis):
            raise ValueError("Rotation requires a nonzero axis")
        if self.type == "gear" and self.height <= 0:
            raise ValueError("Gear face width must be positive")
        if self.type == "cylinder" and self.direction is not None and not any(self.direction):
            raise ValueError("Cylinder requires a nonzero direction")
        if self.type in {"union", "cut", "intersection"} and (len(set(self.operands)) < 2 or len(set(self.operands)) != len(self.operands)):
            raise ValueError("Boolean requires at least two distinct operands")
        return self


class GeometryAsset(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    id: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_]{0,63}$")
    file: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
    format: Literal["step", "stp", "brep", "iges", "igs", "stl", "obj", "3mf", "ply", "vtk", "vtu"]
    label: str = Field(max_length=200)
    units: Literal["m", "mm", "cm"]
    sha256: str | None = Field(None, pattern=r"^[a-f0-9]{64}$")


class SourceParameter(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    value: float = Field(ge=-100000, le=100000)
    unit: Literal['m', 'mm', 'cm', 'deg', '1', 'count']
    label: str = Field('', max_length=120)

    @model_validator(mode='after')
    def count(self):
        if self.unit == 'count' and not self.value.is_integer():
            raise ValueError('Count parameters must be integers')
        return self


class CADSource(BaseModel):
    model_config = ConfigDict(extra='forbid')
    language: Literal['build123d-safe-v1'] = 'build123d-safe-v1'
    file: str = Field(pattern=r'^source-[a-f0-9]{64}\.cad\.py$')
    sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    parameters: dict[str, SourceParameter] = Field(default_factory=dict, max_length=100)

    @model_validator(mode='after')
    def identity(self):
        if self.file != 'source-' + self.sha256 + '.cad.py':
            raise ValueError('CAD source filename must match its content hash')
        if any(not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,63}', name) for name in self.parameters):
            raise ValueError('CAD parameter names must be identifiers')
        return self


class ModelSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    schema_version: Literal[2] = 2
    document_id: str = Field(default_factory=lambda: 'gd_' + uuid4().hex, pattern=r'^gd_[a-f0-9]{32}$')
    units: Literal["m", "mm", "cm"] = "m"
    tolerance: float = Field(.05, gt=0, le=100)
    operations: list[Operation] = Field(default_factory=list, max_length=100)
    patches: dict[str, str] = Field(default_factory=dict)
    groups: dict[str, str] = Field(default_factory=dict)
    assets: list[GeometryAsset] = Field(default_factory=list, max_length=50)
    source: CADSource | None = None
    unresolved_patches: list[dict] = Field(default_factory=list, max_length=10000)

    @model_validator(mode="before")
    @classmethod
    def migrate_v1_document(cls, value):
        if not isinstance(value, dict) or value.get("schema_version", 1) != 1:
            return value
        value = dict(value)
        source_format, source_asset = value.pop("source_format", None), value.pop("source_asset", None)
        if (source_format is None) != (source_asset is None):
            raise ValueError("source_format and source_asset must be provided together")
        if source_asset:
            value["assets"] = [{"id": "imported", "file": source_asset, "format": source_format, "label": source_asset, "units": value.get("units", "m")}]
        value["schema_version"] = 2
        return value

    @model_validator(mode="after")
    def patch_names(self):
        if any(not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,63}", name) for name in self.patches.values()):
            raise ValueError("Patch names must be OpenFOAM identifiers")
        ids = [op.id for op in self.operations] + [asset.id for asset in self.assets]
        if len(set(ids)) != len(ids):
            raise ValueError("Geometry asset and operation IDs must be unique")
        if self.source and any(operation.type not in BODY_OPERATIONS for operation in self.operations):
            raise ValueError('Source documents construct primitives in source; only body operations may follow it')
        if self.source and any(asset.format not in {'step', 'stp', 'brep', 'iges', 'igs'} for asset in self.assets):
            raise ValueError('CAD source accepts solid CAD inputs; triangle assets use inspection/placement mode')
        return self


class OperationGraph(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal[1] = 1
    operations: list[Operation] = Field(default_factory=list, max_length=100)

    @property
    def operation_ids(self):
        return [operation.id for operation in self.operations]


class GeometryCommand(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    mode: Literal['open', 'operation', 'settings', 'source', 'undo', 'redo', 'commit', 'adopt']
    session_id: str | None = Field(None, pattern=r'^gs_[a-f0-9]{32}$')
    version: int | None = Field(None, ge=1)
    operation: Operation | None = None
    spec: ModelSpec | None = None
    revision: str | None = Field(None, pattern=r'^r[0-9]{6}$')
    base_revision: str | None = Field(None, pattern=r'^r[0-9]{6}$')
    source_code: str | None = Field(None, max_length=64000)
    source_parameters: dict[str, SourceParameter] = Field(default_factory=dict, max_length=100)

    @model_validator(mode='after')
    def scope(self):
        if self.mode == 'open':
            if self.session_id is not None or self.version is not None:
                raise ValueError('Open creates a new draft; do not provide an existing session')
        elif self.session_id is None or self.version is None:
            raise ValueError('Geometry editing requires an exact session and version')
        for name, mode in [('operation', 'operation'), ('spec', 'settings'), ('revision', 'adopt'), ('source_code', 'source')]:
            if (getattr(self, name) is not None) != (self.mode == mode):
                raise ValueError(f'{name} is required only for {mode}')
        if self.mode != 'open' and self.base_revision is not None:
            raise ValueError('An existing session owns its base revision')
        if self.mode != 'source' and self.source_parameters:
            raise ValueError('Source parameters belong to the source command')
        if self.mode == 'source':
            SOURCE_ENGINE.validate_source(self.source_code)
        return self


GeometryDocument = ModelSpec


def legacy_sources(case: Path):
    candidates = {}
    def candidate(relative, kind, units):
        path = safe_case_file(case, relative)
        if path.suffix.lower() not in {'.step', '.stp', '.brep', '.iges', '.igs', '.stl'} or not path.is_file(): return
        if path.stat().st_size > 250 * 1024**2: return
        key = path.relative_to(case).as_posix()
        candidates[key] = {'id': key, 'label': path.name, 'kind': kind, 'bytes': path.stat().st_size,
                           'sha256': hashlib.sha256(path.read_bytes()).hexdigest(), 'format': path.suffix[1:].lower(), 'units': units}
    freecad = case / '.prepfoam/freecad'
    state = freecad / 'revision-state.json'
    if state.is_file():
        revision = read_json(state).get('current_revision_id', '')
        if re.fullmatch(r'r[A-Za-z0-9_-]{1,80}', revision):
            for filename in ('model.step', 'model.brep'):
                candidate(f'.prepfoam/freecad/revisions/{revision}/exports/{filename}', 'current CAD export', 'mm')
    source_ref = freecad / 'source-ref.json'
    if source_ref.is_file():
        reference = read_json(source_ref)
        candidate(reference.get('relative_path', ''), 'original CAD source; later edits may be absent', 'mm')
    manifest = freecad / 'manifest.json'
    if manifest.is_file():
        for body in read_json(manifest).get('bodies', []):
            if body.get('stl_path'): candidate(body['stl_path'], 'saved body surface; triangle editing only', 'm')
    for path in sorted((case / 'geometry').glob('*.stl'))[:50]:
        candidate(path.relative_to(case).as_posix(), 'saved body surface; triangle editing only', 'm')
    return list(candidates.values())


class GeometryRevisionManifest(BaseModel):
    model_config = ConfigDict(extra="allow", allow_inf_nan=False)
    schema_version: int = Field(2, ge=1)
    revision: str = Field(pattern=r"^r[0-9]{6}$")
    parent_revision: str | None = None
    adapter: str
    source_format: str
    geometry_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    artifact_hashes: dict[str, str]
    units: Literal["m", "mm", "cm"]
    export_units: str = "m"
    coordinate_system: str = "right-handed"
    solid_count: int = Field(ge=0)
    face_count: int = Field(ge=0)
    watertight: bool
    validation_report: dict
    commit_scope: Literal['surface-checked', 'inspection'] = 'surface-checked'
    patches: list[dict] = Field(default_factory=list)
    impact: dict | None = None


def geometry_commit_scope(validation: dict, bodies: list[dict]):
    if validation.get('status') == 'passed':
        return 'surface-checked'
    # Reference surfaces need not enclose a volume; retaining them must never
    # qualify them for the separate CFD mesh adapter.
    if (bodies and all(body.get('source_kind') == 'mesh' for body in bodies)
            and validation.get('status') == 'failed'
            and validation.get('empty') is False and validation.get('invalid_faces') == 0
            and validation.get('errors')
            and set(validation['errors']) <= {'Export surface is not watertight', 'Surface normals are inconsistent'}):
        return 'inspection'
    return None



class GeometryEditorAdapter(Protocol):
    id: str
    def get_capabilities(self) -> dict: ...
    def build(self, spec: dict, directory: Path) -> None: ...


class WorkerAdapter:
    def __init__(self, adapter_id: str, python: str):
        self.id, self.python = adapter_id, python

    def run(self, arguments: list[str], timeout: int = 180):
        try:
            process = subprocess.run([self.python, str(WORKER), "--adapter", self.id, *arguments], capture_output=True, text=True, timeout=timeout,
                                     env={**os.environ, 'OPENBLAS_NUM_THREADS': '1', 'OMP_NUM_THREADS': '1', 'MKL_NUM_THREADS': '1'})
        except (OSError, subprocess.TimeoutExpired) as error:
            raise HTTPException(503, {"stage": "geometry_kernel", "message": str(error)}) from error
        if process.returncode:
            raise HTTPException(422, {"stage": "geometry_kernel", "message": process.stderr[-2500:] or process.stdout[-2500:]})
        return json.loads(process.stdout.strip().splitlines()[-1])

    def get_capabilities(self):
        try:
            return self.run(["--capabilities"], timeout=20)
        except HTTPException as error:
            return {"adapter": self.id, "available": False, "operations": [], "reason": str(error.detail)}

    def build(self, spec: dict, directory: Path):
        write_json(directory / "input.json", spec)
        self.run(["--input", str(directory / "input.json"), "--output", str(directory)])


def adapters():
    return {"build123d": WorkerAdapter("build123d", settings.prepfoam_build123d_python)}


def write_json(path: Path, data: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".studio-", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as stream:
            json.dump(data, stream, indent=2, allow_nan=False)
            stream.flush()
            os.fsync(stream.fileno())
        Path(name).replace(path)
    finally:
        Path(name).unlink(missing_ok=True)


def read_json(path: Path):
    try:
        return json.loads(path.read_text())
    except (OSError, json.JSONDecodeError) as error:
        raise HTTPException(422, {"stage": "geometry_artifact", "message": f"Invalid/missing artifact {path.name}"}) from error


def read_source_text(case: Path, directory: Path, spec: dict):
    if not spec.get('source'):
        return None
    source = CADSource.model_validate(spec['source'])
    path = safe_case_file(case, (directory / source.file).relative_to(case).as_posix())
    try:
        content = path.read_bytes()
        if hashlib.sha256(content).hexdigest() != source.sha256:
            raise HTTPException(409, 'CAD source artifact changed')
        return content.decode('utf-8')
    except (OSError, UnicodeError) as error:
        raise HTTPException(422, 'CAD source artifact is missing or unreadable') from error


def studio_root(case: Path):
    return safe_case_file(case, "geometry")


def active(case: Path):
    file = studio_root(case) / "active.json"
    return read_json(file) if file.is_file() else {"revision": None, "geometry_hash": None}


def session_dir(case: Path, session_id: str):
    if not re.fullmatch(r"gs_[a-f0-9]{32}", session_id):
        raise HTTPException(400, "Invalid Geometry Session ID")
    directory = safe_case_file(case, f"geometry/sessions/{session_id}")
    if not directory.is_dir():
        raise HTTPException(404, "Geometry Session not found")
    return directory


def revision_dir(case: Path, revision: str):
    if not re.fullmatch(r"r[0-9]{6}", revision):
        raise HTTPException(400, "Invalid geometry revision")
    path = safe_case_file(case, f"geometry/revisions/{revision}")
    if not path.is_dir():
        raise HTTPException(404, "Geometry revision not found")
    return path


def session_catalog(case: Path):
    root = studio_root(case) / 'sessions'
    rows = []
    for directory in root.iterdir() if root.is_dir() else ():
        if not re.fullmatch(r'gs_[a-f0-9]{32}', directory.name):
            continue
        path = session_dir(case, directory.name) / 'session.json'
        try:
            state = read_json(path)
            history = state['history']
            rows.append({key: state.get(key) for key in ('session_id', 'case_id', 'version', 'status', 'base_revision', 'committed_revision')} | {
                'updated_at': state.get('updated_at', path.stat().st_mtime),
                'label': history[state['cursor']]['label'], 'edits': len(history) - 1,
                'base_is_current': state.get('base_revision') == active(case).get('revision'),
                'bytes': sum(p.stat().st_size for p in directory.rglob('*') if p.is_file()),
            })
        except (HTTPException, KeyError, IndexError, TypeError, OSError):
            rows.append({'session_id': directory.name, 'status': 'unreadable', 'recoverable': False})
    return sorted(rows, key=lambda row: row.get('updated_at', 0), reverse=True)


class GeometrySession:
    def __init__(self, case: Path, session_id: str, *, require_open: bool = True):
        self.case, self.directory = case, session_dir(case, session_id)
        self.state = read_json(self.directory / "session.json")
        if require_open and self.state["status"] != "open":
            raise HTTPException(409, "Geometry Session is closed")
        migrated_document_id = "gd_" + hashlib.sha256((str(case) + ":" + session_id).encode()).hexdigest()[:32]
        for entry in self.state["history"]:
            entry["spec"].setdefault("document_id", migrated_document_id)
            entry["spec"] = ModelSpec.model_validate(entry["spec"]).model_dump(mode="json", exclude_none=True)

    @property
    def spec(self):
        return self.state["history"][self.state["cursor"]]["spec"]

    @property
    def draft(self):
        return self.directory / f"draft-{self.state['cursor']:04d}"

    def check_version(self, version: int):
        if version != self.state["version"]:
            raise HTTPException(409, "Geometry draft changed; refresh before applying")

    def persist(self):
        self.state["version"] += 1
        self.state["updated_at"] = time.time()
        self.snapshot_artifacts()
        write_json(self.directory / "session.json", self.state)

    def snapshot_artifacts(self):
        files = [name for name in DISPLAY_ARTIFACTS if (self.draft / name).is_file()]
        hashes = {name: hashlib.sha256((self.draft / name).read_bytes()).hexdigest() for name in files}
        identity = hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()
        versions = self.state.setdefault("artifact_versions", {})
        versions[str(self.state["version"])] = identity
        self.state.setdefault('artifact_metadata', {})[str(self.state['version'])] = {
            'document_id': self.spec['document_id'], 'spec_hash': self.spec_hash(self.spec)}
        target = self.directory / "artifacts" / identity
        if target.exists():
            return
        target.parent.mkdir(exist_ok=True)
        stage = Path(tempfile.mkdtemp(prefix=".artifacts-", dir=target.parent))
        try:
            for name in files:
                shutil.copy2(self.draft / name, stage / name)
            stage.replace(target)
        finally:
            if stage.exists():
                shutil.rmtree(stage)

    def artifact_path(self, name: str, version: int) -> Path:
        if name not in DISPLAY_ARTIFACTS:
            raise HTTPException(400, "Unsupported artifact")
        identity = self.state.get("artifact_versions", {}).get(str(version))
        if not identity:
            raise HTTPException(409, "Unknown geometry artifact version; refresh the session")
        path = safe_case_file(self.case, f"geometry/sessions/{self.state['session_id']}/artifacts/{identity}/{name}")
        if not path.is_file():
            raise HTTPException(404, "Artifact unavailable for this version and adapter")
        return path

    @staticmethod
    def spec_hash(spec: dict) -> str:
        return hashlib.sha256(json.dumps(spec, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

    def preview(self):
        return read_json(self.draft / "preview.json") if (self.draft / "preview.json").is_file() else {"points": [], "triangles": [], "bodies": [], "faces": [], "edges": []}

    def entities(self):
        path = self.draft / 'entity-map.json'
        return read_json(path) if path.is_file() else self.preview()

    def response(self):
        preview = self.entities()
        patch_map_path = self.draft / "patch-map.json"
        patch_map = read_json(patch_map_path) if patch_map_path.is_file() else {"patches": []}
        groups = geometry_groups(self.spec, preview, patch_map)
        counts = {key + '_count': preview.get(key + '_count', len(preview.get(plural, []))) for key, plural in [('point', 'points'), ('triangle', 'triangles')]}
        entities = {key: value for key, value in preview.items() if key not in {'points', 'triangles', 'triangle_face_ids'}}
        validation = read_json(self.draft / 'validation.json') if (self.draft / 'validation.json').is_file() else {'status': 'empty', 'errors': ['Create or load geometry']}
        comparison = None
        fingerprints_path = self.draft / 'geometry-fingerprints.json'
        if fingerprints_path.is_file():
            fingerprints = read_json(fingerprints_path)
            base = read_json(revision_dir(self.case, self.state['base_revision']) / 'manifest.json') if self.state['base_revision'] else {}
            current = {**fingerprints, 'body_count': len(preview['bodies']), 'solid_count': validation.get('solid_count', len(preview['bodies'])), 'groups': groups,
                       'geometry_hash': hashlib.sha256(json.dumps({key: fingerprints[key] for key in ('shape_hash', 'discretization_hash', 'semantic_hash')}, sort_keys=True).encode()).hexdigest(),
                       'parameters': geometry_parameters(self.spec, self.spec['units'])}
            comparison = {**revision_impact(base, current, base_revision=self.state['base_revision']),
                          'before': {'bounds': base.get('bounds'), 'units': base.get('units'), 'volume': base.get('validation_report', {}).get('volume')},
                          'after': {'bounds': validation.get('bounds'), 'units': self.spec['units'], 'volume': validation.get('volume')}}
        state = {key: value for key, value in self.state.items() if key not in {'history', 'artifact_versions', 'artifact_metadata', 'working_directory'}}
        source_text = read_source_text(self.case, self.draft, self.spec)
        return {**state, 'spec': self.spec, 'source_text': source_text, 'preview': {**entities, **counts}, 'validation': validation,
                'commit_scope': geometry_commit_scope(validation, preview.get('bodies', [])),
                'comparison': comparison, 'groups': groups, 'history': [item['label'] for item in self.state['history']],
                'can_undo': self.state['cursor'] > 0, 'can_redo': self.state['cursor'] < len(self.state['history']) - 1,
                'compute': self.state.get('last_compute', {'stage': 'idle'})}

    def apply(self, spec: dict, label: str):
        spec = ModelSpec.model_validate(spec).model_dump(mode="json", exclude_none=True)
        spec_hash = self.spec_hash(spec)
        for index, item in enumerate(self.state["history"]):
            source = self.directory / f"draft-{index:04d}"
            if source.is_dir() and self.spec_hash(item["spec"]) == spec_hash:
                new_cursor = self.state["cursor"] + 1
                destination = self.directory / f"draft-{new_cursor:04d}"
                # An undo branch can reuse the very next draft; stage it before replacement.
                cached = Path(tempfile.mkdtemp(prefix=".cached-", dir=self.directory))
                try:
                    shutil.copytree(source, cached, dirs_exist_ok=True)
                    if destination.exists():
                        shutil.rmtree(destination)
                    cached.replace(destination)
                finally:
                    if cached.exists():
                        shutil.rmtree(cached)
                self.state["history"] = self.state["history"][:new_cursor] + [{"label": label + " (cached)", "spec": spec}]
                self.state["cursor"] = new_cursor
                self.state.pop("committed_revision", None)
                self.state["last_compute"] = {"stage": "cached", "spec_hash": spec_hash}
                self.persist()
                return self.response()
        self.state["last_compute"] = {"stage": "rebuilding", "spec_hash": spec_hash}
        stage = Path(tempfile.mkdtemp(prefix=".draft-", dir=self.directory))
        try:
            if self.state["adapter"] == "build123d" and self.spec.get("patches"):
                write_json(stage / "previous-topology.json", {"spec": self.spec, "faces": self.entities()["faces"]})
            source_files = spec.get('assets', []) + ([spec['source']] if spec.get('source') else [])
            for asset in source_files:
                source = self.directory / "assets" / asset["file"]
                if not source.is_file():
                    raise HTTPException(404, "Geometry source asset not found")
                if asset.get("sha256") and hashlib.sha256(source.read_bytes()).hexdigest() != asset["sha256"]:
                    raise HTTPException(409, "Geometry source asset changed")
                shutil.copy2(source, stage / asset["file"])
            if spec.get("operations") or spec.get("assets") or spec.get("source"):
                if spec.get('source') and not adapters()[self.state['adapter']].get_capabilities().get('source_available'):
                    raise HTTPException(503, 'Configured worker cannot interpret CAD source with POSIX resource controls')
                adapters()[self.state["adapter"]].build(spec, stage)
            else:
                write_json(stage / "model-spec.json", spec)
            spec = ModelSpec.model_validate(read_json(stage / "model-spec.json")).model_dump(mode="json", exclude_none=True)
            new_cursor = self.state["cursor"] + 1
            destination = self.directory / f"draft-{new_cursor:04d}"
            if destination.exists():
                shutil.rmtree(destination)
            stage.replace(destination)
            self.state["history"] = self.state["history"][:new_cursor] + [{"label": label, "spec": spec}]
            self.state["cursor"] = new_cursor
            self.state.pop("committed_revision", None)
            self.state["last_compute"] = {"stage": "complete", "spec_hash": spec_hash}
            self.persist()
        finally:
            if stage.exists():
                shutil.rmtree(stage)
        return self.response()

    def operation_spec(self, operation: Operation):
        if self.spec.get('source') and operation.type not in BODY_OPERATIONS:
            raise HTTPException(422, 'Add primitives in the construction source; body operations may follow it')
        spec = json.loads(json.dumps(self.spec))
        op = operation.model_dump(mode="json", exclude_none=True)
        existing = {item["id"] for item in spec["operations"]} | {item["id"] for item in spec.get("assets", [])} | {body['id'] for body in self.entities()['bodies']}
        if op["id"] in existing:
            raise HTTPException(422, "Operation ID already exists")
        if op["type"] in {"union", "cut", "intersection"} and not set(op["operands"]).issubset({body["id"] for body in self.entities()["bodies"]}):
            raise HTTPException(422, "Select current solid operands")
        if op["type"] in {"translate", "rotate", "scale", "clean", "remove"} and op["target"] not in {body["id"] for body in self.entities()["bodies"]}:
            raise HTTPException(422, "Select a current solid target")
        spec["operations"].append(op)
        return spec

    def operation(self, operation: Operation):
        return self.apply(self.operation_spec(operation), operation.type + ' ' + operation.id)

    def settings_spec(self, requested: ModelSpec):
        current = ModelSpec.model_validate(self.spec)
        graph = lambda spec: [(item.type, item.id, item.target, tuple(item.operands)) for item in spec.operations]
        if graph(requested) != graph(current):
            raise HTTPException(422, 'Settings cannot replace modeling history; use an operation or Load')
        if requested.assets != current.assets or requested.document_id != current.document_id:
            raise HTTPException(422, 'Settings cannot replace source assets or document identity; use Import')
        source_identity = lambda source: source.model_dump(exclude={'parameters'}) if source else None
        if source_identity(requested.source) != source_identity(current.source):
            raise HTTPException(422, 'Changing CAD source requires its separately reviewed source command')
        if current.source and requested.units != current.units:
            raise HTTPException(422, 'CAD source literals use document units; change source and units together through a reviewed source revision')
        if (requested.operations != current.operations or requested.units != current.units or requested.source != current.source) and requested.patches != current.patches:
            raise HTTPException(422, 'Change geometry first, then assign the current faces')
        if not set(requested.patches).issubset({face['id'] for face in self.entities()['faces']}):
            raise HTTPException(422, 'Patch map references obsolete faces')
        return requested.model_dump(mode='json', exclude_none=True)

    def source_spec(self, code, parameters, tolerance=None):
        try:
            SOURCE_ENGINE.validate_source(code)
        except (SOURCE_ENGINE.SourceError, SyntaxError) as error:
            raise HTTPException(422, {'stage': 'source_validation', 'message': str(error)}) from error
        digest = hashlib.sha256(code.encode('utf-8')).hexdigest()
        spec = json.loads(json.dumps(self.spec))
        if not spec.get('source'):
            spec['operations'] = []
        if tolerance is not None:
            spec['tolerance'] = tolerance
        spec['source'] = {'language': 'build123d-safe-v1', 'file': 'source-' + digest + '.cad.py', 'sha256': digest, 'parameters': parameters}
        try:
            return ModelSpec.model_validate(spec).model_dump(mode='json', exclude_none=True)
        except ValidationError as error:
            raise HTTPException(422, {'stage': 'source_validation', 'message': str(error)}) from error

    def apply_source(self, code, parameters, tolerance=None):
        if not adapters()[self.state['adapter']].get_capabilities().get('source_available'):
            raise HTTPException(503, 'Configured worker cannot run bounded CAD source with POSIX resource controls')
        spec = self.source_spec(code, parameters, tolerance)
        source = spec['source']
        assets = self.directory / 'assets'; assets.mkdir(exist_ok=True)
        target = safe_case_file(self.case, f"geometry/sessions/{self.state['session_id']}/assets/{source['file']}")
        if target.exists():
            if hashlib.sha256(target.read_bytes()).hexdigest() != source['sha256']:
                raise HTTPException(409, 'Stored CAD source changed')
        else:
            fd, name = tempfile.mkstemp(prefix='.source-', dir=assets)
            try:
                with os.fdopen(fd, 'wb') as stream:
                    stream.write(code.encode('utf-8')); stream.flush(); os.fsync(stream.fileno())
                Path(name).replace(target)
            finally:
                Path(name).unlink(missing_ok=True)
        return self.apply(spec, 'Build CAD source')

    def undo_redo(self, delta: int):
        cursor = self.state["cursor"] + delta
        if not 0 <= cursor < len(self.state["history"]):
            raise HTTPException(409, "No history entry in that direction")
        self.state["cursor"] = cursor
        self.state.pop("committed_revision", None)
        self.persist()
        return self.response()

    def commit(self):
        validation = read_json(self.draft / "validation.json")
        preview = self.entities()
        commit_scope = geometry_commit_scope(validation, preview.get('bodies', []))
        if commit_scope is None:
            raise HTTPException(422, {"stage": "geometry_validation", "message": "Cannot commit invalid geometry", "validation": validation})
        if active(self.case)["revision"] != self.state["base_revision"]:
            raise HTTPException(409, "Active geometry changed since this session opened")
        root = studio_root(self.case)
        revisions = root / "revisions"
        revisions.mkdir(exist_ok=True)
        number = max([int(p.name[1:]) for p in revisions.iterdir() if re.fullmatch(r"r[0-9]{6}", p.name)], default=0) + 1
        revision = f"r{number:06d}"
        destination = revisions / revision
        stage = Path(tempfile.mkdtemp(prefix=".revision-", dir=revisions))
        try:
            artifacts = ["model-spec.json", "preview.json", "validation.json", "surface.stl", "patch-map.json"]
            artifacts += [body["surface_artifact"] for body in preview["bodies"] if body.get("surface_artifact")]
            artifacts += [p.name for p in self.draft.glob("model.*") if p.name != "model-spec.json"]
            artifacts += [asset["file"] for asset in self.spec.get("assets", [])]
            if self.spec.get('source'):
                artifacts.append(self.spec['source']['file'])
            if (self.draft / 'geometry-fingerprints.json').is_file():
                artifacts.append('geometry-fingerprints.json')
            if (self.draft / 'entity-map.json').is_file():
                artifacts.append('entity-map.json')
            hashes = {}
            for name in set(artifacts):
                shutil.copy2(self.draft / name, stage / name)
                hashes[name] = hashlib.sha256((stage / name).read_bytes()).hexdigest()
            fingerprints_path = self.draft / 'geometry-fingerprints.json'
            fingerprints = read_json(fingerprints_path) if fingerprints_path.is_file() else {}
            hash_inputs = {key: fingerprints[key] for key in ('shape_hash', 'discretization_hash', 'semantic_hash')} if fingerprints else hashes
            geometry_hash = hashlib.sha256(json.dumps(hash_inputs, sort_keys=True).encode()).hexdigest()
            patch_map = read_json(self.draft / "patch-map.json")
            manifest = {"schema_version": 2, "revision": revision, "parent_revision": self.state["base_revision"], "adapter": self.state["adapter"], "source_format": "build123d" if self.state["adapter"] == "build123d" else self.state["adapter"], "assets": self.spec.get("assets", []), "units": self.spec["units"], "export_units": "m", "coordinate_system": "right-handed", "geometry_hash": geometry_hash, "artifact_hashes": hashes, "tessellation_tolerance": self.spec["tolerance"], "tessellation_semantics": "chord-height" if self.state["adapter"] in {"build123d", "usd-brep"} else "target-edge-size; minimum extent/100", "body_count": len(preview["bodies"]), "solid_count": validation.get("solid_count", len(preview["bodies"])), "face_count": len(preview["faces"]), "watertight": validation["watertight"], "bounds": validation["bounds"], "validation_report": validation, "patches": patch_map["patches"], "parameters": geometry_parameters(self.spec, self.spec["units"]), "groups": geometry_groups(self.spec, preview, patch_map)}
            parent_manifest = None
            manifest['commit_scope'] = commit_scope
            manifest.update(fingerprints)
            manifest['schema_version'] = 3
            manifest['fingerprint_source'] = 'geometry-components-v1' if fingerprints else 'legacy-artifacts'
            if self.state["base_revision"]:
                parent_path = revisions / self.state["base_revision"] / "manifest.json"
                if parent_path.is_file():
                    parent_manifest = read_json(parent_path)
            manifest["impact"] = revision_impact(parent_manifest, manifest, base_revision=self.state["base_revision"])
            manifest = GeometryRevisionManifest.model_validate(manifest).model_dump(mode="json")
            write_json(stage / "manifest.json", manifest)
            stage.replace(destination)
            exports = root / "exports" / revision
            exports.mkdir(parents=True)
            for name in ("surface.stl", "patch-map.json", "model.glb"):
                if (destination / name).is_file():
                    shutil.copy2(destination / name, exports / name)
            self.state["committed_revision"] = revision
            self.persist()
            return {**manifest, "session": self.response()}
        finally:
            if stage.exists():
                shutil.rmtree(stage)


def open_session(case: Path, case_id: str, adapter: str, base_revision: str | None, *, blank: bool = False):
    if adapter not in adapters():
        raise HTTPException(422, "Unknown geometry adapter")
    capability = adapters()[adapter].get_capabilities()
    if not capability["available"]:
        raise HTTPException(503, {"stage": "geometry_adapter_unavailable", "message": capability["reason"]})
    current = active(case)["revision"]
    if base_revision != current:
        raise HTTPException(409, "Active geometry revision changed; refresh before opening")
    session_id = "gs_" + uuid4().hex
    directory = safe_case_file(case, f"geometry/sessions/{session_id}")
    directory.mkdir(parents=True)
    spec = ModelSpec().model_dump(mode="json")
    rebuild_legacy = False
    if current and not blank:
        manifest = read_json(revision_dir(case, current) / "manifest.json")
        spec = ModelSpec.model_validate(read_json(revision_dir(case, current) / "model-spec.json")).model_dump(mode="json", exclude_none=True)
        if manifest["adapter"] != adapter:
            if manifest["adapter"] not in {"occ", "cadquery", "usd-brep"}:
                raise HTTPException(409, "Active geometry revision requires an unavailable authoring adapter")
            rebuild_legacy = True
        else:
            shutil.copytree(revision_dir(case, current), directory / "draft-0000")
            for asset in spec.get("assets", []) + ([spec["source"]] if spec.get("source") else []):
                source_asset = asset["file"]
                (directory / "assets").mkdir(exist_ok=True)
                shutil.copy2(directory / "draft-0000" / source_asset, directory / "assets" / source_asset)
    write_json(directory / "session.json", {"session_id": session_id, "case_id": case_id, "case_path": str(case), "working_directory": str(directory), "adapter": adapter, "base_revision": current, "status": "open", "created_at": time.time(), "updated_at": time.time(), "version": 1, "cursor": 0, "history": [{"label": "Open session", "spec": spec}], "capabilities": capability})
    studio = GeometrySession(case, session_id)
    if rebuild_legacy:
        return studio.apply(spec, "Rebuild active revision with build123d")
    studio.snapshot_artifacts()
    write_json(directory / "session.json", studio.state)
    return studio.response()


def import_revision(case: Path, revision: str, expected: str | None):
    with case_lock(case):
        check_idle(case)
        if active(case)["revision"] != expected:
            raise HTTPException(409, "Active geometry changed; refresh before importing")
        directory = revision_dir(case, revision)
        manifest = read_json(directory / "manifest.json")
        previous_revision = active(case).get("revision")
        previous_manifest = None
        if previous_revision:
            previous_path = revision_dir(case, previous_revision) / "manifest.json"
            if previous_path.is_file():
                previous_manifest = read_json(previous_path)
        for name, digest in manifest["artifact_hashes"].items():
            target = safe_case_file(case, f"geometry/revisions/{revision}/{name}")
            if not target.is_file() or hashlib.sha256(target.read_bytes()).hexdigest() != digest:
                raise HTTPException(409, f"Geometry artifact changed: {name}")
        changed = active(case).get("geometry_hash") != manifest["geometry_hash"]
        stale = changed or active(case).get('mesh_stale', False)
        impact = revision_impact(previous_manifest, manifest, base_revision=previous_revision)
        write_json(studio_root(case) / "active.json", {"revision": revision, "geometry_hash": manifest["geometry_hash"], "mesh_stale": stale,
                   "mesh_requires_regeneration": stale or not (case / 'constant/polyMesh/points').is_file(), 'impact': impact})
        return {"revision": revision, "mesh_stale": stale, "impact": impact}
