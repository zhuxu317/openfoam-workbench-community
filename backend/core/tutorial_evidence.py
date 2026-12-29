"""Read-only, bounded tutorial inventory. No dictionary or shell evaluation."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import stat
import tempfile
from dataclasses import dataclass
from pathlib import Path

from core.config import settings
from openfoam_dict import dictionary_evidence

INDEX_VERSION = 1
PARSER_VERSION = 3
MAX_FILE_BYTES = 4 * 1024 * 1024
MAX_TEXT_BYTES = 512 * 1024
MAX_CASE_FILES = 2048
INPUT_DIRS = {"0", "0.orig", "constant", "system"}
CHEMKIN_INPUTS = {
    "CHEMKINFile": "chemkin/chem.inp",
    "CHEMKINThermoFile": "chemkin/therm.dat",
    "CHEMKINTransportFile": "chemkin/transportProperties",
}
EXCLUDED_DIRS = {".git", "polyMesh", "postProcessing", "VTK", "dynamicCode", "__pycache__"}
MODEL_KEYS = {
    "simulationType", "RASModel", "LESModel", "combustionModel", "radiationModel",
    "surfaceFilmModel", "pyrolysisModel", "phaseChangeModel", "injectionModel",
    "mixture", "transport", "thermo", "equationOfState", "energy",
}
FILE_KEYS = {"file", "fileName", "fieldsFile", "positionsFile", "distributionFile", "dataFile",
             "foamChemistryFile", "foamChemistryThermoFile", "chemistryFile", "thermoFile"}


def digest(value: object) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=True, allow_nan=False).encode()).hexdigest()


@dataclass(frozen=True)
class TutorialRoot:
    root_id: str
    path: Path
    distribution: str
    version: str | None
    identity_evidence: tuple[tuple[str, str], ...] = ()


def configured_roots() -> list[TutorialRoot]:
    """Only explicit installation subdirectories and configured tutorial roots.

    Unlike the import picker this does not authorize the user Cases directory.
    An unknown custom root is indexable, but never acquires a guessed release.
    """
    stock = Path(settings.prepfoam_openfoam_root).expanduser().resolve()
    fm = Path(settings.prepfoam_fm_firefoam_root).expanduser().resolve()
    candidates = [
        (stock / "tutorials", "openfoam-com", stock),
        (fm / "OpenFOAM-v2306/tutorials", "openfoam-com", fm / "OpenFOAM-v2306"),
        (fm / "FireFOAM-v2306/tutorials", "fm-firefoam", fm / "OpenFOAM-v2306"),
    ]
    roots = []
    for path, distribution, installation in candidates:
        identity = installation / "META-INFO/api-info"
        evidence, version = (), None
        if identity.is_file() and not identity.is_symlink() and identity.stat().st_size < 4096:
            content = identity.read_bytes()
            match = re.search(rb"(?m)^api=([0-9]+)\s*$", content)
            if match:
                version = "v" + match[1].decode()
                evidence = (("META-INFO/api-info", hashlib.sha256(content).hexdigest()),)
        root_id = f"{distribution}-{version or 'unknown'}-{digest(str(path))[:12]}"
        roots.append(TutorialRoot(root_id, path, distribution, version, evidence))
    paths = {root.path for root in roots}
    for value in settings.prepfoam_tutorial_roots.split(os.pathsep):
        if not value.strip():
            continue
        path = Path(value).expanduser().resolve()
        if path in paths:
            continue
        parent = next((root for root in roots if path.is_relative_to(root.path)), None)
        roots.append(TutorialRoot(
            f"configured-{digest(str(path))[:12]}", path,
            parent.distribution if parent else "unknown",
            parent.version if parent else None, parent.identity_evidence if parent else (),
        ))
        paths.add(path)
    return roots


def _is_link(path: Path, root: Path) -> bool:
    if not path.is_relative_to(root):
        return True
    return any(part.is_symlink() for part in (path, *path.parents) if part == root or part.is_relative_to(root))


def _read(path: Path, root: Path, *, data_only: bool = False) -> tuple[dict, bytes | None]:
    relative = path.relative_to(root).as_posix()
    if _is_link(path, root):
        return {"path": relative, "status": "symlink_not_read"}, None
    try:
        before = path.stat()
        if not stat.S_ISREG(before.st_mode):
            return {"path": relative, "status": "not_regular_file"}, None
        if data_only and (before.st_nlink != 1 or before.st_mode & 0o111):
            return {"path": relative, "status": "linked_or_executable"}, None
        if before.st_size > MAX_FILE_BYTES:
            return {"path": relative, "status": "size_limit", "bytes": before.st_size}, None
        # Open every component relative to an owned descriptor, not a raced path.
        directory = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            for part in path.relative_to(root).parts[:-1]:
                child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory)
                os.close(directory)
                directory = child
            descriptor = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        finally:
            os.close(directory)
        with os.fdopen(descriptor, "rb") as stream:
            content = stream.read(MAX_FILE_BYTES + 1)
            after = os.fstat(stream.fileno())
        stamp = lambda stat: (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
        if stamp(before) != stamp(after) or stamp(after) != stamp(path.stat()) or len(content) > MAX_FILE_BYTES:
            return {"path": relative, "status": "changed_during_read"}, None
        return {"path": relative, "status": "read", "bytes": len(content),
                "sha256": hashlib.sha256(content).hexdigest()}, content
    except OSError as exc:
        return {"path": relative, "status": "unreadable", "errno": exc.errno}, None


def chemkin_inputs(case: Path, *, strict: bool = False) -> dict[str, bytes]:
    """Read only standard CHEMKIN data explicitly named by the stock dictionary.

    Never use the declared value as a filesystem path or evaluate directives.
    Existing incomplete Cases remain inspectable. Initializing a new tutorial
    requires every declared dependency to be available and safe.
    """
    source = case / "constant/thermophysicalProperties"
    if not source.is_file() or (not strict and not (case / "chemkin").is_dir()):
        return {}
    record, raw = _read(source, case)
    if raw is None:
        if strict and (case / "chemkin").is_dir():
            raise ValueError(f"Cannot inspect CHEMKIN declaration ({record['status']}).")
        return {}
    if b"CHEMKIN" not in raw:
        return {}
    if len(raw) > MAX_TEXT_BYTES:
        if strict:
            raise ValueError("CHEMKIN declaration exceeds the tutorial text limit")
        return {}
    try:
        declaration = dictionary_evidence(raw.decode("utf-8"))
    except UnicodeDecodeError:
        if strict:
            raise ValueError("CHEMKIN declarations require a text dictionary.") from None
        return {}
    requested = [e for e in declaration["entries"]
                 if len(e["path"]) == 1 and e["path"][0] in CHEMKIN_INPUTS]
    issues = declaration["unresolved"]
    if issues and (requested or any(i.get("path") and i["path"][0] in CHEMKIN_INPUTS for i in issues)):
        if strict:
            raise ValueError("Resolve ambiguous CHEMKIN declarations before importing.")
        return {}
    data = {}
    for entry in requested:
        key = entry["path"][0]
        relative = CHEMKIN_INPUTS[key]
        if not entry["literal"] or entry["value"] not in (f'"<case>/{relative}"', f'"{relative}"'):
            if strict:
                raise ValueError(f"Unsupported {key}. Use the literal path <case>/{relative}.")
            continue
        record, content = _read(case / relative, case, data_only=True)
        if content is None or not _chemkin_text(key, content):
            if strict:
                reason = record["status"] if content is None else "unsupported_data"
                raise ValueError(f"Cannot import {relative} ({reason}). Supply a regular, non-executable text file.")
            continue
        data[relative] = content
    return data


def _chemkin_text(key: str, data: bytes) -> bool:
    if not data or len(data) > MAX_TEXT_BYTES or re.search(rb"[^\t\r\n\x20-\x7e]", data):
        return False
    if key == "CHEMKINTransportFile":
        text = re.sub(rb"/\*.*?\*/|//[^\n]*", b"", data, flags=re.S)
        return (bool(re.match(rb"\s*FoamFile\s*\{[^{}]*\bclass\s+dictionary\s*;", text))
                and not re.search(rb"\bformat\s+binary\s*;", text)
                and bool(re.search(rb"\bobject\s+transportProperties\s*;", text))
                and not re.search(rb"[#$]|\b(?:libs|functions|systemCall|coded\w*|executeCalls)\b", text))
    text = re.sub(rb"![^\n]*", b"", data)
    header = b"ELEMENTS" if key == "CHEMKINFile" else b"THERMO"
    # A triple bond in a species name can legitimately contain C#C.
    return (bool(re.match(rb"\s*" + header + rb"\b", text, re.I))
            and not re.search(rb"(?<![A-Za-z0-9])#|[;{}$\x60]", text))


def chemkin_hashes(case: Path, *, strict: bool = False) -> dict[str, str]:
    return {name: hashlib.sha256(data).hexdigest()
            for name, data in chemkin_inputs(case, strict=strict).items()}


def _walk(root: Path):
    for current, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = sorted(name for name in dirs if name not in EXCLUDED_DIRS
                         and not name.startswith(("processor", "."))
                         and not (Path(current) / name).is_symlink())
        yield Path(current), dirs, sorted(files)


def _sources(root: TutorialRoot) -> list[Path]:
    result = []
    if not root.path.is_dir() or root.path.is_symlink():
        return result
    for path, dirs, files in _walk(root.path):
        dirs[:] = [name for name in dirs if name not in INPUT_DIRS and not re.fullmatch(r"[0-9.e+-]+", name)]
        if (path / "system/controlDict").exists() or any(name.startswith("Allrun") for name in files):
            result.append(path)
    return result


def _case_inputs(case: Path) -> list[Path]:
    paths = [case / name for name in chemkin_inputs(case)]
    for name in sorted(INPUT_DIRS):
        directory = case / name
        if directory.is_symlink():
            paths.append(directory)
        elif directory.is_dir():
            for current, dirs, files in _walk(directory):
                paths.extend(current / name for name in files)
                paths.extend(path for path in current.iterdir() if path.is_symlink() and path.is_dir())
    paths.extend(path for path in case.iterdir() if path.is_file()
                 and (path.name.startswith(("Allrun", "Allclean", "README")) or path.suffix in {".sh", ".bash", ".py"}))
    return sorted(set(paths))


def _dependencies(case: Path, root: TutorialRoot, path: Path, text: str,
                  ancestors: tuple[Path, ...] = ()) -> list[dict]:
    result = []
    if "#include" not in text:
        return result
    for issue in dictionary_evidence(text)["unresolved"]:
        if issue["code"] != "function_entry":
            continue
        line, content = issue["line"], issue["expression"]
        match = re.match(r'\s*#(include|includeIfPresent|includeEtc)\s+["<]([^">]+)[">]', content)
        if not match:
            continue
        name = match[2]
        record = {"file": os.path.relpath(path, case), "line": line,
                  "reference": name, "kind": match[1], "expansion": "not_evaluated"}
        target = path.parent / name
        if "$" in name or match[1] == "includeEtc":
            record["status"] = "runtime_resolution_required"
        elif Path(name).is_absolute():
            record["status"] = "outside_root_not_read"
        elif _is_link(target, root.path):
            record["status"] = "symlink_not_read"
        elif not target.resolve().is_relative_to(root.path.resolve()):
            record["status"] = "outside_root_not_read"
        elif target.resolve() in (*ancestors, path.resolve()):
            record["status"] = "include_cycle"
        elif len(ancestors) >= 8 or len(result) >= 128:
            record["status"] = "dependency_limit"
        else:
            source, content = _read(target.resolve(), root.path)
            record.update(source)
            if content is not None and b"#include" in content:
                if len(content) > MAX_TEXT_BYTES:
                    record["status"] = "dependency_parse_limit"
                else:
                    try:
                        included = content.decode("utf-8")
                    except UnicodeDecodeError:
                        record["status"] = "dependency_non_utf8"
                    else:
                        result.extend(_dependencies(case, root, target.resolve(), included, (*ancestors, path.resolve())))
        result.append(record)
    return result


def _script_evidence(relative: str, text: str) -> list[dict]:
    rows = []
    for line, content in enumerate(text.splitlines(), 1):
        stripped = content.strip()
        if not stripped or stripped.startswith("#"):
            continue
        try:
            words = shlex.split(stripped, comments=True)
        except ValueError:
            words = []
        rows.append({"file": relative, "line": line, "text": stripped[:512],
                     "tokens": words[:24], "status": "not_executed",
                     "interpretation": "script_text_only"})
    return rows


def _observe(case: Path, root: TutorialRoot, inputs: list[dict], texts: dict[str, str], dependencies: list[dict]) -> dict:
    evidence, unresolved, fields, boundaries, models, applications, libraries, external_files = [], [], [], [], [], [], [], []
    steps, blocks = [], []
    for relative, text in sorted(texts.items()):
        path = Path(relative)
        if len(path.parts) == 1:
            if path.name.startswith(("Allrun", "Allclean")) or path.suffix in {".sh", ".bash", ".py"}:
                steps.extend(_script_evidence(relative, text))
                unresolved.append({"file": relative, "code": "preprocessing_not_executed"})
            continue
        if path.suffix.lower() in {".stl", ".obj", ".msh", ".dat", ".inp", ".csv", ".json", ".vtk", ".vtp"}:
            unresolved.append({"file": relative, "code": "non_dictionary_input"})
            continue
        parsed = dictionary_evidence(text)
        unresolved.extend({"file": relative, **issue} for issue in parsed["unresolved"])
        blocks.extend({"file": relative, **block} for block in parsed["blocks"])
        for entry in parsed["entries"]:
            row = {"file": relative, **entry, "value": entry["value"][:512],
                   "value_truncated": len(entry["value"]) > 512, "origin": "tutorial_example",
                   "document_kind": "dictionary" if "FoamFile" in text else "dictionary_fragment"}
            if len(evidence) >= 10_000:
                unresolved.append({"file": relative, "code": "evidence_limit"})
                break
            evidence.append(row)
            key, scope = entry["path"][-1], entry["path"][:-1]
            if not entry["literal"]:
                continue
            if key == "application" and relative == "system/controlDict" and not scope:
                applications.append(row)
            if scope == ["FoamFile"] and key == "class" and path.parts[0] in {"0", "0.orig"}:
                fields.append({"name": path.name, "class": entry["value"], "file": relative, "line": entry["line"]})
            if scope[:1] == ["boundaryField"] and key == "type":
                boundaries.append({"field": path.name, "patch": scope[1] if len(scope) > 1 else None, **row})
            if key in MODEL_KEYS or (key == "type" and scope and scope[0] != "FoamFile"
                                     and scope[0] != "boundaryField"):
                models.append({**row, "activation": "not_verified", "meaning": "declared_selector"})
            if key == "libs":
                libraries.append(row)
            if key in FILE_KEYS:
                external_files.append({**row, "resolution": "not_evaluated"})
    unresolved.extend({"file": row["path"], "code": row["status"]} for row in inputs if row["status"] != "read")
    unresolved.extend({"file": row["path"], "code": row["parse_status"]} for row in inputs if "parse_status" in row)
    application = applications[0]["value"] if len(applications) == 1 else None
    if not application:
        unresolved.append({"file": "system/controlDict", "code": "application_unresolved"})
    return {
        "application": application, "application_evidence": applications,
        "fields": fields, "boundary_conditions": boundaries, "models": models,
        "libraries": libraries, "external_files": external_files, "preprocessing": steps, "dependencies": dependencies,
        "mesh_dictionaries": sorted(path for path in texts if Path(path).name.startswith(
            ("blockMeshDict", "snappyHexMeshDict", "extrudeToRegionMeshDict", "topoSetDict", "createPatchDict"))),
        "entries": evidence, "blocks": blocks, "unresolved": unresolved,
        "static_status": "partial" if unresolved else "literal_entries_observed",
        "runtime_verification": {"status": "not_run", "evidence": []},
    }


def build_index(roots: list[TutorialRoot], previous: dict | None = None) -> dict:
    previous = previous or {}
    old = {row["tutorial_id"]: row for row in previous.get("tutorials", [])}
    reusable = previous.get("schema_version") == INDEX_VERSION and previous.get("parser_version") == PARSER_VERSION
    records, root_rows, changed, reused = [], [], [], 0
    for root in sorted(roots, key=lambda item: item.root_id):
        root_rows.append({"root_id": root.root_id, "path": str(root.path), "distribution": root.distribution,
                          "version": root.version, "identity_evidence": list(root.identity_evidence),
                          "status": "available" if root.path.is_dir() and not root.path.is_symlink() else "unavailable"})
        for case in _sources(root):
            relative = case.relative_to(root.path).as_posix()
            tutorial_id = f"{root.root_id}:{relative}"
            paths = _case_inputs(case)
            inputs, texts, dependencies = [], {}, []
            for path in paths[:MAX_CASE_FILES]:
                row, content = _read(path, root.path)
                row["path"] = path.relative_to(case).as_posix()
                inputs.append(row)
                if content is None:
                    continue
                if len(content) > MAX_TEXT_BYTES or b"\0" in content:
                    row["parse_status"] = "not_text_or_text_limit"
                    continue
                try:
                    text = content.decode("utf-8")
                except UnicodeDecodeError:
                    row["parse_status"] = "non_utf8"
                    continue
                texts[row["path"]] = text
                dependencies.extend(_dependencies(case, root, path, text))
            if len(paths) > MAX_CASE_FILES:
                inputs.append({"path": ".", "status": "file_limit", "count": len(paths)})
            complete = all(row["status"] == "read" for row in inputs)
            complete = complete and all(row["status"] == "read" for row in dependencies)
            fingerprint = digest({"inputs": inputs, "dependencies": dependencies,
                                  "identity": [root.distribution, root.version, root.identity_evidence]})
            prior = old.get(tutorial_id)
            if reusable and complete and prior and prior["content_fingerprint"] == fingerprint:
                record = prior
                reused += 1
            else:
                record = {
                    "tutorial_id": tutorial_id, "root_id": root.root_id, "relative_path": relative,
                    "name": case.name, "distribution": root.distribution, "version": root.version,
                    "content_fingerprint": fingerprint, "fingerprint_complete": complete,
                    "input_files": inputs, **_observe(case, root, inputs, texts, dependencies),
                }
            records.append(record)
            if prior and prior["content_fingerprint"] != fingerprint:
                changed.append(tutorial_id)
    ids = {row["tutorial_id"] for row in records}
    removed = sorted(set(old) - ids)
    return {
        "schema_version": INDEX_VERSION, "parser_version": PARSER_VERSION, "roots": root_rows,
        "scope": {"sources": "configured_tutorial_roots_only", "case_mutation": False,
                  "scripts_executed": False, "function_entries_evaluated": False,
                  "excluded": sorted(EXCLUDED_DIRS), "mesh_quality": "not_checked"},
        "tutorials": sorted(records, key=lambda row: row["tutorial_id"]),
        "refresh": {"reused": reused, "parsed": len(records) - reused,
                    "changed": sorted(changed), "removed": removed,
                    "review_required_for_tutorials": sorted(set(changed + removed))},
    }


def review_evidence(bindings: list[dict], index: dict) -> list[dict]:
    """Rules retain their pinned evidence; a refresh cannot silently re-accept them."""
    actual = {row["tutorial_id"]: row for row in index["tutorials"]}
    result = []
    for binding in bindings:
        row = actual.get(binding["tutorial_id"])
        reason = ("missing_tutorial" if row is None else "incomplete_fingerprint" if not row["fingerprint_complete"]
                  else "changed_content" if row["content_fingerprint"] != binding["content_fingerprint"] else None)
        result.append({**binding, "status": "review_required" if reason else "current", "reason": reason})
    return result


def select_references(index: dict, *, distribution: str, version: str, application: str,
                      model_selectors: tuple[str, ...] = (), boundary_types: tuple[str, ...] = (),
                      limit: int = 2) -> list[dict]:
    """Bounded reference candidates, not model compatibility or run approval."""
    if distribution == "unknown" or not distribution or not version or not application:
        return []
    if not 1 <= limit <= 5:
        raise ValueError("Reference limit must be between one and five")
    matches = []
    for row in index["tutorials"]:
        if (row["distribution"], row["version"], row["application"]) != (distribution, version, application):
            continue
        models = {item["value"] for item in row["models"]}
        boundaries = {item["value"] for item in row["boundary_conditions"]}
        matched_models = sorted(models.intersection(model_selectors))
        matched_boundaries = sorted(boundaries.intersection(boundary_types))
        score = 3 * len(matched_models) + len(matched_boundaries)
        snippets = [*row["application_evidence"],
                    *sorted(row["models"], key=lambda item: item['value'] not in model_selectors),
                    *sorted(row["boundary_conditions"], key=lambda item: item['value'] not in boundary_types)]
        matches.append((score, row["tutorial_id"], {
            "tutorial_id": row["tutorial_id"], "root_id": row["root_id"], "relative_path": row["relative_path"],
            "distribution": distribution, "version": version, "application": application,
            "content_fingerprint": row["content_fingerprint"], "fingerprint_complete": row["fingerprint_complete"],
            "matched_model_selectors": matched_models, "matched_boundary_types": matched_boundaries,
            "missing_model_selectors": sorted(set(model_selectors) - models),
            "static_status": row["static_status"], "runtime_verification": row["runtime_verification"],
            "compatibility": "candidate_requires_adapter_validation",
            "snippets": snippets[:24], "omitted_snippets": max(0, len(snippets) - 24),
            "unresolved_codes": sorted({item["code"] for item in row["unresolved"]}),
            "values_are": "tutorial_examples_not_defaults",
        }))
    return [item[2] for item in sorted(matches, key=lambda item: (-item[0], item[1]))[:limit]]


def publish_reference_cache(index: dict, destination: Path) -> dict:
    """Publish immutable evidence shards before atomically replacing the catalog.

    The small catalog is a projection, never another parser or source of defaults.
    Old shards remain usable by readers holding the previous catalog snapshot.
    """
    if index.get('schema_version') != INDEX_VERSION or index.get('parser_version') != PARSER_VERSION:
        raise ValueError('Unsupported tutorial index version')
    destination = destination.absolute()
    if any(p.is_symlink() for p in (destination, *destination.parents)):
        raise ValueError('Evidence cache may not contain symlink directories')
    if any(destination.is_relative_to(Path(root['path']).resolve()) for root in index['roots']):
        raise ValueError('Evidence cache may not be inside a tutorial source root')
    destination.mkdir(parents=True, exist_ok=True)

    def atomic_json(path, data):
        content = json.dumps(data, sort_keys=True, separators=(',', ':'), allow_nan=False).encode() + b'\n'
        if len(content) > MAX_FILE_BYTES:
            raise ValueError('Reference cache file exceeds read limit')
        if path.is_symlink():
            raise ValueError('Reference cache file may not be a symlink')
        descriptor, name = tempfile.mkstemp(prefix='.reference-', dir=destination)
        try:
            with os.fdopen(descriptor, 'wb') as stream:
                stream.write(content)
            os.replace(name, path)
        finally:
            Path(name).unlink(missing_ok=True)

    rows = []
    for row in index['tutorials']:
        shard = digest(row)
        atomic_json(destination / (shard + '.json'), row)
        item = {key: row[key] for key in ('tutorial_id', 'root_id', 'relative_path', 'distribution',
                'version', 'application', 'content_fingerprint', 'fingerprint_complete', 'static_status', 'runtime_verification')}
        item.update(shard=shard, models=[{'value': v} for v in sorted({r['value'] for r in row['models']})],
                    boundary_conditions=[{'value': v} for v in sorted({r['value'] for r in row['boundary_conditions']})],
                    application_evidence=[], unresolved=[])
        rows.append(item)
    catalog = {'schema_version': INDEX_VERSION, 'parser_version': PARSER_VERSION,
               'roots': [{k: row[k] for k in ('root_id', 'distribution', 'version', 'identity_evidence')}
                         for row in index['roots']], 'tutorials': rows}
    atomic_json(destination / 'catalog.json', catalog)
    return {'tutorial_count': len(rows), 'catalog_fingerprint': digest(catalog)}


def _cache_json(directory, name):
    record, content = _read(directory / name, directory)
    if content is None:
        raise ValueError('Reference cache unavailable: ' + record['status'])
    return json.loads(content)


def _source_review(row, root):
    relative = Path(row['relative_path'])
    if relative.is_absolute() or '..' in relative.parts:
        raise ValueError('Invalid cached tutorial path')
    case = root.path / relative
    if _is_link(case, root.path) or not case.is_dir():
        return {'status': 'review_required', 'reason': 'source_unavailable'}
    paths = _case_inputs(case)
    if len(paths) > MAX_CASE_FILES or {p.relative_to(case).as_posix() for p in paths} != {r['path'] for r in row['input_files']}:
        return {'status': 'review_required', 'reason': 'source_file_set_changed'}
    checks = [(case, r) for r in row['input_files']] + [(root.path, r) for r in row['dependencies'] if 'path' in r]
    total = 0
    incomplete = not row['fingerprint_complete']
    for base, recorded in checks:
        relative = Path(recorded['path'])
        if relative.is_absolute() or '..' in relative.parts:
            raise ValueError('Invalid cached source path')
        if recorded['status'] != 'read':
            incomplete = True
            continue
        total += recorded.get('bytes', 0)
        if total > 32 * 1024 * 1024:
            return {'status': 'review_required', 'reason': 'source_read_budget_exceeded'}
        actual, _ = _read(base / relative, root.path)
        if actual.get('sha256') != recorded.get('sha256') or actual['status'] != 'read':
            return {'status': 'review_required', 'reason': 'source_content_changed'}
    return {'status': 'review_required' if incomplete else 'current',
            'reason': 'incomplete_source_fingerprint' if incomplete else None}


class _ReferenceLookup:
    """One review's catalog snapshot; source validity is never cached across calls."""

    def __init__(self, configured):
        self.directory = Path(configured).expanduser().absolute()
        if any(p.is_symlink() for p in (self.directory, *self.directory.parents)):
            raise ValueError('Reference cache directory is a symlink')
        self.catalog = _cache_json(self.directory, 'catalog.json')
        if self.catalog['schema_version'] != INDEX_VERSION or self.catalog['parser_version'] != PARSER_VERSION:
            raise ValueError('Reference cache requires reindexing')
        self.roots = {r.root_id: r for r in configured_roots()}
        self.metadata = {r['tutorial_id']: r for r in self.catalog['tutorials']}
        self.catalog_fingerprint = digest(self.catalog)

    def select(self, *, distribution, version, application, model_selectors=(), boundary_types=(), limit=2,
               tutorial_ids=()):
        selection = {'tutorials': [r for r in self.catalog['tutorials'] if not tutorial_ids or r['tutorial_id'] in tutorial_ids]}
        candidates = select_references(selection, distribution=distribution, version=version, application=application,
                                       model_selectors=model_selectors, boundary_types=boundary_types, limit=limit)
        references, diagnostics = [], []
        for candidate in candidates:
            item = self.metadata[candidate['tutorial_id']]
            root = self.roots.get(item['root_id'])
            expected = next((r for r in self.catalog['roots'] if r['root_id'] == item['root_id']), None)
            if (not root or not expected or (item['distribution'], item['version']) != (root.distribution, root.version)
                    or (root.distribution, root.version, list(map(list, root.identity_evidence))) != (
                    expected['distribution'], expected['version'], expected['identity_evidence'])):
                diagnostics.append({'tutorial_id': item['tutorial_id'], 'code': 'source_root_changed_or_unconfigured'})
                continue
            shard = item['shard']
            if not isinstance(shard, str) or not re.fullmatch('[0-9a-f]{64}', shard):
                raise ValueError('Invalid reference shard identity')
            row = _cache_json(self.directory, shard + '.json')
            if digest(row) != shard or any(row[k] != item[k] for k in ('tutorial_id', 'root_id', 'relative_path',
                    'distribution', 'version', 'application', 'content_fingerprint')):
                raise ValueError('Reference shard integrity mismatch')
            review = _source_review(row, root)
            reference = select_references({'tutorials': [row]}, distribution=distribution, version=version,
                application=application, model_selectors=model_selectors, boundary_types=boundary_types, limit=1)[0]
            reference['source_review'] = review
            reference['record_fingerprint'] = shard
            references.append(reference)
        status = ('review_required' if diagnostics or any(r['source_review']['status'] != 'current' for r in references)
                  else 'candidates_found' if references else 'no_matching_tutorial')
        return {'status': status, 'references': references, 'diagnostics': diagnostics,
                'catalog_fingerprint': self.catalog_fingerprint}


