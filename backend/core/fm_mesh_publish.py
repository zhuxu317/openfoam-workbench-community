"""Publish a staged FM trial mesh without exposing a half-written polyMesh."""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import uuid

from . import case_access


MESH_FILES = ("points", "faces", "owner", "neighbour", "boundary")
INPUTS = ("system/blockMeshDict", "system/snappyHexMeshDict", "system/createPatchDict",
          "system/topoSetDict.fuelInterfaces", "system/extrudeToRegionMeshDict.cardboardRegion",
          "system/extrudeToRegionMeshDict.woodRegion")
REGIONS = ("polyMesh", "cardboardRegion/polyMesh", "woodRegion/polyMesh")


def publication_status(case: Path) -> dict:
    """Check whether a recorded trial mesh still matches its inputs and mesh files."""
    record_path = case / ".prepfoam" / "fm-mesh-published.json"
    if not record_path.is_file() or record_path.is_symlink():
        return {"status": "unverified", "evidence": None}
    try:
        record = json.loads(record_path.read_text())
        inputs = record["input_sha256"]
        mesh = record["mesh_sha256"]
        if record.get("schema_version") != 1 or not inputs or not mesh:
            raise ValueError("incomplete mesh publication record")
        for name, expected in inputs.items():
            path = case / name
            if path.is_symlink() or not path.is_file() or _hash(path) != expected:
                return {"status": "stale", "evidence": record.get("evidence")}
        for name, expected in mesh.items():
            path = case / "constant" / name
            if path.is_symlink() or not path.is_file() or _hash(path) != expected:
                return {"status": "stale", "evidence": record.get("evidence")}
        evidence = record.get("evidence") or {}
        smoke_paths = {
            "configuration_sha256": ".prepfoam_configuration.json",
            "pilot_source_sha256": "system/fvOptions",
            "solver_log_sha256": "log.fireFoam.pilot-smoke",
            "qdot_field_sha256": "0.0001/Qdot",
            "pilot_cell_audit_sha256": ".prepfoam/fm-native-evidence/pilot-cell-audit.log",
        }
        smoke_status = "not_recorded"
        if evidence.get("solver_startup", "").startswith("pilot_smoke_completed"):
            smoke_status = "current" if all(
                (case / name).is_file() and not (case / name).is_symlink()
                and _hash(case / name) == evidence.get(key)
                for key, name in smoke_paths.items()
            ) else "stale"
        return {"status": "current", "evidence": record.get("evidence"),
                "operation_id": record.get("operation_id"), "smoke_status": smoke_status}
    except (OSError, KeyError, ValueError, TypeError, json.JSONDecodeError):
        return {"status": "unverified", "evidence": None}


def _hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _manifest(root: Path) -> dict[str, str]:
    result = {}
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise ValueError(f"symlink in staged mesh: {path.relative_to(root)}")
        if path.is_file() and "sets" not in path.relative_to(root).parts:
            result[path.relative_to(root).as_posix()] = _hash(path)
    for region in REGIONS:
        for name in MESH_FILES:
            if f"{region}/{name}" not in result:
                raise ValueError(f"missing staged mesh file: {region}/{name}")
    return result


