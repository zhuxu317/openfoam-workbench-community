"""Cooperative saved-Case access guards, independent of plugin authorization."""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import threading

from fastapi import HTTPException
from core import jobs
from core.config import PROJECT_ROOT

# Preserve the existing process-wide serialization, including database callers.
operation_lock = threading.RLock()
_HELD = threading.local()
_REVISIONS = {}


def _fail(status, code, message, **extra):
    raise HTTPException(status, {"code": code, "message": message, **extra})


def _digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def revision_manifest(case):
    from core.case_context import source_hashes, _source_files, mesh_files
    from core.tutorial_evidence import chemkin_hashes
    paths = set(_source_files(case))
    paths.update(mesh_files(case))
    signature = sorted(chemkin_hashes(case).items())
    for p in sorted(paths):
        try:
            s = p.stat()
        except FileNotFoundError:
            _fail(409, 'case_changed_during_read', 'Case files changed during inspection; read again.')
        signature.append((str(p), s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns))
    with operation_lock:
        cached = _REVISIONS.get(str(case))
        if cached and cached[0] == signature:
            return cached[1], cached[2]
        hashes = source_hashes(case)
        value = _digest(json.dumps(hashes, sort_keys=True))
        if len(_REVISIONS) >= 64:
            _REVISIONS.pop(next(iter(_REVISIONS)))
        _REVISIONS[str(case)] = (signature, value, hashes)
        return value, hashes


def portable_manifest(case):
    """Compare saved input bytes across hosts, never authorize writes with this ID."""
    from core.case_context import _hash_file, TRACKED_SIDECARS
    from core.tutorial_evidence import chemkin_hashes

    def snapshot():
        paths = []
        for name in ('0', '0.orig', 'constant', 'system'):
            root = case / name
            if root.is_symlink():
                _fail(409, 'external_input', 'Resolve linked inputs before comparing transfers.')
            if root.is_dir():
                paths.extend(root.rglob('*'))
        paths.extend(case / name for name in TRACKED_SIDECARS if (case / name).exists())
        stamps = {}
        for path in paths:
            if path.is_symlink() or path.resolve() != case.resolve() / path.relative_to(case):
                _fail(409, 'external_input', 'Resolve linked inputs before comparing transfers.')
            if path.is_file():
                stat = path.stat()
                stamps[path.relative_to(case).as_posix()] = (
                    stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
        return stamps

    try:
        extra = chemkin_hashes(case, strict=True)
        before = snapshot()
        hashes = {name: _hash_file(case / name) for name in sorted(before)}
        hashes.update(extra)
        if snapshot() != before or chemkin_hashes(case, strict=True) != extra:
            _fail(409, 'case_changed_during_read', 'Inputs changed during transfer verification.')
    except ValueError as exc:
        _fail(409, 'external_input', str(exc))
    except OSError:
        _fail(409, 'case_changed_during_read', 'Could not verify every input. Check files and retry.')
    native = {k: v for k, v in hashes.items() if k not in TRACKED_SIDECARS}
    return {'schema_version': 1, 'content_sha256': _digest(json.dumps(hashes, sort_keys=True)),
            'native_sha256': _digest(json.dumps(native, sort_keys=True)), 'files': hashes,
            'scope': 'Saved Case inputs and tracked sidecars only. Runtime, results and approvals are separate.'}


def revision(case):
    return revision_manifest(case)[0]


@contextmanager
def case_lock(case):
    import fcntl
    # Keep the established lock location so UI and existing plugin workers agree.
    state_db = Path(os.environ.get("PREPFOAM_PLUGIN_DB", str(PROJECT_ROOT / "data/.prepfoam/plugin.sqlite3")))
    lock_root = state_db.parent / "case-locks"
    lock_root.mkdir(parents=True, exist_ok=True)
    key = str(case)
    if key in getattr(_HELD, 'cases', set()):
        yield
        return
    with operation_lock, (lock_root / _digest(key)).open('a') as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        _HELD.cases = getattr(_HELD, 'cases', set()) | {key}
        try:
            yield
        finally:
            _HELD.cases.remove(key)
            fcntl.flock(handle, fcntl.LOCK_UN)


def check_revision(case, expected):
    actual = revision(case)
    if expected != actual:
        _fail(409, "revision_conflict", "Saved Case inputs changed; read the current state before retrying.", revision=actual)


def check_idle(case):
    active = jobs.latest_for_case(case)
    if active and active.status == 'running':
        _fail(409, "case_busy", "A task is running for this Case.", job_id=active.id)
