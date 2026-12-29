"""Read-only solver discovery within the Case's verified stock installation."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re

from fastapi import HTTPException

from core import project_environment
from core.case_fields import literal_dictionary
from core.openfoam_compatibility import APPLICATION

MAX_METADATA_BYTES = 24_000_000
MAX_ENTRIES = 20_000
MANIFESTS = ('manifest.txt', 'manifest-modules.txt', 'manifest-plugins.txt')
COMMON = ('simpleFoam', 'pimpleFoam', 'interFoam', 'buoyantPimpleFoam',
          'chtMultiRegionSimpleFoam', 'rhoPimpleFoam', 'fireFoam')


def _owned_file(path: Path, root: Path) -> bool:
    return path.is_file() and path.resolve().is_relative_to(root)


def _source_names(root: Path):
    names, observations = {}, []
    total = 0

    def read(path):
        nonlocal total
        if not _owned_file(path, root):
            return ''
        size = path.stat().st_size
        total += size
        if total > MAX_METADATA_BYTES:
            raise ValueError('Solver metadata exceeds the bounded discovery size.')
        with path.open('rb') as stream:
            raw = stream.read(MAX_METADATA_BYTES + 1)
        if len(raw) > MAX_METADATA_BYTES:
            raise ValueError('Solver metadata exceeds the bounded discovery size.')
        observations.append((str(path.relative_to(root)), hashlib.sha256(raw).hexdigest()))
        return raw.decode(errors='replace')

    def add(application, category, evidence):
        if APPLICATION.fullmatch(application):
            names.setdefault(application, {'category': category, 'evidence': evidence})

    for filename in MANIFESTS:
        path = root / 'META-INFO' / filename
        for match in re.finditer(r'(?m)\tapplications/solvers/([^\r\n\t]+)/Make/files\s*$', read(path)):
            parts = match[1].split('/')
            add(parts[-1], parts[0] if len(parts) > 1 else 'other', 'installation-manifest')
        if len(names) > MAX_ENTRIES:
            raise ValueError('Solver metadata exceeds the bounded discovery count.')

    sources = root / 'applications/solvers'
    if sources.is_dir() and sources.resolve().is_relative_to(root):
        visited = 0
        for folder, directories, files in os.walk(sources, followlinks=False):
            visited += 1
            if visited > MAX_ENTRIES:
                raise ValueError('Solver sources exceed the bounded discovery count.')
            directories[:] = [name for name in directories if not (Path(folder) / name).is_symlink()]
            if Path(folder).name != 'Make' or 'files' not in files:
                continue
            relative = Path(folder).relative_to(sources).parts
            text = read(Path(folder) / 'files')
            match = re.search(r'(?m)^\s*EXE\s*=\s*\$\(FOAM_APPBIN\)/([A-Za-z][A-Za-z0-9_]{0,79})\s*$', text)
            if match:
                add(match[1], relative[0] if len(relative) > 2 else 'other', 'solver-make-files')

    # Binary-only installations can omit sources and manifests. Literal stock
    # tutorial applications are evidence; executable suffixes alone are not.
    if not names:
        tutorials = root / 'tutorials'
        visited = 0
        if tutorials.is_dir() and tutorials.resolve().is_relative_to(root):
            for folder, directories, files in os.walk(tutorials, followlinks=False):
                visited += 1
                if visited > MAX_ENTRIES:
                    raise ValueError('Tutorial metadata exceeds the bounded discovery count.')
                directories[:] = [name for name in directories if not (Path(folder) / name).is_symlink()]
                relative = Path(folder).relative_to(tutorials).parts
                if not relative:
                    continue
                if relative[0] in {'resources', 'preProcessing', 'postProcessing', 'mesh'}:
                    directories[:] = []
                    continue
                if 'controlDict' not in files or Path(folder).name != 'system':
                    continue
                text = re.sub(r'/\*.*?\*/|//[^\n]*', '', read(Path(folder) / 'controlDict'), flags=re.S)
                match = re.search(r'(?m)^\s*application\s+([A-Za-z][A-Za-z0-9_]{0,79})\s*;', text)
                if match:
                    add(match[1], relative[0], 'literal-stock-tutorial')
    return names, observations


def discover(runtime: dict, application: str) -> dict:
    root = Path(runtime['root']).resolve()
    executable = Path(runtime['executable'])
    bindir = executable.parent.resolve()
    if not bindir.is_relative_to(root) or not _owned_file(executable, root):
        raise ValueError('The verified application is outside its installation.')
    names, observations = _source_names(root)
    if application not in names:
        names[application] = {'category': 'current-case', 'evidence': 'verified-bound-application'}
    from core.native_case import APPLICATIONS
    from core.solvers import SOLVERS
    rows = []
    for name, metadata in sorted(names.items(), key=lambda row: row[0].casefold()):
        path = bindir / name
        if not _owned_file(path, root) or not os.access(path, os.X_OK):
            continue
        observed = path.stat()
        observations.append((name, str(path.resolve()), observed.st_size, observed.st_mtime_ns, observed.st_ctime_ns, observed.st_mode))
        profiles = [p.key for p in SOLVERS if not p.key.startswith('fm-')
                    and p.application == name and p.openfoam_version == runtime['version']
                    and Path(p.bashrc).resolve() == Path(runtime['bashrc']).resolve()]
        rows.append({'application': name, **metadata, 'installed': True,
                     'selected': name == application, 'common': name in COMMON,
                     'integration': 'native-preflight' if name in APPLICATIONS else 'profile-adapter' if profiles else 'native-files',
                     'profiles': profiles, 'execution_verified': False})
    revision = hashlib.sha256(json.dumps([runtime['fingerprint'], observations], sort_keys=True).encode()).hexdigest()
    partial = not any(row['evidence'] != 'verified-bound-application' for row in rows)
    return {'status': 'partial' if partial else 'available', 'solvers': rows, 'catalog_revision': revision,
            'coverage': sorted({row['evidence'] for row in rows}),
            'reason': 'Only the saved application could be identified; installed solver metadata is unavailable.' if partial else '',
            'count': len(rows), 'cache_policy': 'Fresh discovery on every request; no saved or cross-runtime cache.'}


def runtime_solver_catalog_payload(case: Path) -> dict:
    state = project_environment.get(case, include_inventory=False)
    response = {'case_path': str(case), 'environment_revision': state['revision'],
                'application': state['application'], 'runtime': None, 'solvers': [],
                'execution_verified': False,
                'scope': 'Installed executable discovery only. Configuration adapters, preflight and run permission remain separate.'}
    if state['status'] != 'bound':
        return {**response, 'status': state['status'], 'reason': 'Save a stock Project environment binding first.'}
    binding = state['record']['binding']
    response['runtime'] = {key: binding.get(key) for key in ('id', 'version', 'distribution', 'release_channel', 'package_version')}
    try:
        runtime = project_environment.bound_runtime(case, state['application'])
        return {**response, **discover(runtime, state['application'])}
    except HTTPException as exc:
        return {**response, 'status': 'needs_review', 'reason': str(exc.detail)}
    except (OSError, ValueError) as exc:
        return {**response, 'status': 'discovery_unavailable', 'reason': str(exc)}
