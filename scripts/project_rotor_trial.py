"""Allowlisted native trial inputs and evidence for the four-blade teaching rotor.

The Project runner owns confirmation, isolation, runtime selection and execution.
"""
from __future__ import annotations

import math
from pathlib import Path
import re


def staged_files(case: Path) -> dict[str, bytes]:
    from core.rotor_plan import rotor_inputs

    return rotor_inputs(case)


def commands(stage: str) -> list[tuple[str, ...]]:
    if stage == 'mesh':
        return [('blockMesh',), ('checkMesh', '-allTopology', '-allGeometry')]
    if stage == 'solve':
        return [('pimpleFoam',)]
    raise ValueError('Choose mesh or solve for the rotor trial.')


def _read(path: Path, limit: int) -> str:
    if path.is_symlink() or not path.is_file() or path.stat().st_size > limit:
        raise ValueError(f'Missing or oversized rotor evidence in {path.name}.')
    return path.read_text(encoding='utf-8')


def _finite(token: str) -> float:
    n = float(token)
    if not math.isfinite(n):
        raise ValueError('Non-finite rotor evidence.')
    return n


def _mesh(log: str) -> dict:
    def count(label: str) -> int:
        match = re.search(r'^\s*' + label + r'\s+(\d+)\b', log, re.MULTILINE)
        if not match:
            raise ValueError(f'Missing rotor mesh evidence for {label}.')
        return int(match[1])

    cells, rotor, points = count('cells:'), count('rotor'), count('points:')
    ami = [count('rotorAMI'), count('statorAMI')]
    if ('Mesh OK.' not in log.splitlines() or (cells, rotor, points, ami) != (6376, 3976, 13568, [168, 160])):
        raise ValueError('Review the mesh check, rotor zone and both sides of the AMI.')
    return dict(stage='mesh', mesh_ok=True, cells=cells, rotor_cells=rotor, points=points, ami_faces=ami)


def _probe_values(folder: Path, field: str, width: int) -> list[float]:
    text = _read(folder / field, 64_000)
    rows = [line for line in text.splitlines() if line.strip() and not line.lstrip().startswith('#')]
    if len(rows) != 25:
        raise ValueError(f'Incomplete rotor probe series for {field}.')
    for index, row in enumerate(rows, start=1):
        values = [_finite(s) for s in row.replace('(', ' ').replace(')', ' ').split()]
        if len(values) != width + 1 or not math.isclose(values[0], index * 0.002):
            raise ValueError(f'Invalid rotor probe samples for {field}.')
    return values[1:]


def summarize(directory: Path, stage: str) -> dict:
    """Fail closed if a log is truncated or the run lacks required probe evidence."""
    application = commands(stage)[-1][0]
    log = _read(directory / f'log.{application}', 4_000_000)
    invocations = re.findall(r'(?m)^Exec\s*:\s*(?:\S*/)?(.+)$', log)
    if (not log.rstrip().endswith('\nEnd') or 'FOAM FATAL' in log
            or len(invocations) != 1 or tuple(invocations[0].split()) != commands(stage)[-1]
            or not re.search(r'(?m)^Build\s*:.*\bOPENFOAM=2306\b', log)):
        raise ValueError(f'Incomplete rotor {application} log.')
    if stage == 'mesh':
        return _mesh(log)
    times = re.findall(r'^Time = (\S+)', log, re.MULTILINE)
    courant = re.findall(r'^Courant Number mean: \S+ max: (\S+)', log, re.MULTILINE)
    continuity = re.findall(r'^time step continuity errors .*cumulative = (\S+)', log, re.MULTILINE)
    if (len(times) != 250 or _finite(times[-1]) != 0.05 or not courant or not continuity
            or 'Applying motion to cellZone: rotor' not in log):
        raise ValueError('Missing startup, rotor motion or continuity evidence.')
    folder = directory / 'postProcessing/velocity_samples/0'
    u, p = _probe_values(folder, 'U', 6), _probe_values(folder, 'p', 2)
    return dict(stage='solve', end_time_s=0.05, steps=len(times), max_courant=max(map(_finite, courant)),
                cumulative_continuity_error=_finite(continuity[-1]),
                probes=[dict(x_m=x, U_m_s=u[i*3:i*3+3], p_m2_s2=p[i]) for i, x in enumerate((0.030, 0.042))])
