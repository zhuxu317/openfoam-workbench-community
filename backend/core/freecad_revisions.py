from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile
from typing import Iterator, Literal

from pydantic import BaseModel, ConfigDict

from core.freecad_geometry import (
    CadPatchManifest,
    FREECAD_MANIFEST,
    FREECAD_ENTITY_NAMES,
    FREECAD_PATCH_MANIFEST,
    FREECAD_MODEL_SPEC,
    FREECAD_RELATIVE,
    FREECAD_SOURCE_REF,
    CadSourceRef,
    CadEntityNames,
    load_entity_names,
    load_source_ref,
    load_freecad_manifest,
    load_patch_manifest,
    patch_diagnostics,
    source_ref_for_path,
    validate_entity_names,
)


REVISION_SCHEMA_VERSION = 1
REVISION_ROOT = FREECAD_RELATIVE / "revisions"
REVISION_STATE = FREECAD_RELATIVE / "revision-state.json"
Actor = Literal["user", "AI", "external_freecad", "system"]


class RevisionConflictError(ValueError):
    pass


class RevisionNotFoundError(ValueError):
    pass


class RevisionOperation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    type: str
    parameters: dict


def _atomic_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(payload, stream, ensure_ascii=False, indent=2, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        Path(temporary).replace(path)
    except Exception:
        Path(temporary).unlink(missing_ok=True)
        raise


@contextmanager
def geometry_lock(case_dir: Path) -> Iterator[None]:
    lock_path = case_dir / FREECAD_RELATIVE / ".revision.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+") as stream:
        fcntl.flock(stream.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


def load_revision_state(case_dir: Path) -> dict:
    path = case_dir / REVISION_STATE
    if not path.is_file():
        return {"schema_version": REVISION_SCHEMA_VERSION, "current_revision_id": None, "redo_stack": []}
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"invalid FreeCAD revision state: {path}") from exc
    if state.get("schema_version") != REVISION_SCHEMA_VERSION:
        raise ValueError(f"unsupported FreeCAD revision state: {path}")
    if not isinstance(state.get("redo_stack", []), list):
        raise ValueError(f"invalid FreeCAD redo stack: {path}")
    return state


def current_revision_id(case_dir: Path) -> str | None:
    return load_revision_state(case_dir).get("current_revision_id")


def _revision_dir(case_dir: Path, revision_id: str) -> Path:
    if not revision_id or not revision_id.startswith("r") or any(part in revision_id for part in ("/", "\\", "..")):
        raise RevisionNotFoundError("invalid geometry revision ID")
    path = case_dir / REVISION_ROOT / revision_id
    if not path.is_dir():
        raise RevisionNotFoundError(f"geometry revision not found: {revision_id}")
    return path


