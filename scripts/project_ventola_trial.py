"""Rebuild a ten-iteration Ventola trial from shipped inputs and approved Plan numbers.

The Project runner owns confirmation and execution. Neither the trial dictionaries
nor the generated meshes, logs and fields are published into the original Case.
"""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from core import case_access, plan_preparation, ventola_mesh
from core.case_check import mesh_log_evidence
from core.case_configuration import CONFIG_FILE, Configuration, read_config, safe_path
from core.channel_sandbox import VENTOLA_COMMANDS
from core.interactive_plan import shared
from core.simulation_plan import read_plan_record
from core.tutorial_projects import PROJECT_FILE, TUTORIAL_ROOT
from openfoam_dict import format_generated_foam

# These reviewed bundles differ only in the README attribution. Pin the full
# manifest in both cases and still verify every file used for reconstruction.
REVIEWED_MANIFEST_SHA256 = frozenset({
    'b465b12801660910470e72f3976893d5ce060a8855dcfcd4335b4f8d06bae475',
    'd5d29dbd34cd7aaca23ad79dce852b4c01a5f16eb80a9c95f0394ec20c8d787a',
})
CONTROL = 'system/controlDict'
ROOTS = ('0', 'system', 'constant')


def commands(stage: str) -> list[tuple[str, ...]]:
    if stage == 'mesh':
        return list(VENTOLA_COMMANDS[:3])
    if stage == 'solve':
        return [('chtMultiRegionSimpleFoam',)]
    raise ValueError('Choose mesh or solve for the Ventola trial.')


def _bytes(directory, name, limit):
    path = safe_path(directory, name)
    if not path.is_file() or not 0 < path.stat().st_size <= limit:
        raise ValueError(f'Missing or oversized Ventola file: {name}.')
    return path.read_bytes()


def _trusted_inputs():
    source = TUTORIAL_ROOT / ventola_mesh.VENTOLA
    manifest = _bytes(source, 'bundle-manifest.json', 64_000)
    if hashlib.sha256(manifest).hexdigest() not in REVIEWED_MANIFEST_SHA256:
        raise ValueError('Restore the reviewed Ventola bundle manifest.')
    inputs = {}
    for name, digest in json.loads(manifest)['files'].items():
        if name.split('/')[0] not in ROOTS and name not in (CONFIG_FILE, PROJECT_FILE, 'freeform.scad'):
            continue
        data = _bytes(source / 'case', name, 3_000_000)
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError(f'Restore the original Ventola tutorial file {name}.')
        inputs[name] = data
    return inputs


def _check_layout(case, inputs):
    expected = {}
    for name in inputs:
        if name.split('/')[0] in ROOTS:
            for path in Path(name).parents:
                if path.parts:
                    expected.setdefault(str(path), set()).add(Path(name).parts[len(path.parts)])
    for folder, names in expected.items():
        path = safe_path(case, folder)
        if not path.is_dir() or {item.name for item in path.iterdir()} != names:
            raise ValueError(f'Review missing or additional inputs in {folder}. Use a fresh Ventola tutorial copy.')
    if safe_path(case, '0.orig').exists():
        raise ValueError('Use the original Ventola initial fields without 0.orig.')
    ventola_mesh.empty_target(case)


def _trial_control(data):
    text = data.decode()
    for key, original, trial in (('startFrom', 'latestTime', 'startTime'),
                                 ('endTime', '300', '10'), ('writeInterval', '50', '10')):
        text, count = re.subn(r'\b' + key + r'\s+' + original + r'\s*;', f'{key} {trial};', text)
        if count != 1:
            raise ValueError(f'Review the Ventola trial {key}.')
    return text.encode()


def staged_files(case: Path) -> dict[str, bytes]:
    revision = case_access.revision(case)
    plan_revision, record = read_plan_record(case)
    design = record and record.document.design
    if (not design or design.model != 'cooling' or len(design.goals) != 1
            or record.document.external_flow or shared(case, plan_revision, revision)['design']):
        raise ValueError('Confirm one Ventola maximum-temperature goal and resolve the shared Plan draft.')
    inputs = _trusted_inputs()
    _check_layout(case, inputs)
    if read_config(case) != Configuration.model_validate_json(inputs[CONFIG_FILE]):
        raise ValueError('Review the custom configuration. Use the standard Ventola setup for this trial.')

    # Only the bundled template supplies executable text. Reproduce the supported
    # installation layout before compiling the exact same typed design twice.
    compact = _bytes(case, CONTROL, 64_000).startswith(b'FoamFile ')
    with TemporaryDirectory(prefix='ofw-ventola-inputs-') as temp:
        reference = Path(temp).resolve()
        for name, data in inputs.items():
            if not compact and data.startswith(b'FoamFile '):
                data = inputs[name] = format_generated_foam(data.decode()).encode()
            path = reference / name
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_bytes(data)
        edits = plan_preparation._compile(reference, design)
        inputs.update({name: text.encode() for name, text in edits.items()})

    for name, content in inputs.items():
        if name != CONFIG_FILE and _bytes(case, name, len(content) + 1024) != content:
            raise ValueError(f'Review {name}. Apply the Plan to an unmodified Ventola tutorial copy first.')
    if plan_preparation._compile(case, design):
        raise ValueError('Review and apply the outstanding Ventola input changes before running.')
    case_access.check_revision(case, revision)
    if read_plan_record(case)[0] != plan_revision:
        raise ValueError('The Ventola Plan changed. Review the trial again.')

    files = {name: content for name, content in inputs.items()
             if name.split('/')[0] in ROOTS and not name.startswith('constant/triSurface/')
             and not name.endswith('/decomposeParDict')}
    files[CONTROL] = _trial_control(files[CONTROL])
    files.update({'mesh/' + name: text.encode() for name, text in ventola_mesh.recipe().items()})
    return files


