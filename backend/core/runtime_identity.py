"""Process identity and an advisory singleton for one Case workspace."""
from __future__ import annotations

import fcntl
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
import subprocess

from core.case_paths import DEFAULT_CASES_ROOT
from core.config import PROJECT_ROOT
from core.plugin_workspace import VERSION

_lock_fd: int | None = None


def acquire_workspace_lock(root: Path = DEFAULT_CASES_ROOT) -> None:
    global _lock_fd
    if _lock_fd is not None:
        return
    lock_dir = root.resolve() / '.prepfoam'
    lock_dir.mkdir(parents=True, exist_ok=True)
    fd = os.open(lock_dir / 'backend.lock', os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError as error:
        os.close(fd)
        raise RuntimeError(f'Another Workbench backend owns Case root {root.resolve()}') from error
    os.ftruncate(fd, 0)
    os.write(fd, json.dumps({'pid': os.getpid(), 'case_root': str(root.resolve())}).encode())
    os.fsync(fd)
    _lock_fd = fd


def release_workspace_lock() -> None:
    global _lock_fd
    if _lock_fd is not None:
        fcntl.flock(_lock_fd, fcntl.LOCK_UN)
        os.close(_lock_fd)
        _lock_fd = None


@lru_cache(maxsize=1)
def source_commit() -> str | None:
    try:
        result = subprocess.run(['git', '-C', str(PROJECT_ROOT), 'rev-parse', 'HEAD'],
                                capture_output=True, text=True, timeout=2, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    commit = result.stdout.strip()
    return commit if result.returncode == 0 and len(commit) == 40 else None


@lru_cache(maxsize=1)
def source_dirty() -> bool | None:
    try:
        result = subprocess.run(['git', '-C', str(PROJECT_ROOT), 'status', '--porcelain', '--untracked-files=no'],
                                capture_output=True, text=True, timeout=2, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return bool(result.stdout.strip()) if result.returncode == 0 else None


def frontend_build() -> dict:
    mode = os.environ.get('PREPFOAM_FRONTEND_MODE', 'unknown')
    if mode == 'dev':
        return {'mode': 'dev', 'build_sha256': None, 'reason': 'Vite serves mutable source; no immutable build exists'}
    manifest = PROJECT_ROOT / 'frontend/dist/.vite/manifest.json'
    if mode == 'preview' and manifest.is_file():
        return {'mode': 'preview', 'build_sha256': hashlib.sha256(manifest.read_bytes()).hexdigest()}
    return {'mode': mode, 'build_sha256': None, 'reason': 'No verified frontend build was configured'}


def identity() -> dict:
    return {'source_sha256': os.getenv('PREPFOAM_SOURCE_SHA256'), 'server_version': VERSION, 'source_commit': source_commit(), 'source_dirty': source_dirty(),
            'case_root': str(DEFAULT_CASES_ROOT), 'backend_port': _port('PREPFOAM_BACKEND_PORT'),
            'frontend_port': _port('PREPFOAM_FRONTEND_PORT'), 'frontend_build': frontend_build(),
            'workspace_lock': 'held' if _lock_fd is not None else 'not_enforced'}


def _port(key: str) -> int | None:
    raw = os.environ.get(key, '')
    return int(raw) if raw.isdigit() and 1 <= int(raw) <= 65535 else None


def readiness() -> dict:
    from core.jobs import history_available
    runtime = identity()
    checks = {'workspace': DEFAULT_CASES_ROOT.is_dir() and os.access(DEFAULT_CASES_ROOT, os.R_OK | os.X_OK),
              'job_history': history_available()}
    if runtime['frontend_build']['mode'] == 'preview':
        dist = PROJECT_ROOT / 'frontend/dist'
        checks.update(homepage=False, main_script=False)
        try:
            page = (dist / 'index.html').read_text()
            checks['homepage'] = bool(page)
            entry = json.loads((dist / '.vite/manifest.json').read_text())['index.html']['file']
            path = (dist / entry).resolve()
            checks['main_script'] = path.is_relative_to(dist.resolve()) and path.is_file() and entry in page
        except (OSError, KeyError, TypeError, ValueError):
            pass
    return {'ready': all(checks.values()), 'checks': checks, 'runtime': runtime}
