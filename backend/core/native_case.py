"""Read-only native input closure and explicit stock runtime observations."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import subprocess

from fastapi import HTTPException

from core.case_fields import literal_dictionary, native_regions
from core.case_paths import safe_case_file
from core.config import settings

APPLICATIONS = ('simpleFoam', 'pimpleFoam', 'interFoam', 'buoyantPimpleFoam', 'chtMultiRegionSimpleFoam')
MAX_BYTES = 1_500_000_000
MAX_FILES = 4000
GEOMETRY_SUFFIXES = ('.stl', '.obj', '.ply', '.step', '.stp', '.vtp', '.stl.gz', '.obj.gz', '.ply.gz')
UNSAFE = re.compile(rb"#\s*(?:codeStream|calc|eval)\b|\bcode(?:Include|Options|Libs|Execute|Write|End)?\s*#\{|\b(?:coded\w*|systemCall)[\"']?\s*[;{]|\b(?:execute|write|end)Calls\s*\(")
INCLUDES = re.compile(rb'#[ \t]*(?:includeEtc|includeIfPresent|includeFunc|include)\b[^\r\n;]{1,1024}[\r\n;]')
LIBRARIES = {'libforces.so', 'libfieldFunctionObjects.so', 'libutilityFunctionObjects.so',
             'libsampling.so', 'libsolverFunctionObjects.so', 'libregionFunctionObjects.so',
             'libfvMotionSolvers.so', 'libdynamicFvMesh.so'}
LIBRARIES |= {name.removeprefix('lib').removesuffix('.so') for name in list(LIBRARIES)}


def strip_comments(text):
    return re.sub(r'/\*.*?\*/|//[^\n]*', '', text, flags=re.S)


def time_axis(case):
    control, _ = literal_dictionary(case, 'system/controlDict')
    application = control.get(('application',), '')
    schemes = ['system/fvSchemes', *[f'system/{r["name"]}/fvSchemes' for r in native_regions(case)]]
    observed = []
    for path in schemes:
        values, _ = literal_dictionary(case, path)
        if value := values.get(('ddtSchemes', 'default')):
            observed.append(value.split()[0])
    kind = 'pseudo' if 'localEuler' in observed else 'iteration' if observed and set(observed) == {'steadyState'} else 'time' if observed and set(observed) <= {'Euler', 'backward', 'CrankNicolson'} else 'unknown'
    if not observed and application in ('simpleFoam', 'chtMultiRegionSimpleFoam'):
        kind = 'iteration'
    return {'kind': kind, 'label': {'pseudo': 'Pseudo-time iteration', 'iteration': 'Iteration',
                                  'time': 'Physical time', 'unknown': 'Native time / step'}[kind],
            'unit': 's' if kind == 'time' else 'iterations' if kind != 'unknown' else '',
            'schemes': observed}


def eligible(case):
    values, _ = literal_dictionary(case, 'system/controlDict')
    if (case / '.prepfoam_configuration.json').exists() or values.get(('application',)) not in APPLICATIONS: return False
    from core.project_environment import stored, retired_fm
    if retired_fm(case): return False
    if stored(case): return True
    metadata = safe_case_file(case, '.viscfd_metadata.json')
    if metadata.is_file():
        if metadata.stat().st_size > 512000: return False
        try: profile = ((json.loads(metadata.read_text()).get('workflow') or {}).get('solverConfig') or {}).get('profile', '')
        except (ValueError, UnicodeError, AttributeError): return False
        version = re.search(r'-v(\d+)$', str(profile))
        if version and version[1] != '2306': return False
    return True


def declared_versions(case):
    rows = []
    def visit(value, source, depth=0):
        if depth > 5 or len(rows) >= 16 or not isinstance(value, dict): return
        for key, item in list(value.items())[:200]:
            if key in ('openfoam_version', 'source_version', 'target_version') and isinstance(item, (str, int)):
                rows.append({'source': source + '/' + key, 'value': str(item)[:80]})
            elif isinstance(item, dict): visit(item, source + '/' + key, depth + 1)
    for name in ('.prepfoam/tutorial-source.json', '.viscfd_metadata.json'):
        path = safe_case_file(case, name)
        if path.is_file() and path.stat().st_size <= 512000:
            try: visit(json.loads(path.read_text()), name)
            except (ValueError, UnicodeError): pass
    return rows


def runtime(application, case=None):
    if case is not None:
        from core.project_environment import bound_runtime
        selected = bound_runtime(case, application)
        if selected is not None: return selected
    root = Path(settings.prepfoam_openfoam_cht_root).expanduser()
    bashrc = root / 'etc/bashrc'
    api = root / 'META-INFO/api-info'
    if not bashrc.is_file() or not api.is_file() or not re.search(r'(?m)^api=2306\s*$', api.read_text()):
        raise HTTPException(422, 'Configure the stock OpenCFD v2306 runtime (PREPFOAM_OPENFOAM_CHT_ROOT).')
    script = 'source "$1" "" >/dev/null 2>&1 || exit; printf "%s\\n" "$WM_PROJECT_VERSION" "$WM_PROJECT_DIR"; command -v "$2"; command -v checkMesh'
    try:
        probe = subprocess.run(['bash', '-c', script, 'native-probe', str(bashrc), application],
                               capture_output=True, text=True, timeout=12, check=True)
        version, project, executable, checkmesh = probe.stdout.strip().splitlines()
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        raise HTTPException(422, 'The configured v2306 runtime or selected executable is unavailable.') from exc
    if version.lstrip('v') != '2306' or Path(project).resolve() != root.resolve() or not all(
            Path(p).resolve().is_relative_to(root.resolve()) for p in (executable, checkmesh)):
        raise HTTPException(422, 'Observed runtime identity does not match the selected stock v2306 installation.')
    return {'version': version, 'root': str(root.resolve()), 'bashrc': str(bashrc.resolve()),
            'executable': executable, 'checkmesh': checkmesh,
            'identity': hashlib.sha256((api.read_text() + bashrc.read_text() + executable).encode()).hexdigest()}


def preflight(case, *, probe_runtime=True):
    values, unresolved = literal_dictionary(case, 'system/controlDict')
    application = values.get(('application',), '')
    axis = time_axis(case)
    findings, dependencies, hashes, visited = [], [], {}, set()
    total = 0
    def finding(code, path, message, severity='error'):
        if len(findings) < 80:
            findings.append({'code': code, 'path': path, 'message': message, 'severity': severity})
    from core.solver_systems import review_status, MARKER
    transition = review_status(case)
    if transition and transition['requires_review']:
        finding('solver_change_review_required', MARKER, 'Complete and review the current target solver inputs before startup.')
    if not eligible(case):
        finding('unsupported_scope', 'system/controlDict', 'Use a prepared unmanaged stock Case and a supported Project environment. Unbound legacy startup remains stock v2306. Supported applications: ' + ', '.join(APPLICATIONS))
    if axis['kind'] == 'unknown':
        finding('time_scheme_unknown', 'system/fvSchemes', 'Review the native ddt scheme before selecting a step bound.')
    for issue in unresolved:
        checked_include = issue.get('code') == 'function_entry' and re.match(r'#\s*include(?:Etc|IfPresent|Func)?\b', issue.get('expression', ''))
        if issue.get('code') not in ('directive',) and not checked_include:
            finding('control_unresolved', 'system/controlDict', 'The control dictionary contains unresolved syntax; inspect its source.')
            break
    initial = safe_case_file(case, '0')
    if not initial.is_dir():
        finding('initial_fields_missing', '0', 'Provide prepared native initial fields in 0; startup does not execute Allrun or copy 0.orig.')
    for path in ('system/controlDict', 'system/fvSchemes', 'system/fvSolution'):
        # Regional solvers can own numerical dictionaries separately.
        if not (case / path).is_file() and not (application.startswith('cht') and path != 'system/controlDict'):
            finding('missing_dictionary', path, 'Required native dictionary is missing.')
    target = None
    if probe_runtime and application in APPLICATIONS:
        try:
            target = runtime(application, case=case)
        except HTTPException as exc:
            finding('runtime_unavailable', 'runtime', str(exc.detail))
    runtime_root = Path(target['root']) if target else None

    def inspect(path, stack=()):
        nonlocal total
        relative = str(path.relative_to(case)) if path.is_relative_to(case) else 'OpenFOAM/etc/' + str(path.relative_to(runtime_root / 'etc'))
        if path in stack:
            finding('include_cycle', relative, 'Recursive dictionary include needs review.'); return
        if path in visited:
            return
        visited.add(path)
        if len(visited) > MAX_FILES:
            raise HTTPException(422, 'Native input closure exceeds 4,000 files.')
        if not path.is_file() or path.is_symlink():
            finding('missing_dependency', relative, 'Missing or symbolic-link input; use a self-contained Case.'); return
        asset = path.is_relative_to(case / 'constant/triSurface') and path.name.lower().endswith(GEOMETRY_SUFFIXES)
        if path.suffix == '.gz' and not asset:
            finding('compressed_input', relative, 'Expand compressed native inputs before startup so dependencies can be inspected completely.')
        total += path.stat().st_size
        if total > MAX_BYTES:
            raise HTTPException(422, 'Native startup input snapshot exceeds 1.5 GB.')
        digest = hashlib.sha256(); carry = b''; unsafe = False; header = b''; tail = b''; directives = []; binary = False
        with path.open('rb') as handle:
            while data := handle.read(1024 * 1024):
                digest.update(data)
                if not header:
                    binary = bool(re.search(rb'\bFoamFile\s*\{[^{}]*\bformat\s+binary\s*;', data[:8192]))
                unsafe |= not asset and bool(UNSAFE.search(carry + data))
                if not asset and (binary or path.stat().st_size > 2_000_000):
                    for match in INCLUDES.finditer(carry + data):
                        if match.end() > len(carry) and len(directives) < 129: directives.append(match[0].decode(errors='replace'))
                carry = data[-4096:]
                if len(header) < 65536: header += data[:65536 - len(header)]
                tail = (tail + data)[-65536:]
        hashes[relative] = digest.hexdigest()
        if asset: return ''
        text = strip_comments((path.read_text(errors='replace') if path.stat().st_size <= 2_000_000 else header.decode(errors='replace') + '\n' + tail.decode(errors='replace')))
        if directives:
            text += '\n' + '\n'.join(d for d in dict.fromkeys(directives) if d.strip() not in text)
        if (unsafe if binary or path.stat().st_size > 2_000_000 else UNSAFE.search(text.encode())):
            finding('executable_input', relative, 'Executable dictionary code or external commands require a separate reviewed workflow.')
        for libs in re.findall(r'\b(?:libs|[A-Za-z_][A-Za-z0-9_]*Libs|libraries)\s*\(([^()]*)\)', text, re.I):
            unknown = [s.strip('"\'') for s in libs.split() if s.strip('"\'') not in LIBRARIES]
            if unknown: finding('external_library', relative, 'Review external libraries: ' + ', '.join(unknown)[:300])
        for match in re.finditer(r'#\s*(includeEtc|includeIfPresent|include|includeFunc)\s+([^\r\n;]+)', text):
            mode, raw = match.groups(); raw = raw.strip().strip('"<>')
            row = {'source': relative, 'directive': mode, 'reference': raw[:300], 'status': 'unresolved'}
            if len(dependencies) >= 128:
                finding('dependency_limit', relative, 'Include closure exceeds 128 references.'); break
            dependencies.append(row)
            if mode == 'includeFunc' or '$' in raw or not raw or raw.startswith('/') or '\\' in raw:
                finding('include_unresolved', relative, 'Resolve this include explicitly before native startup: ' + raw[:200]); continue
            base = runtime_root / 'etc' if mode == 'includeEtc' and runtime_root else path.parent
            candidate = base / raw
            resolved = candidate.resolve()
            allowed = runtime_root / 'etc' if mode == 'includeEtc' and runtime_root else case
            if mode == 'includeEtc' and not runtime_root:
                finding('runtime_include_unresolved', relative, 'Runtime include needs the configured installation.'); continue
            if not resolved.is_relative_to(allowed.resolve()) or any(p.is_symlink() for p in [candidate, *candidate.parents] if p.is_relative_to(allowed)):
                finding('external_dependency', relative, 'Include escapes the permitted input root: ' + raw[:200]); continue
            candidate = resolved
            if not candidate.is_file() and mode == 'includeIfPresent':
                row['status'] = 'optional_missing'; continue
            if candidate.name.lower().endswith(GEOMETRY_SUFFIXES):
                finding('geometry_dictionary_include', relative, 'Geometry assets cannot serve as dictionary includes; review the referenced file role.'); continue
            row['status'] = 'present' if candidate.is_file() else 'missing'
            inspect(candidate, (*stack, path))
        for match in re.finditer(r'\b(?:file|fileName|directory|outputPath|outputDir)\s+"?([^;"\s]+)"?\s*;', text):
            name = match[1]
            if name.startswith('/') or '..' in Path(name).parts or '$' in name:
                finding('external_data_reference', relative, 'Review external or expanded data reference: ' + name[:200])
        return text

    for root in ('0', 'constant', 'system'):
        folder = safe_case_file(case, root)
        if not folder.is_dir(): continue
        for path in sorted(folder.rglob('*')):
            if path.is_symlink():
                finding('symlink_input', str(path.relative_to(case)), 'Replace symbolic-link inputs with self-contained files.'); continue
            if path.is_file():
                # Mesh arrays and CAD are copied verbatim; only dictionaries need include parsing.
                inspect(path)
    regions = native_regions(case)
    for region in [r['name'] for r in regions] or ['']:
        base = f'constant/{region}/polyMesh' if region else 'constant/polyMesh'
        for name in ('points', 'faces', 'owner', 'boundary'):
            if not any((case / (base + '/' + name + suffix)).is_file() for suffix in ('', '.gz')):
                finding('mesh_missing', base + '/' + name, 'Prepared native mesh input is missing.')
    if any(p.endswith('momentumTransport') for p in hashes) and not any(p.endswith('turbulenceProperties') for p in hashes):
        finding('version_transport', 'constant/momentumTransport', 'Foundation momentumTransport requires review for OpenCFD v2306; preserve model coefficients.')
    if any(p.endswith('fvOptions') and re.search(r'\btype\s+semiImplicitSource\s*;', (case / p).read_text(errors='replace')) for p in hashes if not p.startswith('OpenFOAM/')):
        finding('version_source', 'constant/fvOptions', 'Foundation semiImplicitSource needs an explicit v2306 model review.')
    finding('scientific_review', 'Case', 'Unknown custom physics and pressure conventions remain a human/agent review; startup success does not establish correctness.', 'warning')
    return {'application': application, 'axis': axis, 'runtime': target, 'declared_versions': declared_versions(case), 'regions': regions,
            'dependencies': dependencies, 'findings': findings, 'input_hashes': hashes,
            'snapshot_bytes': total, 'ready': not any(f['severity'] == 'error' for f in findings)}
