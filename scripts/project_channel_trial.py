"""Fixed-size channel startup on a reviewed v2306 guest, independent of the Case runtime."""
from __future__ import annotations

import math
from pathlib import Path
import re

from core import case_access
from core.case_check import mesh_log_evidence
from core.case_configuration import read_config, safe_path
from core.case_preparation import pimple_files
from core.channel_teaching import from_plan
from core.interactive_plan import shared
from core.simulation_plan import read_plan_record

MONITORS = {
    'inletQ': ('boundary_xmin', 'sum', 'phi'),
    'outletQ': ('boundary_xmax', 'sum', 'phi'),
    'inletP': ('boundary_xmin', 'areaAverage', 'p'),
    'outletP': ('boundary_xmax', 'areaAverage', 'p'),
}
TIMES = [i / 200 for i in range(1, 9)]


def commands(stage: str) -> list[tuple[str, ...]]:
    if stage == 'mesh':
        return [('blockMesh',), ('checkMesh', '-allTopology', '-allGeometry')]
    if stage == 'solve':
        return [('pimpleFoam',)]
    raise ValueError('Choose mesh or solve for the channel trial.')


def _monitor(name, patch, operation, field):
    return f"""    {name}
    {{
        type surfaceFieldValue;
        libs (fieldFunctionObjects);
        regionType patch;
        name {patch};
        operation {operation};
        fields ({field});
        writeFields false;
        writeControl timeStep;
        writeInterval 1;
        writePrecision 12;
        log false;
    }}"""


def staged_files(case: Path) -> dict[str, bytes]:
    revision = case_access.revision(case)
    version, plan = read_plan_record(case)
    design = plan.document.design if plan else None
    if (not design or design.model != 'channel' or design.objects or design.sweep
            or shared(case, version, revision)['design']):
        raise ValueError('Confirm one uniform teaching channel and resolve shared changes first.')
    # Compile from trusted defaults and the five validated numbers. Do not read a Case dictionary or change its binding.
    config = from_plan(design.values)
    if read_config(case) != config:
        raise ValueError('Apply the channel settings to an unmodified uniform teaching copy.')
    for folder in ('system', '0', 'constant'):
        path = safe_path(case, folder)
        if path.exists() and (not path.is_dir() or any(path.iterdir())):
            raise ValueError('Use a fresh channel copy without native inputs.')
    dims = config.geometry.domain_max_m
    sizes = [side / count for side, count in zip(dims, (24, 12, 2))]
    speed = config.inlet_function.time_values_s_mps[0][1]
    if (not all(.001 <= side <= 5 for side in dims) or not 0 < speed <= .1
            or speed * .005 / sizes[0] > .25 or max(sizes) / min(sizes) > 50
            or abs(design.values['outlet_m2_s2']) > 100):
        raise ValueError('For this startup use 1–5000 mm sides, U ≤ 0.1 m/s, inlet Co ≤ 0.25, '
                         'cell aspect ratio ≤ 50 and |outlet pressure| ≤ 100 m²/s².')
    files = pimple_files(config)
    functions = '\n'.join(_monitor(name, *spec) for name, spec in MONITORS.items())
    files['system/controlDict'] += '\nfunctions\n{\n' + functions + '\n}\n'
    case_access.check_revision(case, revision)
    if read_plan_record(case)[0] != version:
        raise ValueError('The channel Plan changed. Review the trial again.')
    return {name: text.encode('utf-8') for name, text in files.items()}


def _text(directory, name, size):
    path = safe_path(directory, name)
    if not path.is_file() or not 0 < path.stat().st_size <= size:
        raise ValueError(f'Missing or oversized channel evidence in {name}.')
    return path.read_text(encoding='utf-8')


def _values(directory, name):
    patch, operation, field = MONITORS[name]
    text = _text(directory, f'postProcessing/{name}/0/surfaceFieldValue.dat', 64_000)
    if (not re.search(r'(?m)^#\s*Region(?: type)?\s*:\s*patch ' + patch + r'\s*$', text)
            or not re.search(r'(?m)^#\s*Faces\s*:\s*24\s*$', text)
            or not re.search(r'(?m)^#\s*Time\s+' + re.escape(f'{operation}({field})') + r'\s*$', text)):
        raise ValueError(f'Check the patch, support size and field for {name}.')
    rows = [row.split() for row in text.splitlines() if row.strip() and not row.lstrip().startswith('#')]
    if len(rows) != len(TIMES) or any(len(r) != 2 or float(r[0]) != t or not math.isfinite(float(r[1]))
                                     for t, r in zip(TIMES, rows)):
        raise ValueError(f'Incomplete channel samples for {name}.')
    return [float(r[1]) for r in rows]


def summarize(directory: Path, stage: str) -> dict:
    command = commands(stage)[-1]
    log = _text(directory, 'log.' + command[0], 4_000_000)
    invocations = re.findall(r'(?m)^Exec\s*:\s*(?:\S*/)?(.+)$', log)
    if (not log.rstrip().endswith('\nEnd') or 'FOAM FATAL' in log or len(invocations) != 1
            or tuple(invocations[0].split()) != command or not re.search(r'(?m)^Build\s*:.*\bOPENFOAM=2306\b', log)):
        raise ValueError('Incomplete channel v2306 log.')
    if stage == 'mesh':
        mesh = mesh_log_evidence(log)
        if (mesh['check_mesh_ok'] is not True or mesh['cells'] != 576 or mesh['points'] != 975
                or len(mesh['regions']) != 1):
            raise ValueError('Check the 24 × 12 × 2 channel mesh.')
        return dict(stage='mesh', mesh_ok=True, cells=mesh['cells'], points=mesh['points'])
    times = list(map(float, re.findall(r'(?m)^Time = (\S+)', log)))
    # v2306 prints extra Courant readings at initialization, before the first time step.
    intervals = re.split(r'(?m)^Time = ', log)[:-1]
    readings = [re.findall(r'(?m)^Courant Number mean: \S+ max: (\S+)', span) for span in intervals]
    co = [float(v) for group in readings for v in group]
    if times != TIMES or not all(readings) or not all(0 <= n < math.inf for n in co):
        raise ValueError('Check the eight channel steps and Courant evidence.')
    samples = {name: _values(directory, name) for name in MONITORS}
    rows = [[t, -a, b] for t, a, b in zip(TIMES, samples['inletQ'], samples['outletQ'])]
    drop = samples['inletP'][-1] - samples['outletP'][-1]
    if not math.isfinite(drop) or any(inlet <= 0 or outlet <= 0 for _, inlet, outlet in rows):
        raise ValueError('Review the pressure drop and signed flow directions.')
    return dict(stage='solve', steps=len(times), time_s=times[-1], max_courant=max(co),
                inlet_flow_m3_s=rows[-1][1], outlet_flow_m3_s=rows[-1][2], pressure_drop_m2_s2=drop,
                series=dict(kind='channel', source='postProcessing/{inletQ,outletQ}/0/surfaceFieldValue.dat', samples=rows))