def _artifact_hash(directory: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(item for item in directory.rglob("*") if item.is_file() and item.name != "revision.json"):
        digest.update(path.relative_to(directory).as_posix().encode())
        digest.update(b"\0")
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
    return digest.hexdigest()


def _copy_active_to_stage(
    case_dir: Path, stage: Path, entity_names: CadEntityNames | None = None,
) -> None:
    manifest = load_freecad_manifest(case_dir)
    freecad_dir = case_dir / FREECAD_RELATIVE
    shutil.copy2(case_dir / FREECAD_MANIFEST, stage / "manifest.json")
    shutil.copy2(freecad_dir / "model.FCStd", stage / "model.FCStd")
    _atomic_json(stage / "source-ref.json", load_source_ref(case_dir).model_dump(mode="json"))
    _atomic_json(
        stage / "entity-names.json",
        (entity_names or load_entity_names(case_dir)).model_dump(mode="json"),
    )
    transforms = freecad_dir / "transforms.json"
    if transforms.is_file():
        shutil.copy2(transforms, stage / "transforms.json")
    else:
        _atomic_json(stage / "transforms.json", {
            body["name"]: body.get("transform", {}) for body in manifest["bodies"]
        })
    model_spec = case_dir / FREECAD_MODEL_SPEC
    if model_spec.is_file():
        shutil.copy2(model_spec, stage / "model-spec.json")
    else:
        _atomic_json(stage / "model-spec.json", {"schema_version": 1, "primitives": [], "operations": []})
    geometry = stage / "geometry"
    geometry.mkdir()
    for body in manifest["bodies"]:
        source = case_dir / str(body["stl_path"])
        if not source.is_file() or not source.resolve().is_relative_to(case_dir.resolve()):
            raise ValueError(f"missing active FreeCAD body artifact: {body['name']}")
        shutil.copy2(source, geometry / source.name)
    faces = freecad_dir / "faces"
    if faces.is_dir():
        shutil.copytree(faces, stage / "faces")
    exports = freecad_dir / "exports"
    if exports.is_dir():
        shutil.copytree(exports, stage / "exports")


def _copy_worker_to_stage(
    case_dir: Path,
    worker_output: Path,
    stage: Path,
    transforms: dict,
    source_ref: CadSourceRef | None,
    entity_names: CadEntityNames | None,
) -> None:
    for filename in ("manifest.json", "model.FCStd"):
        source = worker_output / filename
        if not source.is_file():
            raise ValueError(f"FreeCAD worker output is missing {filename}")
        shutil.copy2(source, stage / filename)
    shutil.copytree(worker_output / "geometry", stage / "geometry")
    if (worker_output / "faces").is_dir():
        shutil.copytree(worker_output / "faces", stage / "faces")
    _atomic_json(stage / "transforms.json", transforms)
    _atomic_json(stage / "source-ref.json", (source_ref or load_source_ref(case_dir)).model_dump(mode="json"))
    manifest = json.loads((stage / "manifest.json").read_text(encoding="utf-8"))
    known = {str(body.get("entity_id") or "") for body in manifest.get("bodies", [])}
    known_faces = {
        str(face.get("face_id") or "")
        for body in manifest.get("bodies", [])
        for face in body.get("faces", [])
    }
    current_names = entity_names or load_entity_names(case_dir)
    _atomic_json(stage / "entity-names.json", CadEntityNames(
        names={key: value for key, value in current_names.names.items() if key in known},
        face_names={key: value for key, value in current_names.face_names.items() if key in known_faces},
    ).model_dump(mode="json"))
    model_spec = worker_output / "model-spec.json"
    if model_spec.is_file():
        shutil.copy2(model_spec, stage / "model-spec.json")
    else:
        _atomic_json(stage / "model-spec.json", {"schema_version": 1, "primitives": [], "operations": []})
    exports = stage / "exports"
    for filename in ("model.step", "model.brep"):
        source = worker_output / filename
        if source.is_file():
            exports.mkdir(exist_ok=True)
            shutil.copy2(source, exports / filename)


def _validate_stage(stage: Path, patch_manifest: CadPatchManifest) -> dict:
    manifest = json.loads((stage / "manifest.json").read_text(encoding="utf-8"))
    entity_names = CadEntityNames.model_validate_json((stage / "entity-names.json").read_text(encoding="utf-8"))
    validate_entity_names(manifest, entity_names)
    diagnostics = patch_diagnostics(manifest, patch_manifest)
    errors = []
    warnings = []
    for body in manifest.get("bodies", []):
        if body.get("closed") is False:
            errors.append(f"{body.get('name')}: shape is not closed")
        if body.get("valid") is False:
            errors.append(f"{body.get('name')}: shape is invalid")
        body_artifact = stage / "geometry" / Path(str(body.get("stl_path", ""))).name
        if not body_artifact.is_file():
            errors.append(f"{body.get('name')}: body STL is missing")
        for face in body.get("faces", []):
            face_artifact = stage / "faces" / Path(str(face.get("stl_path", ""))).name
            if not face_artifact.is_file():
                errors.append(f"{face.get('face_id')}: face STL is missing")
    if diagnostics["conflicts"]:
        errors.append("patch manifest contains conflicting face assignments")
    if diagnostics["unresolved_assignments"]:
        warnings.append("patch manifest contains unresolved face assignments")
    if diagnostics["ambiguous_rematches"]:
        warnings.append("patch manifest contains ambiguous face rematches")
    if diagnostics["unresolved_rematches"]:
        warnings.append("patch manifest contains unresolved face rematches")
    if diagnostics["unassigned_face_ids"]:
        warnings.append(f"{len(diagnostics['unassigned_face_ids'])} CAD faces are unassigned")
    return {
        "status": "failed" if errors else "passed",
        "errors": errors,
        "warnings": warnings,
        "patch_diagnostics": diagnostics,
        "patch_ready": diagnostics["ready"],
        "freecad_version": manifest.get("freecad_version"),
    }


def _next_revision_id(case_dir: Path, artifact_hash: str) -> str:
    root = case_dir / REVISION_ROOT
    root.mkdir(parents=True, exist_ok=True)
    numbers = []
    for path in root.glob("r[0-9][0-9][0-9][0-9][0-9][0-9]_*"):
        try:
            numbers.append(int(path.name[1:7]))
        except ValueError:
            continue
    return f"r{max(numbers, default=0) + 1:06d}_{artifact_hash[:12]}"


def _materialize(case_dir: Path, revision: Path) -> None:
    manifest = json.loads((revision / "manifest.json").read_text(encoding="utf-8"))
    freecad_dir = case_dir / FREECAD_RELATIVE
    geometry_dir = case_dir / ".prepfoam" / "geometry"
    freecad_dir.mkdir(parents=True, exist_ok=True)
    geometry_dir.mkdir(parents=True, exist_ok=True)
    try:
        previous = load_freecad_manifest(case_dir)
    except ValueError:
        previous = {"bodies": []}
    new_names = set()
    for source in (revision / "geometry").glob("*.stl"):
        temporary = geometry_dir / f".{source.name}.revision"
        shutil.copy2(source, temporary)
        temporary.replace(geometry_dir / source.name)
        new_names.add(source.name)
    for body in previous.get("bodies", []):
        old = geometry_dir / Path(str(body.get("stl_path") or "")).name
        if old.name not in new_names:
            old.unlink(missing_ok=True)
    faces_stage = freecad_dir / ".faces-revision"
    shutil.rmtree(faces_stage, ignore_errors=True)
    if (revision / "faces").is_dir():
        shutil.copytree(revision / "faces", faces_stage)
    faces_current = freecad_dir / "faces"
    shutil.rmtree(faces_current, ignore_errors=True)
    if faces_stage.is_dir():
        faces_stage.replace(faces_current)
    exports_stage = freecad_dir / ".exports-revision"
    shutil.rmtree(exports_stage, ignore_errors=True)
    if (revision / "exports").is_dir():
        shutil.copytree(revision / "exports", exports_stage)
    exports_current = freecad_dir / "exports"
    shutil.rmtree(exports_current, ignore_errors=True)
    if exports_stage.is_dir():
        exports_stage.replace(exports_current)
    revision_source_ref = revision / "source-ref.json"
    if revision_source_ref.is_file():
        source_ref = CadSourceRef.model_validate_json(revision_source_ref.read_text(encoding="utf-8"))
    else:
        legacy_sources = [path for path in (freecad_dir / "source").iterdir() if path.is_file()]
        if len(legacy_sources) != 1:
            raise ValueError("legacy FreeCAD revision has no unambiguous source artifact")
        source_ref = source_ref_for_path(case_dir, legacy_sources[0], "initial_import")
    _atomic_json(case_dir / FREECAD_SOURCE_REF, source_ref.model_dump(mode="json"))
    for filename, destination in (
        ("model.FCStd", freecad_dir / "model.FCStd"),
        ("manifest.json", case_dir / FREECAD_MANIFEST),
        ("transforms.json", freecad_dir / "transforms.json"),
        ("patches.json", case_dir / FREECAD_PATCH_MANIFEST),
        ("model-spec.json", case_dir / FREECAD_MODEL_SPEC),
    ):
        source = revision / filename
        temporary = destination.with_name(f".{destination.name}.revision")
        shutil.copy2(source, temporary)
        temporary.replace(destination)
    names_source = revision / "entity-names.json"
    names_destination = case_dir / FREECAD_ENTITY_NAMES
    if names_source.is_file():
        names = CadEntityNames.model_validate_json(names_source.read_text(encoding="utf-8"))
    else:
        names = CadEntityNames()
    _atomic_json(names_destination, names.model_dump(mode="json"))


def create_revision(
    case_dir: Path,
    *,
    operation: RevisionOperation,
    actor: Actor,
    patch_manifest: CadPatchManifest,
    worker_output: Path | None = None,
    transforms: dict | None = None,
    source_ref: CadSourceRef | None = None,
    entity_names: CadEntityNames | None = None,
    expected_parent: str | None = None,
    clear_redo: bool = True,
) -> dict:
    state = load_revision_state(case_dir)
    parent = state.get("current_revision_id")
    if expected_parent is not None and expected_parent != parent:
        raise RevisionConflictError(f"stale geometry revision: expected {expected_parent}, current {parent}")
    revision_root = case_dir / REVISION_ROOT
    revision_root.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=".revision-stage-", dir=revision_root))
    destination: Path | None = None
    try:
        if worker_output is None:
            _copy_active_to_stage(case_dir, stage, entity_names)
        else:
            _copy_worker_to_stage(
                case_dir, worker_output, stage, transforms or {}, source_ref, entity_names,
            )
        _atomic_json(stage / "patches.json", patch_manifest.model_dump(mode="json"))
        validation = _validate_stage(stage, patch_manifest)
        _atomic_json(stage / "validation.json", validation)
        if validation["status"] != "passed":
            raise ValueError("geometry revision validation failed: " + "; ".join(validation["errors"]))
        artifact_hash = _artifact_hash(stage)
        revision_id = _next_revision_id(case_dir, artifact_hash)
        active_source_ref = CadSourceRef.model_validate_json((stage / "source-ref.json").read_text(encoding="utf-8"))
        metadata = {
            "schema_version": REVISION_SCHEMA_VERSION,
            "revision_id": revision_id,
            "parent_revision_id": parent,
            "source_artifact": active_source_ref.relative_path,
            "source_sha256": active_source_ref.sha256,
            "operation": operation.model_dump(mode="json"),
            "actor": actor,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "input_artifact_hash": revision_metadata(case_dir, parent).get("output_artifact_hash") if parent else None,
            "output_artifact_hash": artifact_hash,
            "validation": validation,
        }
        _atomic_json(stage / "revision.json", metadata)
        destination = revision_root / revision_id
        if destination.exists():
            raise ValueError(f"geometry revision already exists: {revision_id}")
        stage.replace(destination)
        _materialize(case_dir, destination)
        next_state = {
            "schema_version": REVISION_SCHEMA_VERSION,
            "current_revision_id": revision_id,
            "redo_stack": [] if clear_redo else state.get("redo_stack", []),
        }
        _atomic_json(case_dir / REVISION_STATE, next_state)
        return metadata
    except Exception:
        if parent and destination is not None and destination.is_dir():
            try:
                _materialize(case_dir, _revision_dir(case_dir, parent))
                _atomic_json(case_dir / REVISION_STATE, state)
            except Exception:
                pass
        if destination is not None:
            shutil.rmtree(destination, ignore_errors=True)
        raise
    finally:
        shutil.rmtree(stage, ignore_errors=True)


