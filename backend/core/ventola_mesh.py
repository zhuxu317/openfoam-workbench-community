"""Ventola v2306 mesh-only recipe, regional checks and non-overwriting publication."""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import tempfile
from urllib.parse import urlencode
from xml.etree import ElementTree

from fastapi import HTTPException

from openfoam_dict import format_generated_foam
from core import case_access
from core.boundary_review import VENTOLA
from core.case_documents import document_path
from core.channel_sandbox import VENTOLA_COMMANDS
from core.native_geometry_preview import MESH_FILES
from core.tutorial_projects import TUTORIAL_ROOT, read_project

KIND = 'ventola-mesh'
RESULT = '.prepfoam/results/ventola'
PROFILE = 'chtMultiRegionSimpleFoam-v2306'
SHAPES = {'air': (1407580, 1459920), 'aluminium': (33234, 43920)}
PATCHES = {
    'air': {'inlet': 6188, 'outlet': 6188, 'walls': 75731, 'air_to_aluminium': 16189},
    'aluminium': {'walls': 1560, 'heat_source': 185, 'insulated_base': 2744, 'aluminium_to_air': 16189},
}
LOGS = tuple(cmd[0] for cmd in VENTOLA_COMMANDS)
ANCHORS = {
    'system/blockMeshDict': '9e6dc9cfe750a122ded590c866b7cb186da2cece02d62ebb4d4ec22953ac3110',
    'constant/regionProperties': '39719fe47b9d874f3f289b913eba826be653aaa4dadf5e55d798a6618f9c0c23',
}
FIXED = {
    **ANCHORS,
    'system/fvSchemes': '4c09bca7ca21bf2b2f49212cbb4f389e9891a9aebc7a2130f8ad76e9caf0a999',
    'system/fvSolution': '3a13f2dfb77acf2a18457a597f28a804ca915d908f9cd2b65a8de8206caa3c6d',
    'system/air/fvSchemes': 'fde7bfa2f3780d56fd3c733f425c51164ba8089f7aed997735cf1463f820e639',
    'system/air/fvSolution': '57cd06e01636a98349a1c628693c8d4c448954c89d1fa40b78901d906a05449a',
    'system/aluminium/fvSchemes': '4cc7e868d83aa173b0216589dc5c3312ca6389fcf9fe8dae2d028aa7b57642b1',
    'system/aluminium/fvSolution': '7b1a5bf0beaf3535448bc3a8856f8832ccb03df496dc31df040976af5aa618b6',
}
CONTROL = """FoamFile { version 2.0; format ascii; class dictionary; object controlDict; }
application blockMesh; startFrom startTime; startTime 0; stopAt endTime; endTime 1; deltaT 1;
writeControl timeStep; writeInterval 1; writeFormat binary; writePrecision 10; writeCompression off;
timeFormat general; timePrecision 8; runTimeModifiable false;
"""


def _file(base, name, limit=2_000_000):
    file = document_path(base, name)
    if not file.is_file() or file.stat().st_nlink != 1 or not 0 < file.stat().st_size <= limit:
        raise ValueError(f'Missing, linked or oversized file: {name}')
    return file


def _pinned(base, name, expected):
    data = _file(base, name).read_bytes()
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(f'Template mismatch: {name}')
    return data.decode('utf-8')


def recipe():
    base = TUTORIAL_ROOT / VENTOLA / 'case'
    return {**{name: _pinned(base, name, sha) for name, sha in FIXED.items()},
            'system/controlDict': CONTROL}


