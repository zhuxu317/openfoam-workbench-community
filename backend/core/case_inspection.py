"""Bounded, snapshot-consistent static inspection; never executes OpenFOAM or AI."""
from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path
import re
import stat
import tempfile
from datetime import datetime, timezone

from fastapi import HTTPException

from core.case_check import build_case_check, _balanced_block, _latest_checkmesh, _mesh_evidence
from core.blockmesh_import import parse_blockmesh_summary
from core.harness_context import load_selection
from core.case_context import TRACKED_SIDECARS
from core.fm_mesh_publish import publication_status

MAX_FILES = 6000
MAX_TEXT = 4_000_000
MAX_POINTS = 64_000_000
MAX_TOTAL = 96_000_000
MESH_FILES = {'points', 'faces', 'owner', 'neighbour', 'boundary'}


def json_object(path):
    if not path.exists():
        return {}
    try:
        value = json.loads(path.read_text())
        json.dumps(value, allow_nan=False)
        if not isinstance(value, dict):
            raise ValueError()
        return value
    except (UnicodeError, ValueError):
        fail(422, 'invalid_saved_metadata')


def saved_workflow(metadata):
    workflow = metadata.get('workflow') if metadata.get('workflow') is not None else {}
    objects = ('geometry', 'geometry.params', 'suppression', 'solverConfig', 'physicalModel', 'physicalModel.pyrolysis')
    arrays = ('geometry.stack', 'sources', 'suppression.sprinklers')
    for key, expected in [('', dict), *((p, dict) for p in objects), *((p, list) for p in arrays)]:
        value = workflow
        for part in key.split('.') if key else []:
            value = value.get(part) if isinstance(value, dict) else None
        if value is not None and not isinstance(value, expected):
            fail(422, 'invalid_saved_metadata')
        if key in ('sources', 'suppression.sprinklers') and value and any(not isinstance(row, dict) for row in value):
            fail(422, 'invalid_saved_metadata')
    labels = workflow.get('labels')
    if labels is not None and not isinstance(labels, (dict, list)):
        fail(422, 'invalid_saved_metadata')
    if isinstance(labels, dict) and not isinstance(labels.get('labels', []), list):
        fail(422, 'invalid_saved_metadata')
    for source in workflow.get('sources') or []:
        if source.get('patch_creation') is not None and not isinstance(source['patch_creation'], dict):
            fail(422, 'invalid_saved_metadata')
    return workflow


def fail(status, code):
    raise HTTPException(status, {'code': code, 'status': 'not_checked',
                                 'message': 'Static inspection could not obtain a bounded, consistent, in-workspace input snapshot.'})


def inventory(case):
    """Stat inputs, including large mesh files, without following symlinks."""
    result = {}
    roots = ['system', 'constant', '0', '0.orig', '.prepfoam']
    for name in roots:
        root = case / name
        if root.is_symlink():
            fail(403, 'unsafe_case_input')
        if not root.exists():
            continue
        for directory, dirs, files in os.walk(root, followlinks=False):
            # Opening the workspace refreshes these derived Codex summaries atomically.
            # They are never snapshot inputs. Do not mask changes to actual case files.
            if Path(directory) == case / '.prepfoam' and 'agent' in dirs:
                if (Path(directory) / 'agent').is_symlink():
                    fail(403, 'unsafe_case_input')
                dirs.remove('agent')
            dirs[:] = sorted(d for d in dirs if d not in ('revisions', 'references', 'results'))
            for name in sorted(dirs + files):
                path = Path(directory) / name
                info = path.lstat()
                if stat.S_ISLNK(info.st_mode):
                    fail(403, 'unsafe_case_input')
                if not stat.S_ISREG(info.st_mode) and not stat.S_ISDIR(info.st_mode):
                    fail(403, 'unsafe_case_input')
                result[path.relative_to(case).as_posix()] = (info.st_mode, info.st_size, info.st_mtime_ns, info.st_ctime_ns, info.st_ino)
                if len(result) > MAX_FILES:
                    fail(413, 'inspection_file_limit')
    for name in set(TRACKED_SIDECARS) | {'.viscfd_metadata.json', 'freeform.scad', 'log.checkMesh', '.prepfoam_surface_film.json', '.prepfoam_validation.json'}:
        path = case / name
        if path.is_symlink():
            fail(403, 'unsafe_case_input')
        if path.exists():
            info = path.lstat()
            if not stat.S_ISREG(info.st_mode):
                fail(403, 'unsafe_case_input')
            result[name] = (info.st_mode, info.st_size, info.st_mtime_ns, info.st_ctime_ns, info.st_ino)
    if sum(v[1] for n, v in result.items() if stat.S_ISREG(v[0]) and 'polyMesh' not in Path(n).parts) > 256_000_000:
        fail(413, 'inspection_source_limit')
    return result