def _log(directory, command):
    text = _bytes(directory, 'log.' + command[0], 4_000_000).decode()
    invocations = re.findall(r'(?m)^Exec\s*:\s*(?:\S*/)?(.+)$', text)
    if (not text.rstrip().endswith('\nEnd') or 'FOAM FATAL' in text or len(invocations) != 1
            or tuple(invocations[0].split()) != command
            or not re.search(r'(?m)^Build\s*:.*\bOPENFOAM=2306\b', text)):
        raise ValueError(f'Incomplete or mismatched Ventola v2306 {command[0]} log.')
    return text


def _mesh(log):
    report = mesh_log_evidence(log)
    shapes = {r['region']: (r['cells'], r['points']) for r in report['regions']}
    if (report['check_mesh_ok'] is not True or len(report['regions']) != 2
            or shapes != ventola_mesh.SHAPES or log.count('Mesh OK.') != 2):
        raise ValueError('Check both Ventola regions and their cell and point counts.')
    return dict(stage='mesh', mesh_ok=True, cells=report['cells'], regions=report['regions'])


def _sample(directory, name, region, heading):
    text = _bytes(directory, 'postProcessing/' + name, 64_000).decode()
    rows = [row.split() for row in text.splitlines() if row.strip() and not row.lstrip().startswith('#')]
    if (len(rows) != 1 or len(rows[0]) != 2 or float(rows[0][0]) != 10
            or not math.isfinite(float(rows[0][1]))
            or not re.search(r'(?m)^#\s*Time\s+' + re.escape(heading) + r'\s*$', text)):
        raise ValueError(f'Expected a single iteration 10 sample of {heading} in {name}.')
    if region == 'aluminium':
        label, count, size = 'all aluminium', 'Cells', ventola_mesh.SHAPES[region][0]
    else:
        side = 'aluminium' if region == 'heat_source' else 'air'
        label, count, size = 'patch ' + region, 'Faces', ventola_mesh.PATCHES[side][region]
    if (not re.search(r'(?m)^#\s*Region(?: type)?\s*:\s*' + label + r'\s*$', text)
            or not re.search(r'(?m)^#\s*' + count + r'\s*:\s*' + str(size) + r'\s*$', text)):
        raise ValueError(f'Check the Ventola region and support size in {name}.')
    return float(rows[0][1])


def summarize(directory: Path, stage: str) -> dict:
    command = commands(stage)[-1]
    if stage == 'mesh':
        folder = directory if (directory / 'log.checkMesh').exists() else safe_path(directory, 'mesh')
        return _mesh(_log(folder, command))
    log = _log(directory, command)
    if (re.findall(r'(?m)^Time = (\S+)', log) != [str(i) for i in range(1, 11)]
            or log.count('Solving for fluid region air') != 10
            or log.count('Solving for solid region aluminium') != 10):
        raise ValueError('Require all ten air and aluminium iterations.')
    folder = 'aluminium/ofw_plan_max_T/0/'
    monitors = [kind for kind in ('volFieldValue', 'surfaceFieldValue')
                if safe_path(directory, f'postProcessing/{folder}{kind}.dat').is_file()]
    if len(monitors) != 1:
        raise ValueError('Review the single aluminium or heat-source maximum temperature monitor.')
    kind = monitors[0]
    scope = 'aluminium' if kind == 'volFieldValue' else 'heat_source'
    maximum = _sample(directory, folder + kind + '.dat', scope, 'max(T)')
    # v2306 reports surface support before the sampled maximum on a patch.
    support = r'(?:total faces\s*=\s*185\s+total area\s*=\s*[0-9.eE+-]+\s+)?' if scope == 'heat_source' else ''
    logged = re.findall(r'(?m)^' + kind + r' ofw_plan_max_T write:\s+' + support
                        + r'max\(' + scope + r'\) of T = (\S+)', log)
    if maximum <= 0 or len(logged) != 1 or not math.isclose(maximum, float(logged[0]), rel_tol=1e-8):
        raise ValueError('Check the final maximum-temperature monitor against the solver log.')
    inlet, outlet = (_sample(directory, f'air/{side}_mass/0/surfaceFieldValue.dat', side, 'sum(phi)')
                     for side in ('inlet', 'outlet'))
    return dict(stage='solve', iterations=10, max_T_K=maximum,
                monitor_scope='aluminium' if scope == 'aluminium' else 'aluminium/heat_source',
                inlet_mass_kg_s=inlet, outlet_mass_kg_s=outlet)
