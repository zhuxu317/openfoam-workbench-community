"""Explicit stock-2306 external-flow meshing of adopted CAD, in an isolated Case."""
from __future__ import annotations

from atomic_directory import publish_directory
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shlex
import shutil
import signal
import subprocess
import time
from uuid import uuid4
import xml.etree.ElementTree as ET

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator
from core import case_access, jobs
from core.case_paths import safe_case_file
from core.config import settings
from core.geometry_studio import active, read_json, revision_dir, write_json
from core.surface_preview import case_asset_url

RECORD = '.prepfoam/geometry-mesh/published.json'
MESH_FILES = ('points', 'faces', 'owner', 'neighbour', 'boundary')


class MeshPlan(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    revision: str = Field(pattern=r'^r[0-9]{6}$')
    bodies: list[str] = Field(min_length=1, max_length=20)
    inlet_face: str = Field('-X', pattern=r'^[+-][XYZ]$')
    domain_min: tuple[float, float, float]
    domain_max: tuple[float, float, float]
    cells: tuple[int, int, int] = (24, 16, 16)
    location: tuple[float, float, float]
    refinement: int = Field(1, ge=0, le=3)
    snap: bool = True
    max_cells: int = Field(150000, ge=1000, le=500000)

    @model_validator(mode='after')
    def bounded(self):
        if any(not 4 <= value <= 80 for value in self.cells) or math.prod(self.cells) > 100000:
            raise ValueError('Use 4–80 cells per axis and at most 100000 background cells')
        if math.prod(self.cells) >= self.max_cells:
            raise ValueError('Global cell limit must exceed the background cell count')
        if len(set(self.bodies)) != len(self.bodies) or any(not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,63}', key) for key in self.bodies):
            raise ValueError('Select distinct current CAD bodies')
        if any(not lo < point < hi or hi - lo > 10000 for lo, point, hi in zip(self.domain_min, self.location, self.domain_max)):
            raise ValueError('Location must be strictly inside the bounded domain, in metres')
        return self


def digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def inputs(case, verify=False):
    current = active(case)
    directory = revision_dir(case, current['revision'])
    manifest = read_json(directory / 'manifest.json')
    spec = read_json(directory / 'model-spec.json')
    entities = read_json(directory / 'entity-map.json')
    names = {'model-spec.json', 'surface.stl', 'patch-map.json'}
    names.update(body['surface_artifact'] for body in entities['bodies'])
    names.update(asset['file'] for asset in spec.get('assets', []))
    if spec.get('source'): names.add(spec['source']['file'])
    result = {'geometry/active.json': digest(case / 'geometry/active.json'),
              str((directory / 'manifest.json').relative_to(case)): digest(directory / 'manifest.json')}
    for name in sorted(names):
        path = safe_case_file(case, str((directory / name).relative_to(case)))
        actual = digest(path)
        if verify and manifest['artifact_hashes'].get(name) != actual:
            raise HTTPException(409, 'Adopted geometry input changed: ' + name)
        result[path.relative_to(case).as_posix()] = actual
    return result


def runtime():
    bashrc = settings.prepfoam_geometry_mesh_bashrc
    if not bashrc or not Path(bashrc).is_file():
        raise HTTPException(503, 'Configure PREPFOAM_GEOMETRY_MESH_BASHRC for stock OpenFOAM 2306')
    script = f'source {shlex.quote(bashrc)} >/dev/null 2>&1 && printf "%s\\n" "$WM_PROJECT_VERSION" && command -v blockMesh snappyHexMesh checkMesh foamToVTK'
    try:
        result = subprocess.run(['bash', '-c', script], text=True, capture_output=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise HTTPException(503, 'Cannot inspect the configured meshing runtime') from error
    rows = result.stdout.strip().splitlines()
    if result.returncode or len(rows) != 5 or rows[0].lstrip('v') != '2306':
        raise HTTPException(503, 'Geometry meshing is qualified for stock OpenFOAM 2306 only; configured runtime differs or is incomplete')
    return {'distribution': 'OpenCFD stock', 'version': rows[0], 'bashrc': str(Path(bashrc).resolve()),
            'tools': dict(zip(('blockMesh', 'snappyHexMesh', 'checkMesh', 'foamToVTK'), rows[1:])), 'mpi_ranks': 1}


def header(name):
    return f'FoamFile\n{{ version 2.0; format ascii; class dictionary; object {name}; }}\n'


def dictionaries(plan):
    lo, hi = plan.domain_min, plan.domain_max
    vertices = [(x, y, z) for z in (lo[2], hi[2]) for y in (lo[1], hi[1]) for x in (lo[0], hi[0])]
    vector = lambda values: '(' + ' '.join(format(value, '.12g') for value in values) + ')'
    block = header('blockMeshDict') + 'scale 1;\nvertices\n(\n' + '\n'.join(vector(row) for row in vertices) + '\n);\n'
    block += f'blocks (hex (0 1 3 2 4 5 7 6) {vector(plan.cells)} simpleGrading (1 1 1));\nedges ();\nboundary\n(\n'
    sides = {'-X': '(0 4 6 2)', '+X': '(1 3 7 5)', '-Y': '(0 1 5 4)', '+Y': '(2 6 7 3)',
             '-Z': '(0 2 3 1)', '+Z': '(4 5 7 6)'}
    inlet = sides.pop(plan.inlet_face)
    outlet = sides.pop(('+' if plan.inlet_face[0] == '-' else '-') + plan.inlet_face[1])
    for name, kind, faces in [('inlet', 'patch', inlet), ('outlet', 'patch', outlet),
                              ('farfield', 'patch', ' '.join(sides.values()))]:
        block += f'{name} {{ type {kind}; faces ({faces}); }}\n'
    block += ');\nmergePatchPairs ();\n'
    geometry = '\n'.join(f'{key}.stl {{ type triSurfaceMesh; name {key}; }}' for key in plan.bodies)
    surfaces = '\n'.join(f'{key} {{ level ({plan.refinement} {plan.refinement}); patchInfo {{ type wall; }} }}' for key in plan.bodies)
    snappy = header('snappyHexMeshDict') + f'''castellatedMesh true; snap {str(plan.snap).lower()}; addLayers false;
geometry {{ {geometry} }}
castellatedMeshControls
{{ maxLocalCells {plan.max_cells}; maxGlobalCells {plan.max_cells}; minRefinementCells 0;
   nCellsBetweenLevels 3; maxLoadUnbalance 0.1; features ();
   refinementSurfaces {{ {surfaces} }} resolveFeatureAngle 30; refinementRegions {{}}
   locationInMesh {vector(plan.location)}; allowFreeStandingZoneFaces true; }}
snapControls {{ nSmoothPatch 3; tolerance 2; nSolveIter 30; nRelaxIter 5;
   nFeatureSnapIter 10; implicitFeatureSnap true; explicitFeatureSnap false; multiRegionFeatureSnap false; }}
addLayersControls {{ relativeSizes true; layers {{}} expansionRatio 1; finalLayerThickness 0.3;
   minThickness 0.1; nGrow 0; featureAngle 60; nRelaxIter 3; nSmoothSurfaceNormals 1;
   nSmoothNormals 3; nSmoothThickness 10; maxFaceThicknessRatio 0.5; maxThicknessToMedialRatio 0.3;
   minMedialAxisAngle 90; nBufferCellsNoExtrude 0; nLayerIter 1; }}
meshQualityControls {{ maxNonOrtho 65; maxBoundarySkewness 20; maxInternalSkewness 4;
   maxConcave 80; minVol 1e-13; minTetQuality 1e-15; minArea -1; minTwist 0.02;
   minDeterminant 0.001; minFaceWeight 0.02; minVolRatio 0.01; minTriangleTwist -1;
   nSmoothScale 4; errorReduction 0.75; }}
mergeTolerance 1e-6;
'''
    return {'system/blockMeshDict': block, 'system/snappyHexMeshDict': snappy,
            'system/controlDict': header('controlDict') + 'application snappyHexMesh; startFrom startTime; startTime 0; stopAt endTime; endTime 1; deltaT 1; writeControl timeStep; writeInterval 1; writeFormat ascii; writePrecision 12; runTimeModifiable false;\n',
            'system/fvSchemes': header('fvSchemes') + 'ddtSchemes { default steadyState; } gradSchemes { default Gauss linear; } divSchemes { default none; } laplacianSchemes { default Gauss linear corrected; } interpolationSchemes { default linear; } snGradSchemes { default corrected; }\n',
            'system/fvSolution': header('fvSolution') + 'solvers {}\n'}


def inspect_plan(case, plan):
    current = active(case)
    if current['revision'] != plan.revision:
        raise HTTPException(409, 'Adopted geometry changed; preview the current revision')
    directory = revision_dir(case, plan.revision)
    manifest = read_json(directory / 'manifest.json')
    entities = read_json(directory / 'entity-map.json')
    bodies = {body['id']: body for body in entities['bodies']}
    scale = {'m': 1, 'cm': .01, 'mm': .001}[manifest['units']]
    if manifest['validation_report']['status'] != 'passed' or not manifest['watertight']:
        raise HTTPException(422, 'Surface checks must pass before an external-flow mesh trial')
    selected = []
    for key in plan.bodies:
        body = bodies.get(key)
        if not body or body.get('source_kind') != 'cad' or body.get('solid_count', 0) < 1:
            raise HTTPException(422, 'This adapter accepts closed CAD solids, not triangle/reference assets')
        bounds = {name: [value * scale for value in values] for name, values in body['bounds'].items()}
        if any(not plan.domain_min[i] < bounds['min'][i] < bounds['max'][i] < plan.domain_max[i] for i in range(3)):
            raise HTTPException(422, 'External-flow domain must enclose every selected body with clearance')
        if all(bounds['min'][i] <= plan.location[i] <= bounds['max'][i] for i in range(3)):
            raise HTTPException(422, 'Choose an exterior fluid location outside the body bounding boxes')
        filename = body['surface_artifact']
        path = safe_case_file(case, f'geometry/revisions/{plan.revision}/{filename}')
        if digest(path) != manifest['artifact_hashes'].get(filename):
            raise HTTPException(409, 'Adopted geometry artifact changed')
        selected.append({'id': key, 'file': filename, 'sha256': digest(path)})
    return manifest, selected


def preview(case, plan):
    from core.project_environment import require_tool_runtime
    require_tool_runtime(case, runtime())
    _, selected = inspect_plan(case, plan)
    identity = runtime()
    value = {'schema_version': 1, 'plan': plan.model_dump(mode='json'), 'case_revision': case_access.revision(case),
             'source_hashes': inputs(case, verify=True), 'surfaces': selected, 'runtime': identity,
             'files': dictionaries(plan), 'commands': ['blockMesh', 'snappyHexMesh -overwrite', 'checkMesh -allGeometry -allTopology', 'foamToVTK -constant -noZero -no-internal -ascii'],
             'effects': 'Build in an isolated Case; publish only a passing polyMesh. Existing dictionaries, fields and results are retained. Previous polyMesh is retained for recovery.',
             'scope': 'external fluid, one region, body wall patches, no layers or solver; CAD face groups require boundary review'}
    value['preview_id'] = uuid4().hex
    value['created_at'] = time.time()
    write_json(safe_case_file(case, f'.prepfoam/geometry-mesh/previews/{value["preview_id"]}.json'), value)
    return value


def start(case, preview_id, expected_revision, confirm):
    if not confirm or not re.fullmatch(r'[a-f0-9]{32}', preview_id):
        raise HTTPException(409, 'Review the generated files and explicitly confirm this exact preview')
    with case_access.case_lock(case):
        path = safe_case_file(case, f'.prepfoam/geometry-mesh/previews/{preview_id}.json')
        if not path.is_file(): raise HTTPException(409, 'Preview is unavailable')
        reviewed = read_json(path)
        if reviewed.get('job_id'):
            return jobs.get(reviewed['job_id']), False
        case_access.check_idle(case)
        case_access.check_revision(case, expected_revision)
        if reviewed['case_revision'] != expected_revision or time.time() - reviewed['created_at'] > 900:
            raise HTTPException(409, 'Preview expired or Case changed')
        inspect_plan(case, MeshPlan.model_validate(reviewed['plan']))
        if reviewed['source_hashes'] != inputs(case) or reviewed['runtime'] != runtime():
            raise HTTPException(409, 'Source or configured runtime changed')
        run = safe_case_file(case, f'.prepfoam/geometry-mesh/runs/{preview_id}')
        run.mkdir(parents=True, exist_ok=False)
        record = jobs.new(str(case), str(run / 'task.log'), kind='geometry-mesh', stage='queued', preview_id=preview_id)
        reviewed['job_id'] = record.id
        write_json(path, reviewed)
        write_json(run / 'request.json', reviewed)
        return record, True


def execute(case, job_id):
    record = jobs.get(job_id)
    run = Path(record.log_path).parent
    reviewed = read_json(run / 'request.json')
    worker = run / 'case'
    try:
        worker.mkdir(); (worker / '0').mkdir(); (worker / 'constant/triSurface').mkdir(parents=True)
        for name, content in reviewed['files'].items():
            path = worker / name; path.parent.mkdir(parents=True, exist_ok=True); path.write_text(content)
        for surface in reviewed['surfaces']:
            path = revision_dir(case, reviewed['plan']['revision']) / surface['file']
            if digest(path) != surface['sha256']: raise ValueError('Reviewed surface changed')
            shutil.copy2(path, worker / 'constant/triSurface' / (surface['id'] + '.stl'))
        for index, command in enumerate(reviewed['commands']):
            jobs.update_extra(job_id, stage=command.split()[0])
            log = worker / f'log.{command.split()[0]}'
            with log.open('w') as output:
                script = f'source {shlex.quote(reviewed["runtime"]["bashrc"])} >/dev/null 2>&1 && exec {command}'
                process = subprocess.Popen(['bash', '-c', script], cwd=worker, stdout=output, stderr=subprocess.STDOUT, start_new_session=True,
                                           env={**os.environ, 'OMP_NUM_THREADS': '1'})
                jobs.attach_process(job_id, process.pid, cwd=worker, command=command, mpi_ranks=1)
                try: code = process.wait(timeout=900 if index == 1 else 120)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL); process.wait(); raise ValueError('Bounded native meshing time limit exceeded')
            with Path(record.log_path).open('a') as output:
                output.write(f'\n$ {command}\n' + log.read_text(errors='replace')[-12000:])
            if code: raise ValueError(f'{command} failed; inspect {log.relative_to(case)}')
            if index == 2 and 'Mesh OK.' not in log.read_text(): raise ValueError('Full checkMesh did not report Mesh OK')
        summary = quality((worker / 'log.checkMesh').read_text())
        if not summary['cells'] or summary['cells'] > reviewed['plan']['max_cells']:
            raise ValueError('Native mesh cell count is missing or exceeds the reviewed bound')
        publish(case, worker, reviewed, summary, job_id)
        jobs.update_extra(job_id, stage='published', quality=summary)
        jobs.finish(job_id, 0)
    except Exception as error:
        jobs.finish(job_id, 1, str(error))
    else:
        from core.native_preview_jobs import request_native_preview
        request_native_preview(case)


def quality(text):
    from core.case_check import mesh_log_evidence
    row = mesh_log_evidence(text)
    return {'mesh_ok': row['check_mesh_ok'] is True, 'cells': row['cells'] or 0,
            'points': row['points'] or 0, 'faces': row['faces'] or 0,
            'check_mode': 'checkMesh -allGeometry -allTopology',
            'strict_full_check_passed': row['check_mesh_ok'],
            'metrics': {'max_non_ortho': row['max_non_orthogonality'], 'max_skewness': row['max_skewness'],
                        'n_failed_checks': row['failed_checks']}}


def rename(source, target, flags):
    if flags not in (1, 2):
        raise ValueError('Unsupported atomic publication mode')
    publish_directory(source, target, exchange=flags == 2)


def publish(case, worker, reviewed, summary, job_id):
    with case_access.case_lock(case):
        case_access.check_revision(case, reviewed['case_revision'])
        inspect_plan(case, MeshPlan.model_validate(reviewed['plan']))
        if inputs(case) != reviewed['source_hashes']: raise ValueError('Saved inputs changed during meshing')
        source = worker / 'constant/polyMesh'
        expected = {name: digest(source / name) for name in MESH_FILES}
        target = safe_case_file(case, 'constant/polyMesh')
        if target.is_symlink(): raise ValueError('Cannot replace a symlink mesh')
        target.parent.mkdir(exist_ok=True)
        staging = case / 'constant' / ('.geometry-mesh-' + reviewed['preview_id'])
        try:
            shutil.copytree(source, staging)
            if any(digest(staging / name) != value for name, value in expected.items()): raise ValueError('Mesh changed while staging')
            had_mesh = target.exists()
            rename(staging, target, 2 if had_mesh else 1)
            backup = worker.parent / 'previous-polyMesh'
            try:
                if had_mesh: rename(staging, backup, 1)
                write_json(safe_case_file(case, RECORD), {'schema_version': 1, 'job_id': job_id,
                    'revision': reviewed['plan']['revision'], 'geometry_hash': active(case)['geometry_hash'],
                    'plan': reviewed['plan'], 'runtime': reviewed['runtime'], 'source_hashes': reviewed['source_hashes'],
                    'input_sha256': {name: digest(worker / name) for name in reviewed['files']}, 'mesh_sha256': expected,
                    'output_sha256': {path.relative_to(worker).as_posix(): digest(path) for path in
                        [worker / 'log.checkMesh', *sorted((worker / 'VTK').glob('**/boundary/*.vtp'))]},
                    'previous_mesh': str(backup.relative_to(case)) if had_mesh else None,
                    'worker': str(worker.relative_to(case)), 'quality': summary, 'created_at': time.time()})
            except Exception:
                if had_mesh: rename(backup if backup.exists() else staging, target, 2)
                else: rename(target, staging, 1)
                raise
        finally:
            if staging.exists(): shutil.rmtree(staging)



def status(case):
    path = safe_case_file(case, RECORD)
    if not path.is_file(): return {'status': 'unverified'}
    try:
        record = read_json(path)
        if record['schema_version'] != 1: raise ValueError('Unknown receipt version')
        if set(record['mesh_sha256']) != set(MESH_FILES) or set(record['input_sha256']) != set(dictionaries(MeshPlan.model_validate(record['plan']))):
            raise ValueError('Incomplete native mesh receipt')
        if 'log.checkMesh' not in record['output_sha256'] or len(record['output_sha256']) < 2:
            raise ValueError('Missing check/display evidence')
        worker = safe_case_file(case, record['worker'])
        job = jobs.get(record['job_id'])
        valid = bool(job and job.status == 'done' and job.extra.get('kind') == 'geometry-mesh' and Path(job.case_path) == case and job.extra.get('preview_id') == worker.parent.name)
        valid = valid and record['revision'] == active(case)['revision'] and record['geometry_hash'] == active(case)['geometry_hash'] and record['source_hashes'] == inputs(case)
        valid = valid and all(digest(safe_case_file(case, 'constant/polyMesh/' + name)) == value for name, value in record['mesh_sha256'].items())
        valid = valid and all(digest(safe_case_file(case, record['worker'] + '/' + name)) == value for name, value in record['input_sha256'].items())
        valid = valid and all(digest(safe_case_file(case, record['worker'] + '/' + name)) == value for name, value in record['output_sha256'].items())
        log = worker / 'log.checkMesh'
        valid = valid and record['quality']['mesh_ok'] and quality(log.read_text()) == record['quality']
        return {'status': 'current' if valid else 'stale', 'evidence': record}
    except (KeyError, TypeError, ValueError, OSError, HTTPException):
        return {'status': 'stale'}


def display(case):
    state = status(case)
    if state['status'] != 'current': raise HTTPException(409, 'Geometry mesh is missing or stale; review the explicit mesh task')
    record = state['evidence']; worker = safe_case_file(case, record['worker'])
    patches = []
    exports = {path.stem: path for path in sorted((worker / 'VTK').glob('**/boundary/*.vtp'))}
    for path in exports.values():
        piece = ET.parse(path).getroot().find('.//Piece')
        count = int(piece.get('NumberOfPoints', '0'))
        if count:
            patches.append({'name': path.stem, 'file': path.relative_to(case).as_posix(), 'preview_points': count,
                'source_points': count, 'reduced': False, 'source': 'native_polyMesh', 'static_url': case_asset_url(case, path.relative_to(case).as_posix())})
    if not patches: raise HTTPException(422, 'Native mesh boundary export is empty')
    return {'cache_version': 1, 'case_path': str(case), 'snapshot': record['job_id'], 'cache_dir': str(worker / 'VTK'),
            'max_points_per_patch': 500000, 'n_patches': len(patches), 'elapsed_seconds': 0, 'patches': patches}