def ensure_revision_baseline(case_dir: Path, actor: Actor = "system") -> dict:
    current = current_revision_id(case_dir)
    if current:
        return revision_metadata(case_dir, current)
    return create_revision(
        case_dir,
        operation=RevisionOperation(type="baseline_import", parameters={}),
        actor=actor,
        patch_manifest=load_patch_manifest(case_dir),
    )


def revision_metadata(case_dir: Path, revision_id: str | None) -> dict:
    if revision_id is None:
        return {}
    path = _revision_dir(case_dir, revision_id) / "revision.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"invalid geometry revision metadata: {revision_id}") from exc


def revision_artifact(case_dir: Path, revision_id: str, relative_path: str) -> Path:
    allowed = {"model.FCStd", "exports/model.step", "exports/model.brep", "source-ref.json"}
    if relative_path not in allowed:
        raise RevisionNotFoundError("unsupported geometry revision artifact")
    path = _revision_dir(case_dir, revision_id) / relative_path
    if not path.is_file():
        raise RevisionNotFoundError(f"geometry revision artifact not found: {relative_path}")
    return path


def list_revisions(case_dir: Path) -> list[dict]:
    root = case_dir / REVISION_ROOT
    if not root.is_dir():
        return []
    return [revision_metadata(case_dir, path.name) for path in sorted(root.glob("r*")) if path.is_dir()]