def validate_case(case):
    from core.case_configuration import read_config
    from core.case_fields import native_regions, literal_dictionary
    for name in ['.prepfoam/project.json', '.prepfoam_configuration.json', 'system/controlDict',
                 '0/air/T', '0/aluminium/T']:
        document_path(case, name)
    if (read_project(case) or {}).get('tutorial_id') != VENTOLA:
        raise ValueError('Choose an Electronics cooling tutorial copy.')
    config = read_config(case)
    if (not config or config.solver_profile != PROFILE or not config.region_model
            or literal_dictionary(case, 'system/controlDict')[0].get(('application',)) != 'chtMultiRegionSimpleFoam'):
        raise ValueError('Review the Ventola v2306 application and saved configuration.')
    model = config.region_model
    expected = {'air': 'fluid', 'aluminium': 'solid'}
    if ({r.name: r.kind for r in model.regions} != expected or len(model.interfaces) != 1
            or {r['name']: r['kind'] for r in native_regions(case)} != expected
            or any(r.body_ids or r.cell_zone for r in model.regions)):
        raise ValueError('Use the fixed air and aluminium regions from the tutorial.')
    pair = model.interfaces[0]
    if (pair.kind != 'thermal' or pair.model != 'compressible::turbulentTemperatureCoupledBaffleMixed'
            or {(s.region, s.patch) for s in (pair.side_a, pair.side_b)}
            != {('air', 'air_to_aluminium'), ('aluminium', 'aluminium_to_air')}):
        raise ValueError('Review the paired air and aluminium thermal interface.')
    for side in (pair.side_a, pair.side_b):
        values, _ = literal_dictionary(case, f'0/{side.region}/T')
        if values.get(('boundaryField', side.patch, 'type')) != pair.model:
            raise ValueError(f'Review the temperature interface in 0/{side.region}/T.')
    for name, sha in FIXED.items():
        # Accept exactly the pinned original or its deterministic layout. Do not
        # normalize user edits before comparison or change the reviewed job inputs.
        original = _pinned(TUTORIAL_ROOT / VENTOLA / 'case', name, sha)
        if _file(case, name).read_bytes() not in (original.encode(), format_generated_foam(original).encode()):
            raise ValueError(f'Template mismatch: {name}')


def empty_target(case):
    for name in ['constant/polyMesh', 'mesh.msh', 'VTK', 'postProcessing', 'previewVTK', '.prepfoam/results',
                 *(f'constant/{r}/polyMesh' for r in SHAPES)]:
        if document_path(case, name).exists():
            raise ValueError('Existing mesh or results are protected. Create a fresh template copy.')
    for path in case.iterdir():
        if path.name.startswith('processor') or (path.is_dir() and re.fullmatch(r'[0-9.eE+-]+', path.name)
                                                  and path.name not in ('0', '0.orig')):
            raise ValueError('Use a fresh Case without time or processor outputs.')


def _validate_mesh(source, region):
    from core.blockmesh_import import _poly_mesh_patch_catalog
    cells, points = SHAPES[region]
    external = sum(PATCHES[region].values())
    faces = (cells * 6 + external) // 2
    sizes = {'points': [(points, 24)], 'faces': [(faces + 1, 4), (faces * 4, 4)],
             'owner': [(faces, 4)], 'neighbour': [(faces - external, 4)]}
    for name in MESH_FILES:
        file = _file(source, f'constant/{region}/polyMesh/{name}', 300_000_000)
        with file.open('rb') as handle:
            head = handle.read(8192)
            if name in sizes:
                if not re.search(rb'\bformat\s+binary\s*;', head) or b'LSB;label=32;scalar=64' not in head:
                    raise ValueError('Require OpenCFD binary DPInt32 regional mesh files.')
                # Verify both lists in faceCompactList without loading millions of labels.
                start, data = 0, head
                for count, width in sizes[name]:
                    match = re.search(rb'(?m)^(\d+)\s*\(', data)
                    if not match or int(match[1]) != count:
                        raise ValueError(f'Unexpected {region}/{name} list length.')
                    start += match.end() + count * width
                    handle.seek(start)
                    data = handle.read(128)
                    if not data.startswith(b')'):
                        raise ValueError(f'Incomplete {region}/{name} list.')
        if not re.search(rb'\bobject\s+' + name.encode() + rb'\s*;', head):
            raise ValueError(f'Invalid {region}/polyMesh/{name} header.')
        if name == 'owner':
            for label, size in zip((b'nCells', b'nPoints'), SHAPES[region]):
                if not re.search(rb'\b' + label + rb'\s*:\s*' + str(size).encode() + rb'\b', head):
                    raise ValueError(f'Unexpected {region} mesh dimensions.')
    rows = _poly_mesh_patch_catalog(source, region=region)
    if len(rows) != len(PATCHES[region]) or {p['name']: p['mesh_face_count'] for p in rows} != PATCHES[region]:
        raise ValueError(f'Unexpected {region} patch names or sizes.')
    start = faces - external
    for row in rows:
        name = row['name']
        if row['mesh_start_face'] != start:
            raise ValueError(f'Invalid face offsets for {region}/{name}.')
        start += row['mesh_face_count']
        if '_to_' in name:
            opposite = name.split('_to_')[1]
            if (row['mesh_patch_type'], row['sample_region'], row['sample_patch']) != (
                    'mappedWall', opposite, f'{opposite}_to_{region}'):
                raise ValueError(f'Unpaired mesh interface: {name}')
        elif row['mesh_patch_type'] != ('patch' if name in ('inlet', 'outlet') else 'wall'):
            raise ValueError(f'Unexpected patch type: {region}/{name}')