def bounded_read(case, relative, limit, tail=False):
    # Open each path component relative to a pinned directory FD: no symlink race.
    fd = os.open(case, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        parts = Path(relative).parts
        for part in parts[:-1]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
        source = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
        with os.fdopen(source, 'rb') as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode):
                fail(403, 'unsafe_case_input')
            if info.st_size > limit:
                if not tail:
                    fail(413, 'inspection_input_limit')
                stream.seek(-limit, os.SEEK_END)
            data = stream.read(limit + 1)
            if len(data) > limit:
                fail(409, 'inspection_inputs_changed')
            return data
    except OSError:
        fail(409, 'inspection_inputs_changed')
    finally:
        os.close(fd)


def evidence_signature(files):
    return hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()


def inspection_current(case, revision, report):
    if not report or revision != report.get('input_revision'):
        return False
    try:
        if (report.get('mesh') or {}).get('quality_status') == 'regional_check_recorded':
            from core.ventola_mesh import evidence
            if not (evidence(case) or {}).get('preview'):
                return False
        return evidence_signature(inventory(case)) == report.get('evidence_revision')
    except HTTPException:
        return False


def points_bounds(path):
    if not path.is_file():
        return {'status': 'not_checked', 'reason': 'No bounded points input available'}
    with path.open(errors='replace') as stream:
        header = stream.read(2048)
        if re.search(r'\bformat\s+binary\s*;', header):
            return {'status': 'unsupported', 'reason': 'Binary points require a separately validated reader'}
        stream.seek(0)
        low, high, count, expected = [math.inf] * 3, [-math.inf] * 3, 0, None
        for line in stream:
            if expected is None:
                if re.fullmatch(r'\s*\d+\s*', line):
                    expected = int(line)
                continue
            match = re.fullmatch(r'\s*\(\s*([-+\d.eE]+)\s+([-+\d.eE]+)\s+([-+\d.eE]+)\s*\)\s*', line)
            if match:
                try:
                    xyz = [float(x) for x in match.groups()]
                except ValueError:
                    return {'status': 'unsupported', 'reason': 'Invalid coordinate syntax'}
                if not all(math.isfinite(x) for x in xyz):
                    return {'status': 'unsupported', 'reason': 'Non-finite mesh coordinates'}
                low = [min(a, b) for a, b in zip(low, xyz)]
                high = [max(a, b) for a, b in zip(high, xyz)]
                count += 1
    if not count or count != expected:
        return {'status': 'unsupported', 'reason': 'Points layout/count is not supported by this static reader'}
    return {'status': 'observed', 'min': low, 'max': high, 'point_count': count, 'source': 'constant/polyMesh/points'}