def switch_revision(case_dir: Path, revision_id: str, *, redo_stack: list[str] | None = None) -> dict:
    revision = _revision_dir(case_dir, revision_id)
    validation = json.loads((revision / "validation.json").read_text(encoding="utf-8"))
    if validation.get("status") != "passed":
        raise ValueError("cannot activate a failed geometry revision")
    _materialize(case_dir, revision)
    state = load_revision_state(case_dir)
    _atomic_json(case_dir / REVISION_STATE, {
        "schema_version": REVISION_SCHEMA_VERSION,
        "current_revision_id": revision_id,
        "redo_stack": state.get("redo_stack", []) if redo_stack is None else redo_stack,
    })
    return revision_metadata(case_dir, revision_id)


def undo_revision(case_dir: Path) -> dict:
    state = load_revision_state(case_dir)
    current = revision_metadata(case_dir, state.get("current_revision_id"))
    parent = current.get("parent_revision_id")
    if not parent:
        raise RevisionConflictError("the current geometry revision has no parent")
    redo = [current["revision_id"], *state.get("redo_stack", [])]
    return switch_revision(case_dir, parent, redo_stack=redo)


def redo_revision(case_dir: Path) -> dict:
    state = load_revision_state(case_dir)
    redo = list(state.get("redo_stack", []))
    if not redo:
        raise RevisionConflictError("there is no geometry revision to redo")
    revision_id = redo.pop(0)
    return switch_revision(case_dir, revision_id, redo_stack=redo)