def _logs(source):
    from core.case_check import mesh_log_evidence
    for stage in VENTOLA_COMMANDS:
        command = stage[0]
        text = _file(source, 'log.' + command).read_text(errors='replace')
        end = r'End(?:: [\d.]+ s, \d+ kB \(peak\))?' if command == 'foamToVTK' else 'End'
        invocations = re.findall(r'(?m)^Exec\s*:\s*(?:\S*/)?(.+)$', text)
        if ('FOAM FATAL' in text or not re.search(r'(?m)^' + end + r'\s*\Z', text)
                or not re.search(r'(?m)^Build\s*:.*\bOPENFOAM=2306\b', text)
                or len(invocations) != 1 or tuple(invocations[0].split()) != stage):
            raise ValueError(f'Incomplete native log: {command}')
        if command == 'checkMesh':
            report = mesh_log_evidence(text)
            actual = {r['region']: (r['cells'], r['points']) for r in report['regions']}
            if (report['check_mesh_ok'] is not True or len(report['regions']) != 2 or actual != SHAPES
                    or text.count('Mesh OK.') != 2):
                raise ValueError('Require both Ventola regions to pass the full checkMesh inspection.')
    return report


def _surface(data, patch, count, *, validate_arrays=False):
    if f"<!-- patch='{patch}' time='constant' ".encode() not in data[:512]:
        raise ValueError('VTP patch or time does not match the regional mesh.')
    if b'<!' in data.replace(b'<!--', b''):
        raise ValueError('Unexpected VTP directive.')
    try:
        root = ElementTree.fromstring(data)
        pieces = root.findall('./PolyData/Piece')
        if (root.get('type') != 'PolyData' or len(pieces) != 1 or int(pieces[0].get('NumberOfPolys', -1)) != count
                or not 0 < int(pieces[0].get('NumberOfPoints', 0)) <= count * 4
                or not pieces[0].findall('Points/DataArray') or len(pieces[0].findall('Polys/DataArray')) < 2):
            raise ValueError('Unexpected VTP surface size or topology.')
        if validate_arrays:
            piece = pieces[0]
            points = int(piece.get('NumberOfPoints'))
            arrays = {array.get('Name'): array for array in piece.findall('.//DataArray')}
            if set(arrays) != {'Points', 'connectivity', 'offsets'} or any(
                    item.get('format') != 'ascii' or not item.text for item in arrays.values()):
                raise ValueError('Use the mesh-only foamToVTK -ascii export.')
            coords = arrays['Points'].text.split()
            if len(coords) != 3 * points or not all(math.isfinite(float(value)) for value in coords):
                raise ValueError('Invalid VTP coordinates.')
            labels = arrays['connectivity'].text.split()
            if len(labels) != 4 * count or any(not 0 <= int(value) < points for value in labels):
                raise ValueError('Invalid VTP connectivity.')
            if list(map(int, arrays['offsets'].text.split())) != list(range(4, 4 * count + 1, 4)):
                raise ValueError('Invalid VTP quadrilateral offsets.')
            points = iter(map(float, coords))
            return list(zip(points, points, points))
    except ElementTree.ParseError as exc:
        raise ValueError('Invalid VTP surface.') from exc