def _reference_report(lookup, **query):
    try:
        return lookup.select(**query)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return {'status': 'index_unavailable', 'references': [],
                'diagnostics': [{'code': 'reference_cache_unavailable', 'reason': type(exc).__name__}]}


def installed_references(*, distribution, version, application, model_selectors=(), boundary_types=(), limit=2,
                         tutorial_ids=()):
    """Read bounded, configured evidence; never scan or execute tutorials on demand."""
    configured = settings.prepfoam_tutorial_evidence_dir
    if not configured:
        return {'status': 'not_indexed', 'references': [], 'diagnostics': []}
    try:
        lookup = _ReferenceLookup(configured)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return {'status': 'index_unavailable', 'references': [],
                'diagnostics': [{'code': 'reference_cache_unavailable', 'reason': type(exc).__name__}]}
    return _reference_report(lookup, distribution=distribution, version=version, application=application,
        model_selectors=model_selectors, boundary_types=boundary_types, limit=limit, tutorial_ids=tutorial_ids)


def review_reference_pins(references):
    """Report current source/cache evidence without replacing a Case's pinned data."""
    if not references:
        return []
    configured = settings.prepfoam_tutorial_evidence_dir
    try:
        lookup = _ReferenceLookup(configured) if configured else None
    except (OSError, ValueError, KeyError, TypeError):
        lookup = None
    reviews = []
    for reference in references:
        report = _reference_report(lookup, distribution=reference['distribution'], version=reference['version'],
            application=reference['application'], model_selectors=tuple(reference['matched_model_selectors']),
            boundary_types=tuple(reference['matched_boundary_types']), limit=1,
            tutorial_ids=(reference['tutorial_id'],)) if lookup else {'references': []}
        found = next((r for r in report['references'] if r['tutorial_id'] == reference['tutorial_id']), None)
        reason = ('reference_unavailable' if found is None else 'reference_changed'
                  if found['content_fingerprint'] != reference['content_fingerprint'] else found['source_review']['reason'])
        reviews.append({'tutorial_id': reference['tutorial_id'], 'status': 'review_required' if reason else 'current', 'reason': reason})
    return reviews


