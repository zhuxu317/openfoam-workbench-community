"""Read-only OpenCFD runtime identity and algorithm compatibility evidence."""
from __future__ import annotations

from pathlib import Path
import os
import re
import subprocess

from core.case_fields import literal_dictionary
from core.config import settings

OPENCFD_VERSIONS = ('v2206', 'v2306', 'v2406', 'v2506', 'v2606')
APPLICATION = re.compile(r'^[A-Za-z][A-Za-z0-9_]{0,79}$')


def version_name(value) -> str:
    match = re.fullmatch(r'(?:OpenFOAM-)?v?(\d{4})(?:[._-](\d{6,8}))?', str(value or '').strip())
    return 'v' + match[1] if match else 'unknown'


def runtime_roots() -> dict[str, str]:
    installed = {f'stock-{v}': f'/data/openfoam/openfoam{v}' for v in ('2206','2306','2406','2506','2606') if Path(f'/data/openfoam/openfoam{v}/etc/bashrc').is_file()}
    return {**installed, **{'stock-default': settings.prepfoam_openfoam_root,
               'cht-default': settings.prepfoam_openfoam_cht_root}, **settings.prepfoam_openfoam_roots}


def runtime_record(runtime_id: str, root_path: str) -> dict:
    root = Path(root_path).expanduser().resolve()
    info, bashrc = root / 'META-INFO/api-info', root / 'etc/bashrc'
    text = info.read_text(errors='replace') if info.is_file() and info.stat().st_size <= 65536 else ''
    api = re.search(r'(?m)^\s*api\s*=\s*["\']?(\d{4})["\']?\s*$', text)
    patch = re.search(r'(?m)^\s*patch\s*=\s*["\']?(\d+)["\']?\s*$', text)
    version = version_name(api[1]) if api else 'unknown'
    package_version = ''
    if version != 'unknown' and Path('/usr/lib/openfoam/openfoam' + version[1:]).resolve() == root:
        try:
            package_version = subprocess.run(['dpkg-query', '-W', '-f=${Version}', 'openfoam' + version[1:]], capture_output=True, text=True, timeout=2, check=True).stdout.strip()
        except (OSError, subprocess.SubprocessError): pass
    return {'id': runtime_id, 'root': str(root), 'version': version,
            'package_version': package_version, 'release_channel': 'prerelease' if '~rc' in package_version else 'unclassified',
            'distribution': 'openfoam-com' if api else 'unknown', 'patch': patch[1] if patch else '',
            'in_target_range': version in OPENCFD_VERSIONS,
            'configured': bashrc.is_file(), 'status': 'not_probed', 'execution_verified': False}


def runtime_inventory() -> dict:
    return {'target_versions': list(OPENCFD_VERSIONS),
            'runtimes': [runtime_record(key, value) for key, value in runtime_roots().items() if value],
            'scope': 'Stock OpenCFD installations. FM FireFOAM execution support is retired.'}


def probe_runtime(runtime_id: str, application: str) -> dict:
    from fastapi import HTTPException
    roots = runtime_roots()
    if runtime_id not in roots or not roots[runtime_id]:
        raise HTTPException(404, 'Unknown configured OpenCFD runtime.')
    if not APPLICATION.fullmatch(application):
        raise HTTPException(422, 'Inspect a literal solver executable name.')
    record = runtime_record(runtime_id, roots[runtime_id])
    if not record['configured'] or not record['in_target_range']:
        return {**record, 'status': 'needs_review', 'reason': 'Select a configured stock v2206/v2306/v2406/v2506/v2606 installation with api-info.'}
    root = Path(record['root'])
    script = ('source "$1" "" >/dev/null 2>&1 || exit 1; '
              'printf "%s\\n" "$WM_PROJECT_VERSION" "$WM_PROJECT_DIR"; '
              'for tool in "$2" checkMesh blockMesh foamDictionary; do command -v "$tool" || printf "\\n"; done')
    try:
        result = subprocess.run(['bash', '-c', script, 'workbench-runtime-inspection', str(root / 'etc/bashrc'), application],
                                capture_output=True, text=True, timeout=12, check=True)
        rows = result.stdout.splitlines()
        if len(rows) != 6:
            raise ValueError('Unexpected identity output')
        observed_version, observed_root, executable, checkmesh, blockmesh, dictionary = rows
        identity_matches = version_name(observed_version) == record['version'] and Path(observed_root).resolve() == root
        def owned(path):
            return (bool(path) and Path(path).is_absolute() and Path(path).resolve().is_relative_to(root)
                    and Path(path).is_file() and os.access(path, os.X_OK))
        solver_available, mesh_available = owned(executable), owned(checkmesh)
        fingerprint = ''
        if identity_matches and solver_available and mesh_available:
            import hashlib, json
            paths=[Path(executable),Path(checkmesh),*sorted((Path(executable).parent.parent / 'lib').glob('*.so*'))]
            observations = [(str(p.resolve()), p.stat().st_size, p.stat().st_mtime_ns, p.stat().st_ctime_ns) for p in paths if p.is_file()]
            fingerprint = hashlib.sha256((json.dumps(observations) + (root / 'META-INFO/api-info').read_text() + (root / 'etc/bashrc').read_text()).encode()).hexdigest()
        return {**record, 'status': 'identity_verified' if identity_matches else 'identity_mismatch',
                'fingerprint': fingerprint, 'executable': executable if solver_available else '', 'checkmesh': checkmesh if mesh_available else '', 'bashrc': str(root / 'etc/bashrc'),
                'observed_version': observed_version, 'application': application,
                'solver_available': identity_matches and solver_available,
                'checkmesh_available': identity_matches and mesh_available,
                'blockmesh_available': identity_matches and owned(blockmesh),
                'dictionary_available': identity_matches and owned(dictionary),
                'reason': ('Runtime identity and executable paths checked. No solver or mesh utility was run.'
                           if identity_matches else 'Installation version or root mismatch. Check the selected OpenCFD bashrc.')}
    except (OSError, subprocess.SubprocessError, ValueError):
        return {**record, 'status': 'probe_failed', 'reason': 'Runtime identity could not be verified on this host.'}


def case_compatibility(case: Path, solver: dict) -> dict:
    version = version_name(solver.get('version'))
    if solver.get('versionSource') == 'profile-default': version = 'unknown'
    distribution = solver.get('distribution', 'unknown')
    values, unresolved = literal_dictionary(case, 'system/controlDict')
    return {'target_versions': list(OPENCFD_VERSIONS), 'declared_version': version,
            'distribution': distribution, 'application': values.get(('application',), solver.get('application', 'unknown')),
            'in_target_range': distribution == 'openfoam-com' and version in OPENCFD_VERSIONS,
            'runtime_status': 'not_probed', 'execution_verified': False,
            'control_unresolved': bool(unresolved),
            'residual_control_scope': 'SIMPLE: steady termination; PIMPLE: outer-corrector convergence within a time step. Inspect solver-specific controls and runTimeControl separately.'}
