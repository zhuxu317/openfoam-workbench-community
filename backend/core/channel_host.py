"""Deployment-only capability for the fixed 576-cell channel verification.

This does not install a managed_native runtime or authorize its task types.
A local operator reviews on the actual host, then explicitly starts one
loopback server with that exact digest. Nothing is loaded from Case metadata.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import sys

from core import case_paths, channel_sandbox as sandbox, jobs
from core.config import PROJECT_ROOT


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def file_digest(path):
    if not path.is_file() or path.stat().st_mode & 0o6022 or path.stat().st_uid not in (0, os.getuid()):
        raise ValueError(f'Untrusted file: {path.name}')
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def recipe():
    from core.channel_teaching import configuration
    from core.case_preparation import pimple_files
    return pimple_files(configuration('constant_uniform'))


def hashes(files):
    return {name: hashlib.sha256(text.encode()).hexdigest() for name, text in files.items()}


def runtime_digest(root, commands=sandbox.COMMANDS, version='v2206'):
    paths = [root / sandbox.BUILD / 'bin' / cmd[0] for cmd in commands]
    if not all(os.access(path, os.X_OK) for path in paths):
        raise ValueError('Missing required binaries')
    paths.append(root / 'META-INFO/api-info')
    if f'api={version[1:]}' not in paths[-1].read_text().splitlines():
        raise ValueError(f'OpenCFD {version} required')
    for subdir in (root / sandbox.BUILD / 'lib', root / 'etc'):
        for path in subdir.rglob('*'):
            if path.is_file():
                paths.append(path)
    if any(not p.resolve(strict=True).is_relative_to(root) for p in paths):
        raise ValueError('OpenFOAM files escaped the reviewed root')
    return digest({str(p.relative_to(root)): file_digest(p) for p in paths})


def inspect(names):
    from core.solvers import V2206_ROOT
    return inspect_deployment(names, V2206_ROOT, 'v2206', sandbox.COMMANDS, sandbox.LIMITS,
                              recipe(), 'scripts/channel_service.py')


def diagnostics():
    """Read-only explanation. Never grants execution or substitutes for review."""
    if (platform.system(), platform.machine()) != ('Linux', 'x86_64'):
        return 'channel_platform_required'
    try:
        if sandbox.landlock_version() < 3:
            return 'channel_landlock_required'
    except OSError:
        return 'channel_landlock_required'
    return 'reviewed_channel_host_required'


def inspect_deployment(names, root, version, commands, limits, inputs, launcher):
    from core.plugin_workspace import db_path
    if (platform.system(), platform.machine()) != ('Linux', 'x86_64') or not os.getuid():
        raise ValueError('Non-root x86_64 Linux required')
    try:
        abi = sandbox.landlock_version()
    except OSError as exc:
        raise ValueError('Landlock ABI 3 unavailable. Use a compatible host and request a new independent review.') from exc
    if os.getuid() != os.geteuid() or abi < 3:
        raise ValueError('Landlock ABI 3 and unprivileged user required. Use a compatible Linux host with Landlock enabled, then request a new independent host review.')
    cases = case_paths.DEFAULT_CASES_ROOT
    if not names or len(names) > 16 or not all(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,63}', n) for n in names):
        raise ValueError('Review up to 16 explicit Case names')
    if (root.resolve(strict=True) != root or root.is_relative_to(cases) or cases.is_relative_to(root)
            or PROJECT_ROOT.is_relative_to(cases) or not cases.is_dir() or (cases / '.prepfoam').is_symlink() or cases.stat().st_uid != os.getuid()
            or cases.stat().st_mode & 0o022):
        raise ValueError('Use separate, private Case and runtime roots')
    paths = [launcher, 'backend/main.py']
    for directory in ('backend/core', 'backend/api'):
        paths.extend(str(p.relative_to(PROJECT_ROOT)) for p in (PROJECT_ROOT / directory).rglob('*.py'))
    reviewed = dict(host=platform.node(), boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip(),
                    uid=os.getuid(), cpu=min(os.sched_getaffinity(0)), workspace=str(cases),
                    workspace_inode=[cases.stat().st_dev, cases.stat().st_ino], case_names=sorted(set(names)),
                    job_registry=str(jobs._REGISTRY.db_path.resolve()), plugin_registry=str(db_path().resolve()),
                    root=str(root), runtime_sha256=runtime_digest(root, commands, version), runtime=version,
                    code_sha256=digest({name: file_digest(PROJECT_ROOT / name) for name in paths}),
                    python_sha256=file_digest(Path(sys.executable)),
                    seccomp_sha256=file_digest(sandbox.LIBDIR / 'libseccomp.so.2'),
                    commands=commands, limits=limits, inputs=hashes(inputs))
    return {**reviewed, 'review_sha256': digest(reviewed)}


@dataclass(frozen=True)
class Review:
    names: tuple[str, ...]
    review_sha256: str

    def verify(self):
        actual = inspect(self.names)
        if actual['review_sha256'] != self.review_sha256:
            raise ValueError('Host, package or policy changed since review')
        return actual


_review = None


def install(review: Review):
    global _review
    if type(review) is not Review or _review is not None:
        raise ValueError('Start a fresh service with one verified deployment review')
    review.verify()
    _review = review


def revoke():
    global _review
    _review = None


def reviewed(case):
    if _review and case.parent == case_paths.DEFAULT_CASES_ROOT and case.name in _review.names:
        return _review
    return None
