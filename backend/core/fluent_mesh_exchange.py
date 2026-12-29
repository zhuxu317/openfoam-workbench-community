"""Convert a registered Fluent ASCII mesh into an empty OpenFOAM Case."""
from pathlib import Path
from tempfile import TemporaryDirectory
import hashlib
import json
import os
import re
import signal
import subprocess

from fastapi import HTTPException

from core import case_access, custom_systems, project_environment
from core.case_check import _patch_catalog
from core.case_documents import document_path
from core.geometry_mesh import MESH_FILES, digest, header
from core.openfoam_compatibility import probe_runtime, runtime_inventory

TYPE_ID = 'workbench.fluent-meshing'
MESH_LIMIT = 32 * 1024 * 1024
RECEIPT = 'constant/polyMesh/.workbench-fluent-import.json'


def choices():
    return [{'id': row['id'], 'version': row['version']} for row in runtime_inventory()['runtimes']
            if row['configured'] and row['in_target_range']]


def _artifact(record, project):
    instance = next((row for row in project['document']['instances']
                     if row['id'] == record['instance_id'] and not row['archived']), None)
    if (not instance or instance['type_id'] != TYPE_ID or record['port_id'] != 'mesh'
            or Path(record['filename']).suffix.lower() != '.msh'):
        raise HTTPException(422, 'Choose a Fluent Mesh artifact from an active Fluent Meshing System.')
    if record['size'] > MESH_LIMIT:
        raise HTTPException(413, 'Fluent ASCII mesh conversion is limited to 32 MiB.')


def _run(work, runtime, log, program, *args):
    with (work / log).open('wb') as output:
        try:
            process = subprocess.Popen(
                ['bash', '-c', 'source "$1" "" >/dev/null 2>&1 || exit 1; shift; exec "$@"',
                 'workbench-fluent-mesh', runtime['bashrc'], program, *args],
                cwd=work, stdout=output, stderr=subprocess.STDOUT, start_new_session=True,
            )
        except OSError as error:
            raise HTTPException(503, 'Cannot start the selected OpenFOAM utility.') from error
        try:
            code = process.wait(timeout=45)
        except subprocess.TimeoutExpired as error:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()
            raise HTTPException(422, 'OpenFOAM mesh conversion or validation timed out.') from error
    with (work / log).open('rb') as output:
        log_size = output.seek(0, os.SEEK_END)
        output.seek(max(0, log_size - 8000))
        report = output.read().decode(errors='replace')
    if code != 0:
        message = next((line.strip() for line in report.splitlines() if 'FOAM FATAL' in line), '')
        raise HTTPException(422, {'message': f'{Path(program).name} failed ({code}). {message}', 'log': report})
    return report


def _convert(work, artifact, runtime, scale, expected_sha):
    with artifact.open('rb') as stream:
        payload = stream.read(MESH_LIMIT + 1)
    if len(payload) > MESH_LIMIT:
        raise HTTPException(413, 'Fluent ASCII mesh conversion is limited to 32 MiB.')
    if hashlib.sha256(payload).hexdigest() != expected_sha:
        raise HTTPException(409, 'The registered Fluent artifact changed. Register the current export again.')
    if any(byte > 126 or byte < 32 and byte not in b'\t\r\n' for byte in payload):
        raise HTTPException(415, 'Export a legacy ASCII Fluent .msh file for this importer.')
    (work / 'mesh.msh').write_bytes(payload)
    (work / 'constant').mkdir()
    (work / 'system').mkdir()
    (work / 'system/controlDict').write_text(header('controlDict') +
        'application simpleFoam; startTime 0; endTime 1; deltaT 1; writeInterval 1;\n')
    (work / 'system/fvSchemes').write_text(header('fvSchemes') + 'ddtSchemes {} gradSchemes {} divSchemes {} laplacianSchemes {} interpolationSchemes {} snGradSchemes {}\n')
    (work / 'system/fvSolution').write_text(header('fvSolution') + 'solvers {}\n')
    conversion = _run(work, runtime, 'convert.log', runtime['executable'], '-scale', str(scale), 'mesh.msh')
    report = _run(work, runtime, 'check.log', runtime['checkmesh'], '-allTopology', '-allGeometry')
    if not re.search(r'(?m)^\s*Mesh OK\.\s*$', report):
        raise HTTPException(422, {'message': 'checkMesh did not pass all checks.', 'log': report})
    mesh = work / 'constant/polyMesh'
    if any(not (mesh / name).is_file() for name in MESH_FILES):
        raise HTTPException(422, 'The converter did not produce a complete single-region polyMesh.')
    patches = _patch_catalog(work)
    if not patches or any(row['name'] == 'defaultFaces' for row in patches):
        raise HTTPException(422, 'Give every boundary face a named Fluent zone before import.')
    source_types = {name: kind for kind, name in re.findall(
        r'(?m)^Creating patch .* type: ([^\s]+) name: ([^\s]+)', conversion)}
    return mesh, [{**patch, 'source_type': source_types.get(patch['name'], '')} for patch in patches], report