def revision_diff(case_dir: Path, left_id: str, right_id: str) -> dict:
    left_dir = _revision_dir(case_dir, left_id)
    right_dir = _revision_dir(case_dir, right_id)
    left_manifest = json.loads((left_dir / "manifest.json").read_text())
    right_manifest = json.loads((right_dir / "manifest.json").read_text())
    left_patches = json.loads((left_dir / "patches.json").read_text())
    right_patches = json.loads((right_dir / "patches.json").read_text())
    left_name_state = json.loads((left_dir / "entity-names.json").read_text()) if (left_dir / "entity-names.json").is_file() else {}
    right_name_state = json.loads((right_dir / "entity-names.json").read_text()) if (right_dir / "entity-names.json").is_file() else {}
    left_names = left_name_state.get("names", {})
    right_names = right_name_state.get("names", {})
    left_bodies = {body.get("entity_id", body["name"]): body for body in left_manifest["bodies"]}
    right_bodies = {body.get("entity_id", body["name"]): body for body in right_manifest["bodies"]}
    shared = sorted(set(left_bodies) & set(right_bodies))
    transform_changes = [
        {"entity_id": entity_id, "before": left_bodies[entity_id].get("transform"), "after": right_bodies[entity_id].get("transform")}
        for entity_id in shared
        if left_bodies[entity_id].get("transform") != right_bodies[entity_id].get("transform")
    ]
    left_faces = {face["face_id"] for body in left_bodies.values() for face in body.get("faces", [])}
    right_faces = {face["face_id"] for body in right_bodies.values() for face in body.get("faces", [])}
    return {
        "left_revision_id": left_id,
        "right_revision_id": right_id,
        "entities": {
            "added": sorted(set(right_bodies) - set(left_bodies)),
            "removed": sorted(set(left_bodies) - set(right_bodies)),
            "transform_changes": transform_changes,
        },
        "faces": {"added": sorted(right_faces - left_faces), "removed": sorted(left_faces - right_faces)},
        "patches": {"changed": left_patches != right_patches, "before": left_patches, "after": right_patches},
        "entity_names": {"changed": left_names != right_names, "before": left_names, "after": right_names},
        "face_names": {
            "changed": left_name_state.get("face_names", {}) != right_name_state.get("face_names", {}),
            "before": left_name_state.get("face_names", {}),
            "after": right_name_state.get("face_names", {}),
        },
        "validation": {
            "before": revision_metadata(case_dir, left_id).get("validation"),
            "after": revision_metadata(case_dir, right_id).get("validation"),
        },
    }