def _snapshot(case, target, files):
    evidence, skipped, total = {}, [], 0
    for name, info in sorted(files.items()):
        if not stat.S_ISREG(info[0]):
            continue
        parts = Path(name).parts
        mesh = 'polyMesh' in parts
        log = name == 'log.checkMesh' or (name.startswith('.prepfoam/blockmesh/') and name.endswith(('checkMesh.log', 'log.checkMesh')))
        selected = (parts[0] in ('0', '0.orig', 'system', 'constant') or
                    name in ('.viscfd_metadata.json', 'freeform.scad', '.prepfoam_surface_film.json',
                             '.prepfoam/harness-context.json', '.prepfoam/blockmesh-state.json',
                             '.prepfoam/fm-mesh-published.json') or log)
        selected = selected or name in ('.prepfoam_validation.json', '.prepfoam_configuration.json', '.prepfoam/preparation.json')
        if not selected or 'triSurface' in parts or (mesh and parts[-1] not in ('points', 'boundary')):
            continue
        limit = 256_000 if log else MAX_POINTS if mesh and parts[-1] == 'points' else MAX_TEXT
        if info[1] > limit and not log:
            if parts[-1] == 'points':
                skipped.append({'source': name, 'status': 'not_checked', 'reason': 'Points exceed static inspection size budget'})
                continue
            if parts[0] in ('0', '0.orig'):
                skipped.append({'source': name, 'status': 'not_checked', 'reason': 'Field exceeds static inspection size budget'})
                continue
            fail(413, 'inspection_input_limit')
        data = bounded_read(case, name, limit, tail=log)
        total += len(data)
        if total > MAX_TOTAL:
            fail(413, 'inspection_total_limit')
        dest = target / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
        os.utime(dest, ns=(info[2], info[2]))
        evidence[name] = {'source': name, 'sha256': hashlib.sha256(data).hexdigest(),
                          'hash_scope': 'tail' if log and info[1] > limit else 'full',
                          'size_bytes': info[1], 'modified_at': datetime.fromtimestamp(info[2] / 1e9, timezone.utc).isoformat()}
    return evidence, skipped