def rebind_formatted_create_patch(case: Path, backup: Path, foam_dictionary: Path) -> dict:
    """Keep mesh evidence current after a parser-proven formatting-only edit."""
    case = case.resolve(strict=True)
    backup = backup.resolve(strict=True)
    if not backup.is_file() or not backup.is_relative_to(case / ".prepfoam" / "fm-native-backups"):
        raise ValueError("backup must be a managed input backup in this Case")
    target = case / "system/createPatchDict"
    record_path = case / ".prepfoam/fm-mesh-published.json"
    with case_access.case_lock(case):
        if target.is_symlink() or record_path.is_symlink():
            raise ValueError("symlink in mesh evidence path")
        record = json.loads(record_path.read_text())
        old_hash = _hash(backup)
        if record["input_sha256"].get("system/createPatchDict") != old_hash:
            raise ValueError("backup does not match published mesh input")
        for name, expected in record["input_sha256"].items():
            if name != "system/createPatchDict" and _hash(case / name) != expected:
                raise ValueError(f"other mesh input changed: {name}")
        for name, expected in record["mesh_sha256"].items():
            if _hash(case / "constant" / name) != expected:
                raise ValueError(f"published mesh changed: {name}")
        args = [str(foam_dictionary), "-entry", "patches", "-value"]
        before = subprocess.run([args[0], str(backup), *args[1:]], check=True, capture_output=True).stdout
        after = subprocess.run([args[0], str(target), *args[1:]], check=True, capture_output=True).stdout
        if before != after:
            raise ValueError("createPatchDict patch definitions changed, not only formatting")
        new_hash = _hash(target)
        record["input_sha256"]["system/createPatchDict"] = new_hash
        record.setdefault("format_only_updates", []).append({
            "path": "system/createPatchDict", "previous_sha256": old_hash,
            "current_sha256": new_hash,
        })
        fd, staged_name = tempfile.mkstemp(prefix=".fm-mesh-record-", dir=record_path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump(record, stream, indent=2, sort_keys=True)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            if _hash(target) != new_hash:
                raise ValueError("createPatchDict changed during mesh evidence update")
            os.replace(staged_name, record_path)
        finally:
            if os.path.exists(staged_name):
                os.unlink(staged_name)
    return {"status": "current", "previous_sha256": old_hash, "current_sha256": new_hash}


def record_trial_smoke(case: Path) -> dict:
    """Bind a bounded FM pilot startup log to the currently published mesh."""
    case = case.resolve(strict=True)
    log = case / "log.fireFoam.pilot-smoke"
    qdot = case / "0.0001/Qdot"
    audit = case / ".prepfoam/fm-native-evidence/pilot-cell-audit.log"
    source = case / "system/fvOptions"
    record_path = case / ".prepfoam/fm-mesh-published.json"
    with case_access.case_lock(case):
        if publication_status(case)["status"] != "current":
            raise ValueError("published mesh is not current")
        if any(path.is_symlink() or not path.is_file() for path in (log, qdot, audit, source, record_path)):
            raise ValueError("missing or unsafe startup evidence")
        if log.stat().st_size > 1_000_000 or audit.stat().st_size > 100_000:
            raise ValueError("startup evidence exceeds bounded size")
        content = log.read_text()
        times = [float(value) for value in re.findall(r"(?m)^Time = ([0-9.eE+-]+)$", content)]
        cells = [int(value) for value in re.findall(r"probes : found point .* in cell (\d+)", audit.read_text())[:4]]
        if (not content.rstrip().endswith("End") or len(times) != 10 or abs(times[-1] - 0.0001) > 1e-12
            or content.count("Selecting injection model RTIModel") != 15
            or content.count("- selected 1 cell(s)") != 4
            or not all(f"Evolving pyrolysis in region: {region}" in content for region in ("cardboardRegion", "woodRegion"))
            or len(cells) != 4 or source.read_text().count("duration 1;") != 4
            or "object      Qdot;" not in qdot.read_text()[:1024]):
            raise ValueError("startup evidence does not match bounded four-source trial")
        record = json.loads(record_path.read_text())
        record["evidence"].update({
            "solver_startup": "pilot_smoke_completed_with_cell_overlap" if len(set(cells)) < 4 else "pilot_smoke_completed",
            "solver_steps": len(times), "solver_end_time_s": times[-1],
            "rti_injectors_initialized": 15, "solid_regions_evolved": ["cardboardRegion", "woodRegion"],
            "pilot_cell_ids": cells, "pilot_unique_cell_count": len(set(cells)),
            "pilot_source_sha256": _hash(source), "solver_log_sha256": _hash(log),
            "qdot_field_sha256": _hash(qdot), "pilot_cell_audit_sha256": _hash(audit),
            "configuration_sha256": _hash(case / ".prepfoam_configuration.json"),
        })
        record["physics_state"] = "bounded_startup_only_not_qualified"
        fd, staged_name = tempfile.mkstemp(prefix=".fm-mesh-record-", dir=record_path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump(record, stream, indent=2, sort_keys=True)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            if any(_hash(path) != record["evidence"][key] for path, key in (
                (case / ".prepfoam_configuration.json", "configuration_sha256"),
                (source, "pilot_source_sha256"), (log, "solver_log_sha256"),
                (qdot, "qdot_field_sha256"), (audit, "pilot_cell_audit_sha256")
            )):
                raise ValueError("startup evidence changed during recording")
            os.replace(staged_name, record_path)
        finally:
            if os.path.exists(staged_name):
                os.unlink(staged_name)
    return record["evidence"]


def _rename_no_replace(source: Path, target: Path) -> None:
    libc = ctypes.CDLL(None, use_errno=True)
    renameat2 = getattr(libc, "renameat2", None)
    if renameat2 is None:
        raise RuntimeError("atomic no-replace directory rename is unavailable")
    renameat2.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    renameat2.restype = ctypes.c_int
    if renameat2(-100, os.fsencode(source), -100, os.fsencode(target), 1) != 0:
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error), str(target))


def publish_mesh(case: Path, trial: Path, *, expected_revision: str,
                 evidence: dict) -> dict:
    """Install an already audited trial mesh; never replace an existing constant/."""
    case = case.resolve(strict=True)
    trial = trial.resolve(strict=True)
    source = trial / "constant"
    if case == trial or not source.is_dir():
        raise ValueError("an independent trial with constant/ is required")
    source_hashes = _manifest(source)
    for name in INPUTS:
        left, right = case / name, trial / name
        if not left.is_file() or not right.is_file() or left.is_symlink() or right.is_symlink():
            raise ValueError(f"required mesh input missing or symlinked: {name}")
        if _hash(left) != _hash(right):
            raise ValueError(f"mesh input differs from audited trial: {name}")
    with case_access.case_lock(case):
        case_access.check_revision(case, expected_revision)
        case_access.check_idle(case)
        if (case / "constant").exists() or (case / "constant").is_symlink():
            return {"status": "conflict", "reason": "constant_directory_exists"}
        operation_id = str(uuid.uuid4())
        staging = Path(tempfile.mkdtemp(prefix=".fm-mesh-stage-", dir=case.parent))
        try:
            for relative in source_hashes:
                destination = staging / relative
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source / relative, destination)
            if _manifest(staging) != source_hashes or _manifest(source) != source_hashes:
                raise ValueError("staged mesh changed during copy")
            for name in INPUTS:
                if _hash(case / name) != _hash(trial / name):
                    raise ValueError(f"mesh input changed during publish: {name}")
            _rename_no_replace(staging, case / "constant")
            record = {
                "schema_version": 1,
                "operation_id": operation_id,
                "source_case": str(trial),
                "input_sha256": {name: _hash(case / name) for name in INPUTS},
                "mesh_sha256": source_hashes,
                "evidence": evidence,
                "physics_state": "not_generated",
            }
            record_path = case / ".prepfoam" / "fm-mesh-published.json"
            record_path.parent.mkdir(parents=True, exist_ok=True)
            temporary = record_path.with_suffix(".json.tmp")
            temporary.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n")
            os.replace(temporary, record_path)
            return {"status": "published", "operation_id": operation_id,
                    "revision": case_access.revision(case), "mesh_files": len(source_hashes)}
        finally:
            if staging.exists():
                shutil.rmtree(staging)