def locate_planes(case, heater):
    # Only use a rectangular envelope for the three verified, planar tutorial patches.
    report = evidence(case)
    if not report:
        return 'planned'
    if not report.get('preview'):
        return 'stale'
    try:
        record = json.loads(_file(case, RESULT + '/manifest.json', 128_000).read_text())
        verified = []
        for item in [heater, *heater['ports']]:
            patch = item['name']
            region = 'aluminium' if patch == 'heat_source' else 'air'
            name = f'{region}/{patch}.vtp'
            data = _file(case, f'{RESULT}/{name}', 12_000_000).read_bytes()
            if hashlib.sha256(data).hexdigest() != record['surfaces'][name]:
                return 'stale'
            pts = _surface(data, patch, PATCHES[region][patch], validate_arrays=True)
            bounds = {'min': list(map(min, zip(*pts))), 'max': list(map(max, zip(*pts)))}
            if any(abs(bounds[k][i]-item[k][i]) > 1e-7 for k in bounds for i in range(3)):
                return 'stale'
            verified.append((item, {**bounds, 'source': name, 'faces': PATCHES[region][patch]}))
        for item, location in verified:
            item.update(location)
        return 'mesh'
    except (OSError, ValueError, TypeError, KeyError, HTTPException):
        return 'stale'


def _stage(source, temp):
    for name, sha in ANCHORS.items():
        _pinned(source, name, sha)
    result = temp / 'evidence'
    result.mkdir()
    for command in LOGS:
        name = 'log.' + command
        shutil.copyfile(_file(source, name), result / name)
    _logs(result)
    hashes = {}
    for region, patches in PATCHES.items():
        target = temp / 'constant' / region / 'polyMesh'
        target.mkdir(parents=True)
        for name in MESH_FILES:
            src = _file(source, f'constant/{region}/polyMesh/{name}', 300_000_000)
            shutil.copyfile(src, target / name)
        _validate_mesh(temp, region)
        folders = list(document_path(source, f'previewVTK/{region}').glob('*_0/boundary'))
        if len(folders) != 1:
            raise ValueError(f'Expected one boundary preview folder for {region}.')
        (result / region).mkdir()
        for patch, count in patches.items():
            name = f'{region}/{patch}.vtp'
            path = (folders[0] / (patch + '.vtp')).relative_to(source)
            data = _file(source, path, 12_000_000).read_bytes()
            _surface(data, patch, count, validate_arrays=True)
            (result / name).write_bytes(data)
            hashes[name] = hashlib.sha256(data).hexdigest()
    return hashes