def build_case_inspection(case: Path, case_id: str, revision):
    before = inventory(case)
    input_revision = revision(case)
    with tempfile.TemporaryDirectory(prefix='workbench-static-check-') as tmp:
        # macOS temp roots can use /var while safe_case_file resolves /private/var.
        target = Path(tmp).resolve(strict=True)
        evidence, skipped = _snapshot(case, target, before)
        metadata = json_object(target / '.viscfd_metadata.json')
        workflow = saved_workflow(metadata)
        from core.case_configuration import step_mesh_status, reconcile_step_mesh_workflow
        step_mesh = step_mesh_status(case)
        workflow = reconcile_step_mesh_workflow(target, workflow, mesh_status=step_mesh)
        for sidecar in ('.prepfoam_validation.json', '.prepfoam/harness-context.json', '.prepfoam/blockmesh-state.json'):
            json_object(target / sidecar)
        from core.case_fields import native_regions
        region_names = [r['name'] for r in native_regions(target)]
        mesh_exists = 'constant/polyMesh/points' in before or bool(region_names and all(
            any(f'constant/{name}/polyMesh/{entry}{suffix}' in before for suffix in ('', '.gz'))
            for name in region_names for entry in MESH_FILES))
        base = build_case_check(target, workflow, mesh_exists=mesh_exists)
        stage = base['setup_guide']['stage']
        preparation = stage in ('geometry', 'mesh', 'solver')
        findings = []

        def finding(code, severity, observed, basis, action, sources=(), status='observed', impact=None, location=None):
            if impact is None:
                impact = {'error': 'Blocks advancing the saved Case to executable validation.',
                          'warning': 'Requires review before relying on this configuration or its existing evidence.',
                          'info': 'Limits the inspection scope or identifies preparation for a later stage; not a current run failure.'}[severity]
            findings.append({'id': code, 'severity': severity, 'status': status, 'observed': observed,
                             'basis': basis, 'impact': impact, 'suggested_action': action,
                             'evidence': [evidence.get(s, {'source': s, 'status': 'absent'}) for s in sources],
                             'location': location})

        draft = json_object(target / '.prepfoam_configuration.json')
        region_evidence = None
        if region_names or draft.get('region_model'):
            from core.region_model import region_context
            region_evidence = region_context(target)
            for item in region_evidence['issues']:
                finding('region:'+item['object']+':'+item['code']+':'+item['field'], 'warning', item['message'],
                        'Literal native region/field/interface evidence and saved assignments; no OpenFOAM command was executed.',
                        item['action'], [item['field']], location={'section':'regions_interfaces','entity':item['object'],'field':None,'file':item['field'],'line':None})
        if draft:
            from core.case_configuration import Configuration
            from core.case_preparation import preparation_status
            checked_draft = Configuration.model_validate(draft)
            native_status = preparation_status(target, checked_draft)
            generated = native_status['status'] == 'native_generated'
            stage = 'native_generated' if generated else 'configuration_draft'
            preparation = True
            finding('configuration-native-generated' if generated else 'configuration-draft-not-prepared', 'info',
                    {'materials': len(checked_draft.materials), 'ignitors': len(checked_draft.ignitors),
                     'sprinklers': len(checked_draft.sprinklers), 'film_intent': checked_draft.surface_film is not None,
                     'native_preparation': native_status},
                    'Native input hashes and compiler receipt are current; runtime validation is still absent.' if generated else
                    'Versioned scientific intentions are unprepared or their preparation is outdated.',
                    'Review explicit mesh and runtime validation separately.' if generated else
                    'Review unknown parameters and material scope before an explicit preparation workflow.',
                    ('.prepfoam_configuration.json', '.prepfoam/preparation.json'), status='observed' if generated else 'not_checked')
            if checked_draft.backward_step:
                from core.case_preparation import assess
                from core.rans_step import input_location, native_findings
                assessment = assess(checked_draft)
                for row in assessment['findings']:
                    finding('rans-input:' + row['code'] + ':' + row.get('field', ''), row['severity'],
                            row.get('observed', row.get('field')), 'Saved versioned SST step requirements.',
                            row.get('question', 'Review the selected model combination and supported step inputs.'),
                            ('.prepfoam_configuration.json',), location=input_location(row.get('field', '')))
                if assessment['can_generate']:
                    for row in native_findings(target, checked_draft):
                        finding(row['code'] + ':' + row['field'], 'error', row['field'],
                                'Exact model-consistent fields, typed source patches and saved values are required.',
                                row['question'], (row['location']['file'],), location=row['location'])
                if not generated:
                    finding('rans-native-evidence-stale', 'warning', native_status,
                            'Native files and saved settings need a current controlled preparation receipt.',
                            'Save settings, review native preview and apply; then assess mesh and runtime evidence separately.',
                            ('.prepfoam/preparation.json',))
                if not step_mesh or step_mesh['status'] != 'current':
                    finding('rans-mesh-evidence-stale', 'warning', 'Mesh evidence absent or stale',
                            'A current native input bundle alone does not prove mesh validity.',
                            'Review a separate bounded mesh quality check with input hashes; startup is not convergence.',
                            ('system/blockMeshDict', 'constant/polyMesh/points'), location={'node':'mesh_overview'})
            if checked_draft.inlet_function:
                from core.case_preparation import pimple_files
                inlet = checked_draft.inlet_function
                try:
                    expected = pimple_files(checked_draft)
                except ValueError:
                    expected = {}
                    finding('inlet-function-needs-inputs', 'warning', 'The saved inlet cannot yet be compiled with the other Case inputs.',
                            'The selected v2206 adapter rejected the complete saved configuration before file generation.',
                            'Review the inlet table and the preparation findings in Manual setup.',
                            ('.prepfoam_configuration.json',),
                            location={'section': 'boundary_conditions', 'entity': inlet.patch, 'field': 'U', 'file': '0/U', 'line': None})
                names = ['0/U', *(name for name in expected if name.startswith(f'constant/boundaryData/{inlet.patch}/'))]
                for name in names:
                    path = target / name
                    if name not in expected:
                        continue
                    actual = path.read_text() if path.is_file() else None
                    if actual == expected[name]:
                        continue
                    if actual is None and not generated and not any((target / other).exists() for other in names):
                        if name != '0/U':
                            continue
                        severity, status = 'info', 'not_checked'
                        message = 'The inlet function is saved but native boundary files have not been generated.'
                    else:
                        severity, status = 'warning', 'observed' if actual is not None else 'not_checked'
                        message = 'The native inlet file differs from the saved boundary definition.' if actual is not None else 'A required inlet function file is missing.'
                    lines = actual.splitlines() if actual else []
                    line = next((i for i, text in enumerate(lines, 1) if text.strip().startswith(inlet.patch)), None)
                    finding(f'inlet-function-file:{name}', severity, message,
                            'Saved function settings and bounded native file content were compared without executing a solver.',
                            'Review the file difference, then adopt supported file values or preview regenerated inputs.',
                            (name, '.prepfoam_configuration.json'), status=status,
                            location={'section': 'boundary_conditions', 'entity': inlet.patch, 'field': 'U',
                                      'file': name, 'line': line})
            for group in ('materials', 'ignitors', 'sprinklers', 'monitors'):
                for component in draft.get(group, []):
                    rti = (group == 'sprinklers' and
                           component['parameters'].get('activation_mode', {}).get('value') == 'rti')
                    unknown = [key for key, value in component['parameters'].items()
                               if value['status'] == 'unknown' and not (rti and key == 'activation_time')]
                    if unknown:
                        finding(f'draft-unknown:{group}:{component["name"]}', 'info', unknown,
                                'Unknown values remain null; no physical defaults were substituted.',
                                'Supply traceable values before preparing this component.', ('.prepfoam_configuration.json',))

        for item in base['issues']:
            if item['code'].startswith('checkmesh-'):
                continue
            severity = item['severity']
            if preparation and (item['code'].startswith('missing-') or item['code'] in ('solver-unselected', 'mesh-absent')):
                severity = 'info'
            code = item['code'] + ':' + hashlib.sha256(item['message'].encode()).hexdigest()[:10]
            sources = item.get('sources') or ['system/controlDict']
            if item['code'].startswith('mesh-'):
                sources = ['constant/polyMesh/points', '.prepfoam/blockmesh-state.json']
            if item['code'].startswith(('field-', 'empty-')):
                sources = [n for n in evidence if n.startswith(('0/', '0.orig/'))] + ['constant/polyMesh/boundary']
            location = None
            if item.get('source_file'):
                source = item['source_file']
                if source in evidence:
                    lines = (target / source).read_text(errors='replace').splitlines()
                    marker = item.get('patch') if item['code'] == 'empty-patch-mismatch' else 'boundaryField'
                    line = next((i for i, text in enumerate(lines, 1) if text.strip().split(maxsplit=1)[0:1] == [marker]), None)
                    location = {'section': 'boundary_conditions', 'entity': item.get('patch'),
                                'field': item.get('field'), 'file': source, 'line': line}
            finding(code, severity, item['message'], 'Existing deterministic case-check rule; future preparation inputs are not run blockers at this stage.',
                    'Review the indicated input before advancing to executable validation.', sources, location=location)

        params = (workflow.get('geometry') or {}).get('params') or {}
        scene_bounds = params.get('domain_bounds')
        background = {'status': 'not_checked', 'source': 'system/blockMeshDict'}
        if (target / 'system/blockMeshDict').is_file():
            try:
                from core.blockmesh_import import _strip_comments
                dictionary = _strip_comments((target / 'system/blockMeshDict').read_text())
                if re.search(r'[#\$]', dictionary):
                    raise ValueError('Unresolved directives')
                vertices = parse_blockmesh_summary(target / 'system/blockMeshDict')['vertices']
                if vertices:
                    background.update(status='observed', min=[min(v[i] for v in vertices) for i in range(3)], max=[max(v[i] for v in vertices) for i in range(3)])
            except (ValueError, OSError):
                background.update(status='unsupported', reason='Unresolved dictionary syntax; no OpenFOAM evaluation was executed')
        actual = points_bounds(target / 'constant/polyMesh/points')
        mesh_record = _mesh_evidence(case, workflow)
        regional_record = mesh_record.pop('preview', None)
        mesh_sync = 'unknown' if mesh_exists else 'absent'
        published = publication_status(case) if mesh_exists else {'status': 'unverified', 'evidence': None}
        if regional_record:
            mesh_sync = mesh_record['freshness']
        elif published['status'] == 'current':
            mesh_sync = 'recorded_inputs_current'
            finding('mesh-published-evidence', 'info', published['evidence'],
                    'Published input and mesh file hashes match. Gas strict quality and 1D solid mapping have different validation scopes.',
                    'Review recorded checkMesh and interface audit before a predictive run.',
                    ['.prepfoam/fm-mesh-published.json'])
        elif step_mesh and step_mesh['status'] == 'current':
            mesh_sync = 'recorded_inputs_current'
        elif params.get('mesh_pending') and mesh_exists:
            mesh_sync = 'stale_or_pending'
            finding('mesh-pending-with-existing-mesh', 'warning', True,
                    'Saved scene requests remeshing although disk points exist; existence is not freshness.',
                    'Reconcile the saved scene and accepted mesh generation record.', ['.viscfd_metadata.json', 'constant/polyMesh/points'])
        if scene_bounds and background['status'] == 'observed':
            try:
                mismatch = any(not math.isclose(float(scene_bounds[k][i]), background[k][i], abs_tol=1e-6, rel_tol=1e-9) for k in ('min', 'max') for i in range(3))
            except (KeyError, TypeError, ValueError, IndexError):
                mismatch = True
            if mismatch:
                if published['status'] != 'current':
                    mesh_sync = 'configuration_conflict'
                finding('scene-background-bounds-mismatch', 'warning', {'scene': scene_bounds, 'background': background},
                        'This compares the saved scene with dictionary-defined background bounds, not the final mesh.',
                        'Choose intended domain and review final mesh bounds separately.', ['.viscfd_metadata.json', 'system/blockMeshDict'],
                        impact='A future mesh build may use a different domain from the saved scene; this does not prove the existing mesh coordinates are wrong.')
        sprinklers = (workflow.get('suppression') or {}).get('sprinklers') or []
        for i, head in enumerate(sprinklers):
            xyz = head.get('position')
            if background['status'] == 'observed' and isinstance(xyz, list) and len(xyz) == 3 and all(isinstance(v, (int, float)) for v in xyz):
                if any(xyz[j] < background['min'][j] or xyz[j] > background['max'][j] for j in range(3)):
                    finding(f'sprinkler-outside-background:{i}', 'warning', {'name': head.get('name'), 'position': xyz},
                            'Device lies outside blockMeshDict background bounds; this is not a final-mesh cell containment test.',
                            'Review scene domain and device placement before meshing.', ['.viscfd_metadata.json', 'system/blockMeshDict'])
        boundary_exists = 'constant/polyMesh/boundary' in evidence
        patches = {p['name'] for p in base['geometry']['patches']} if boundary_exists else set()
        labels = workflow.get('labels') or []
        labels = labels if isinstance(labels, list) else labels.get('labels', [])
        boundaries = []
        for row in base['geometry']['patches'] if boundary_exists else []:
            conditions = {field['name']: field['boundary_types'].get(row['name']) for field in base['fields']}
            label = next((l for l in labels if isinstance(l, dict) and l.get('patch') == row['name']), {})
            boundaries.append({**row, 'semantic_role': label.get('semantic_role'), 'mapping_status': 'exact_name_only',
                'field_conditions': conditions, 'field_status': 'not_prepared' if not conditions else 'missing_references' if any(v is None for v in conditions.values()) else 'entries_present_not_validated'})
        topology = {}
        try:
            harness = load_selection(target) or {}
            topology = (harness.get('mesh_defaults') or {}).get('region_topology') or {}
            harness_status = harness.get('selection_status', 'absent')
        except HTTPException:
            harness = {}
            harness_status = 'invalid'
            finding('invalid-harness-selection', 'error', 'Saved Harness cannot be validated', 'Rules cannot be established from a corrupted selection.', 'Review Harness selection.', ['.prepfoam/harness-context.json'])
        for i, source in enumerate(workflow.get('sources') or []):
            patch = source.get('patch_name')
            parent = (source.get('patch_creation') or {}).get('parent_patch')
            if source.get('delivery_mode') == 'surface_patch' and patch and patch not in patches:
                finding(f'ignitor-patch-missing:{i}', 'warning' if preparation else 'error', {'name': source.get('name'), 'patch': patch},
                        'Configured inlet is absent from the actual boundary catalog.' if boundary_exists else 'No actual boundary catalog is available.',
                        'Resolve inlet creation on the final carrier before solving.', ['.viscfd_metadata.json', 'constant/polyMesh/boundary'],
                        impact='The configured surface source cannot be linked to a confirmed inlet in the available mesh boundary catalog.')
            if parent and parent not in patches:
                finding(f'parent-patch-unresolved:{i}', 'warning', {'parent': parent, 'harness_carrier': topology.get('merged_carrier_patch'), 'actual_patches': sorted(patches)},
                        'A geometry label is not a mesh patch. Harness carrier metadata describes intent, not proven face lineage.',
                        'Verify explicit source-face lineage and inlet mapping; do not rename by guess.', ['.viscfd_metadata.json', '.prepfoam/harness-context.json', 'constant/polyMesh/boundary'])
        solution = (target / 'system/fvSolution').read_text(errors='replace') if (target / 'system/fvSolution').exists() else ''
        if not _balanced_block(solution, 'solvers').strip():
            finding('fvsolution-solvers-empty', 'info' if preparation else 'error', 'No explicit solvers entries parsed',
                    'Solver preparation is incomplete or uses unsupported includes/macros.', 'Generate or resolve solver dictionaries before a run.', ['system/fvSolution'])
        if base['classification']['application'] == 'blockMesh':
            finding('application-is-mesher', 'info', 'blockMesh', 'Meshing application is not a simulation solver.',
                    'Select a solver and prepare its fields after mesh review.', ['system/controlDict'])

        suppression = workflow.get('suppression') or {}
        region_status = {}
        for role in ('solid_region', 'film_region'):
            region = topology.get(role)
            if not region or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', region):
                continue
            path = f'constant/{region}/polyMesh/boundary'
            region_status[role] = {'region': region, 'boundary_present': path in evidence}
            if path not in evidence:
                finding(f'harness-region-not-prepared:{role}', 'info' if preparation else 'warning', region_status[role],
                        'Saved Harness requests this topology; actual reciprocal coupling is not established by UI flags.',
                        'Prepare the atomic region package or explicitly document a different study scope.', ['.prepfoam/harness-context.json', path])
        cloud_paths = [n for n in evidence if n.startswith('constant/') and n.endswith(('CloudProperties', 'Cloud1Properties'))]
        film_paths = [n for n in evidence if n.startswith('constant/') and n.endswith('surfaceFilmProperties')]
        finding('suppression-disk-inventory', 'info', {'requested': suppression.get('enabled'), 'film_requested': suppression.get('surface_film'),
                'cloud_dictionaries': cloud_paths, 'film_dictionaries': film_paths, 'regions': region_status},
                'Presence is separate from activation, field completeness and runtime coupling. Empty UI does not disprove disk physics.',
                'Review activation and reciprocal gas/solid/film mapping before executable validation.', ['.viscfd_metadata.json', *cloud_paths, *film_paths], status='not_checked')
        parameter_origins = []
        for kind, rows in (('sprinkler', sprinklers), ('ignitor', workflow.get('sources') or [])):
            for row in rows:
                parameter_origins.append({'kind': kind, 'name': row.get('name'), 'declared_status': row.get('parameter_status', 'unknown'),
                    'declared_source_fields': row.get('source_fields', []), 'illustrative_fields': row.get('defaulted_fields', []),
                    'source_verified': False})
        if parameter_origins:
            finding('parameter-provenance-review', 'warning', parameter_origins,
                    'Source-field declarations and user values are not independent verification. Harness explicit scenario values are not system defaults.',
                    'Confirm illustrative values and check cited evidence before predictive use.', ['.viscfd_metadata.json'])
        log_path, log = _latest_checkmesh(target)
        log_name = log_path.relative_to(target).as_posix() if log_path else None
        mesh_time = max((v[2] for n, v in before.items() if 'polyMesh' in Path(n).parts and Path(n).name in MESH_FILES), default=0)
        applicability = 'missing' if not log_path else 'stale' if before[log_name][2] < mesh_time else 'unverified'
        validation = json_object(target / '.prepfoam_validation.json')
        fingerprint = hashlib.sha256()
        for name in sorted(n for n, v in before.items() if stat.S_ISREG(v[0]) and Path(n).parts[0] in ('0', '0.orig', 'system', 'constant')):
            fingerprint.update(name.encode())
            fingerprint.update(str(before[name][1]).encode())
            fingerprint.update(str(before[name][2]).encode())
        validated = not draft and validation.get('status') == 'ready' and validation.get('setup_fingerprint') == fingerprint.hexdigest()
        if validated and mesh_sync == 'unknown':
            mesh_sync = 'recorded_inputs_current'
        if regional_record:
            applicability = mesh_record['freshness']
            finding('mesh-regional-check-recorded', 'info',
                    {'log': mesh_record['check_mesh_log'], 'source': mesh_record['source'],
                     'cells': mesh_record['cells'], 'regions': mesh_record['regional_checks']},
                    'Both Ventola regions have a matching saved checkMesh report. Static inspection ran no command.',
                    'Review physical conditions and solver preparation separately.')
        else:
            finding('mesh-quality-not-certified', 'info' if validated or not mesh_exists or published['status'] == 'current' else 'warning',
                    {'log': log_name, 'applicability': applicability, 'log_reports_mesh_ok': 'Mesh OK.' in log if log else None,
                     'modified_at': evidence.get(log_name, {}).get('modified_at')},
                    ('Published mesh hashes and prior quality evidence are current; no checkMesh was run during this static inspection.' if published['status'] == 'current' else
                     'A current validation record covers disk inputs, but does not bind this log or prove CAD-to-mesh correspondence.' if validated else
                     'No current validation record binds the inspected disk inputs to executable validation.') + ' Log existence and face count do not certify quality.',
                    'Use a separate, explicit executable validation job when ready.', [log_name] if log_name else [], status='not_checked')
        report = {'schema_version': 1, 'case_id': case_id, 'input_revision': input_revision,
                  'evidence_revision': evidence_signature(before),
                  'checked_at': datetime.now(timezone.utc).isoformat(), 'preparation_stage': stage,
                  'scope': 'read-only-static-saved-case', 'consistency': 'consistent',
                  'classification': base['classification'], 'findings': findings, 'boundaries': boundaries, 'regions': region_evidence,
                  'recorded_validation': {'status': 'current' if validated else 'stale' if validation else 'absent',
                    'validation_mode': validation.get('validation_mode'), 'validated_at': validation.get('validated_at'),
                    'scope': '0, 0.orig, constant and system size/mtime fingerprint; excludes saved scene intent'},
                  'mesh': {'exists': mesh_exists, 'synchronization': mesh_sync, 'scene_bounds': scene_bounds,
                           'evidence': mesh_record,
                           'dictionary_background_bounds': background, 'final_mesh_bounds': actual,
                           'quality_status': 'regional_check_recorded' if regional_record else
                                             'gas_strict_passed_1d_mapping_passed' if published['status'] == 'current' and
                                             (published.get('evidence') or {}).get('gas_strict_check') == 'passed' and
                                             (published.get('evidence') or {}).get('solid_mapping') == 'passed' else 'not_checked',
                           'log_applicability': applicability,
                           'publication_status': published['status'],
                           'smoke_status': published.get('smoke_status', 'not_recorded')},
                  'harness': {'id': harness.get('harness_id'), 'selection_status': harness_status, 'solver_profile': harness.get('solver_profile')},
                  'not_checked': [*skipped, {'status': 'not_checked', 'scope': 'checkMesh, solver, runtime coupling, geometry containment, source literature verification'},
                                  {'status': 'unsupported', 'scope': 'OpenFOAM include/macro evaluation and binary points'}],
                  'limits': {'max_files': MAX_FILES, 'max_total_bytes': MAX_TOTAL, 'max_log_bytes': 256_000}}
        report['overall'] = {'status': 'blocked' if any(f['severity'] == 'error' for f in findings) else 'needs_preparation' if preparation else 'needs_review' if any(f['severity'] == 'warning' for f in findings) else 'static_checks_clear',
                             'errors': sum(f['severity'] == 'error' for f in findings), 'warnings': sum(f['severity'] == 'warning' for f in findings),
                             'qualified_to_run': False}
        if before != inventory(case) or input_revision != revision(case):
            fail(409, 'inspection_inputs_changed')
        if len(json.dumps(report, allow_nan=False).encode()) > 256_000:
            fail(413, 'inspection_report_limit')
        return report