def bind_rule_sources(rules: list[dict], index: dict) -> list[dict]:
    """Pin observed tutorial sources for review without promoting a rule's status."""
    result = []
    for rule in sorted(rules, key=lambda item: item["rule_id"]):
        for source in rule["evidence"]:
            if source["kind"] != "tutorial":
                continue
            matches = [row for row in index["tutorials"]
                       if f"{row['distribution']}:{row['version']}/{row['relative_path']}" == source["reference"]]
            location = (source.get("location") or "").split(":", 1)
            for row in matches:
                file = next((item for item in row["input_files"] if item["path"] == location[0]), None)
                entries = [entry for entry in row["entries"] if entry["file"] == location[0]
                           and entry["path"][0] != "FoamFile"
                           and (len(location) == 1 or entry["path"][-1] == location[1])]
                result.append({"rule_id": rule["rule_id"], "reference": source["reference"],
                               "tutorial_id": row["tutorial_id"], "content_fingerprint": row["content_fingerprint"],
                               "file": file, "entries": entries[:8],
                               "status": "observed" if file and entries else "source_unresolved",
                               "rule_evidence_status": source["status"],
                               "runtime_verification": "not_run"})
            if not matches:
                result.append({"rule_id": rule["rule_id"], "reference": source["reference"],
                               "status": "source_missing", "rule_evidence_status": source["status"]})
    return result