def publish(case, source, expected_revision, *, job=None, recheck=None):
    """Install a checked pair or roll back the directories installed in this transaction."""
    validate_case(case)
    empty_target(case)
    with tempfile.TemporaryDirectory(prefix='.ventola-stage-', dir=case.parent) as work:
        temp = Path(work)
        hashes = _stage(source, temp)
        with case_access.case_lock(case):
            case_access.check_revision(case, expected_revision)
            validate_case(case)
            empty_target(case)
            if job:
                recheck()
            else:
                case_access.check_idle(case)
            moved = []
            try:
                for region in SHAPES:
                    relative = f'constant/{region}/polyMesh'
                    destination = document_path(case, relative)
                    destination.mkdir()
                    moved.append(destination)
                    for path in (temp / relative).iterdir():
                        path.rename(destination / path.name)
                revision = case_access.revision(case)
                record = {'version': 1, 'source': 'reviewed_worker' if job else 'independent_import',
                          'job_id': job.id if job else None, 'before': expected_revision, 'revision': revision,
                          'surfaces': hashes, 'check_sha256': hashlib.sha256((temp / 'evidence/log.checkMesh').read_bytes()).hexdigest()}
                (temp / 'evidence/manifest.json').write_text(json.dumps(record))
                target = document_path(case, RESULT)
                target.parent.mkdir(parents=True, exist_ok=True)
                if target.exists():
                    raise ValueError('Existing evidence is protected.')
                (temp / 'evidence').rename(target)
                return record
            except Exception:
                for path in reversed(moved):
                    for name in MESH_FILES:
                        (path / name).unlink(missing_ok=True)
                    path.rmdir()
                raise


def evidence(case):
    relative = RESULT + '/manifest.json'
    if not (case / relative).is_file():
        return None
    try:
        record = json.loads(_file(case, relative, 128_000).read_text())
        if record['version'] != 1 or record['revision'] != case_access.revision(case):
            return {'freshness': 'stale'}
        if record['source'] == 'reviewed_worker':
            from core import jobs
            job = jobs.get(record['job_id'])
            if (not job or job.case_path != str(case) or job.extra.get('kind') != KIND
                    or job.status != 'done' or job.extra.get('published_revision') != record['revision']):
                return {'freshness': 'stale'}
        elif record['source'] != 'independent_import':
            return {'freshness': 'stale'}
        folder = document_path(case, RESULT)
        if hashlib.sha256(_file(folder, 'log.checkMesh').read_bytes()).hexdigest() != record['check_sha256']:
            return {'freshness': 'stale'}
        report = _logs(folder)
        surfaces = []
        for region, patches in PATCHES.items():
            _validate_mesh(case, region)
            for patch in patches:
                name = f'{region}/{patch}'
                _file(folder, name + '.vtp', 12_000_000)
                sha = record['surfaces'][name + '.vtp']
                if not isinstance(sha, str) or not re.fullmatch('[0-9a-f]{64}', sha):
                    raise ValueError('Invalid preview hash.')
                args = urlencode({'case_path': str(case), 'revision': record['revision'], 'sha': sha})
                surfaces.append({'name': name, 'static_url': f'/case/study/ventola/surface/{name}.vtp?{args}',
                                 'visible': name not in ('air/walls', 'air/air_to_aluminium')})
        return {**report, 'exists': True, 'source': record['source'], 'check_mesh_log': RESULT + '/log.checkMesh',
                'regional_checks': report['regions'], 'regions': [{'region': name, 'exists': True} for name in SHAPES],
                'freshness': 'recorded_inputs_current', 'preview': {'patches': surfaces, 'revision': record['revision']}}
    except (OSError, ValueError, TypeError, KeyError, HTTPException):
        return {'freshness': 'stale'}


def surface(case, region, patch, revision, sha):
    if patch not in PATCHES.get(region, {}):
        raise HTTPException(404, 'Unknown Ventola boundary.')
    with case_access.case_lock(case):
        case_access.check_revision(case, revision)
        report = evidence(case) or {}
        if not report.get('preview'):
            raise HTTPException(409, 'Reopen a current regional mesh preview.')
        name = f'{region}/{patch}.vtp'
        try:
            data = _file(case, f'{RESULT}/{name}', 12_000_000).read_bytes()
            record = json.loads(_file(case, RESULT + '/manifest.json', 128_000).read_text())
            if hashlib.sha256(data).hexdigest() != record['surfaces'][name] or record['surfaces'][name] != sha:
                raise ValueError('Surface checksum mismatch.')
            _surface(data, patch, PATCHES[region][patch])
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise HTTPException(409, 'Surface preview changed. Reopen a current regional mesh preview.') from exc
        return data