def _empty_target(case):
    target = document_path(case, 'constant/polyMesh')
    if not target.parent.is_dir():
        raise HTTPException(422, 'Select an OpenFOAM Case with a constant directory.')
    if target.exists() or any((child / 'polyMesh').exists() for child in target.parent.iterdir()
                              if child.is_dir()) or any(
        entry.is_dir() and entry.name != '0' and (re.fullmatch(r'\d+(?:\.\d+)?(?:[eE][+-]?\d+)?', entry.name)
                                                 or entry.name.startswith('processor'))
        for entry in case.iterdir()
    ):
        raise HTTPException(409, 'Choose a Case without a saved mesh or results. Existing data was preserved.')
    return target


def recorded_review(case, artifact_id):
    path = document_path(case, RECEIPT)
    if not path.is_file() or path.stat().st_size > 32768:
        return None
    try:
        record = json.loads(path.read_text())
        if record['artifact_id'] != artifact_id:
            return None
        current = all(digest(document_path(case, f'constant/polyMesh/{name}')) == record['mesh_hashes'][name]
                      for name in MESH_FILES)
        return {**record, 'status': 'adopted' if current else 'outdated'}
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _review_context(case, artifact_id, revision, input_revision):
    case_access.check_idle(case)
    case_access.check_revision(case, input_revision)
    project = custom_systems.read_project(case)
    if project['revision'] != revision:
        raise HTTPException(409, 'Systems changed. Open the saved mesh artifact again.')
    record, path = custom_systems.resolve_artifact(case, artifact_id)
    _artifact(record, project)
    if record['units'] == 'unspecified':
        raise HTTPException(422, 'Register the Fluent mesh with its source length units.')
    return record, path, _empty_target(case)


def review(case, artifact_id, revision, input_revision, runtime_id, preview_hash=''):
    with case_access.case_lock(case):
        record, path, target = _review_context(case, artifact_id, revision, input_revision)
    runtime = probe_runtime(runtime_id, 'fluentMeshToFoam')
    if not (runtime.get('solver_available') and runtime.get('checkmesh_available')):
        raise HTTPException(422, 'Select a local OpenFOAM installation with fluentMeshToFoam and checkMesh.')
    project_environment.require_tool_runtime(case, runtime)
    scale = {'m': 1, 'cm': .01, 'mm': .001}[record['units']]
    with TemporaryDirectory(prefix='.fluent-mesh-', dir=case) as directory:
        mesh, patches, report = _convert(Path(directory), path, runtime, scale, record['sha256'])
        payload = {'artifact_id': artifact_id, 'artifact_sha256': record['sha256'],
                   'project_revision': revision, 'input_revision': input_revision,
                   'runtime': runtime['version'], 'runtime_id': runtime_id,
                   'runtime_fingerprint': runtime['fingerprint'], 'units': record['units'],
                   'patches': patches, 'mesh_hashes': {name: digest(mesh / name) for name in MESH_FILES}}
        checksum = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
        result = {**payload, 'preview_hash': checksum, 'status': 'adopted' if preview_hash else 'preview',
                  'check_mesh': 'passed', 'log': report, 'case_inputs_changed': bool(preview_hash)}
        with case_access.case_lock(case):
            _review_context(case, artifact_id, revision, input_revision)
            project_environment.require_tool_runtime(case, runtime)
            if preview_hash and checksum != preview_hash:
                raise HTTPException(409, 'The conversion evidence changed. Review the mesh again.')
            if preview_hash:
                (mesh / Path(RECEIPT).name).write_text(json.dumps(result) + '\n')
                # The receipt moves with the entire mesh. Boundary-field review remains separate.
                mesh.rename(target)
            return {**result, 'revision': case_access.revision(case)}
