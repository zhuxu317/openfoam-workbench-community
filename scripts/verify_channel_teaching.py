#!/usr/bin/env python3
"""Bounded real-v2206 validation for a fresh managed channel teaching Case."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))

from core.case_configuration import read_config
from core.case_preparation import preparation_status
from core.solvers import get_solver

SAMPLES = (0.005, 0.015, 0.03)


def foam_list(content, item_pattern):
    match = re.search(r'(?m)^\s*(\d+)\s*\n\s*\(\s*\n(.*?)\n\s*\)', content, re.S)
    if not match:
        raise ValueError('OpenFOAM ASCII list is not in the verified bounded form')
    rows = re.findall(item_pattern, match[2], re.M)
    if len(rows) != int(match[1]):
        raise ValueError('OpenFOAM ASCII list count differs from its rows')
    return rows


def face_areas(case, patch):
    points = [tuple(map(float, row)) for row in foam_list((case / 'constant/polyMesh/points').read_text(),
        r'^\s*\(\s*([-+\d.eE]+)\s+([-+\d.eE]+)\s+([-+\d.eE]+)\s*\)\s*$')]
    faces = [tuple(map(int, row.split())) for row in foam_list((case / 'constant/polyMesh/faces').read_text(),
        r'^\s*\d+\s*\(\s*([\d\s]+)\s*\)\s*$')]
    boundary = (case / 'constant/polyMesh/boundary').read_text()
    match = re.search(r'\b' + re.escape(patch) + r'\s*\{([^{}]+)\}', boundary)
    if not match:
        raise ValueError('Named inlet is absent from polyMesh/boundary')
    count = int(re.search(r'\bnFaces\s+(\d+)\s*;', match[1])[1])
    start = int(re.search(r'\bstartFace\s+(\d+)\s*;', match[1])[1])
    result = []
    for face in faces[start:start + count]:
        vertices = [points[index] for index in face]
        centre = tuple(sum(point[axis] for point in vertices) / len(vertices) for axis in range(3))
        origin = vertices[0]
        area = 0.0
        for i in range(1, len(vertices) - 1):
            a = [vertices[i][j] - origin[j] for j in range(3)]
            b = [vertices[i + 1][j] - origin[j] for j in range(3)]
            cross = (a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0])
            area += math.sqrt(sum(v*v for v in cross)) / 2
        if area <= 0:
            raise ValueError('Zero-area inlet face')
        result.append((area, centre))
    if len(result) != count:
        raise ValueError('Inlet face count differs from polyMesh boundary')
    return result


def written_patch_values(path, patch, count):
    content = path.read_text()
    start = re.search(r'\b' + re.escape(patch) + r'\s*\{', content)
    if not start:
        raise ValueError('Written field does not contain the inlet patch')
    depth = 1
    end = start.end()
    while depth and end < len(content):
        depth += (content[end] == '{') - (content[end] == '}')
        end += 1
    if depth:
        raise ValueError('Written inlet patch block is incomplete')
    text = content[start.end():end - 1]
    uniform = re.search(r'\bvalue\s+uniform\s+\(\s*([-+\d.eE]+)\s+([-+\d.eE]+)\s+([-+\d.eE]+)\s*\)\s*;', text)
    if uniform:
        return [tuple(map(float, uniform.groups()))] * count
    nonuniform = re.search(r'\bvalue\s+nonuniform\s+List<vector>\s*(\d+)\s*\((.*?)\)\s*;', text, re.S)
    if not nonuniform:
        raise ValueError('Written inlet value is neither a supported uniform nor vector list')
    vectors = [tuple(map(float, row)) for row in re.findall(
        r'\(\s*([-+\d.eE]+)\s+([-+\d.eE]+)\s+([-+\d.eE]+)\s*\)', nonuniform[2])]
    if len(vectors) != count or count != int(nonuniform[1]):
        raise ValueError('Written inlet list length differs from actual patch faces')
    return vectors


def mean_at(schedule, time_value):
    if time_value <= schedule[0][0]:
        return schedule[0][1]
    for left, right in zip(schedule, schedule[1:]):
        if time_value <= right[0]:
            return left[1] + (right[1] - left[1]) * (time_value - left[0]) / (right[0] - left[0])
    return schedule[-1][1]


def run(case, name, bashrc, *args):
    log = case / '.prepfoam/channel-teaching' / (name + '.log')
    log.parent.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    with log.open('w') as output:
        proc = subprocess.run(['bash', '-c',
            'source "$1" "" >/dev/null 2>&1 || exit 90; exec "$3" -case "$2" "${@:4}"',
            'verify-channel', str(bashrc), str(case), name, *args],
            cwd=case, stdout=output, stderr=subprocess.STDOUT, timeout=90,
            env={**os.environ, 'OMP_NUM_THREADS': '1'})
    if proc.returncode:
        raise RuntimeError(f'{name} exited {proc.returncode}; inspect {log}')
    return {'exit_code': proc.returncode, 'elapsed_s': round(time.monotonic() - started, 3),
            'log': str(log.relative_to(case)), 'sha256': hashlib.sha256(log.read_bytes()).hexdigest()}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--case', required=True, type=Path)
    parser.add_argument('--case-id', required=True)
    parser.add_argument('--inspect-existing', action='store_true', help='Validate an already completed bounded run without executing it again')
    args = parser.parse_args()
    case = args.case.resolve(strict=True)
    config = read_config(case)
    if not config or not config.inlet_function or config.solver_profile != 'pimpleFoam-v2206' or not any(
        'Laminar teaching example' in note for note in config.notes):
        raise SystemExit('Refusing non-teaching or non-pimple Case')
    if preparation_status(case, config)['status'] != 'native_generated':
        raise SystemExit('Refusing Case without current native file hashes and adapter receipt')
    if math.prod(config.parameters['mesh_cells'].value) > 200000 or config.parameters['end_time'].value > 0.04:
        raise SystemExit('Refusing resource limits beyond the teaching smoke budget')
    if not args.inspect_existing and any(path.is_dir() and path.name != '0' and re.fullmatch(r'\d+(?:\.\d+)?', path.name) for path in case.iterdir()):
        raise SystemExit('Refusing to overwrite existing solver results')
    preset = get_solver(config.solver_profile)
    result = {'case_id': args.case_id, 'case_name': case.name, 'profile': config.solver_profile,
              'inlet_function': config.inlet_function.model_dump(mode='json'), 'cells_requested': math.prod(config.parameters['mesh_cells'].value),
              'single_rank': True, 'sample_times_s': SAMPLES, 'commands': {}}
    for command, extra in (('blockMesh', ()), ('checkMesh', ('-allGeometry', '-allTopology')), ('pimpleFoam', ())):
        if args.inspect_existing:
            log = case / '.prepfoam/channel-teaching' / (command + '.log')
            if not log.is_file():
                raise RuntimeError(f'Missing prior {command} log')
            result['commands'][command] = {'status': 'previous_run_inspected', 'log': str(log.relative_to(case)),
                'sha256': hashlib.sha256(log.read_bytes()).hexdigest()}
        else:
            result['commands'][command] = run(case, command, preset.bashrc, *extra)
        if command == 'checkMesh' and 'Mesh OK.' not in (case / '.prepfoam/channel-teaching/checkMesh.log').read_text():
            raise RuntimeError('checkMesh returned zero but did not report Mesh OK')
    solver_log = (case / '.prepfoam/channel-teaching/pimpleFoam.log').read_text()
    if not re.search(r'(?m)^End\s*$', solver_log):
        raise RuntimeError('Solver log did not finish normally')
    faces = face_areas(case, config.inlet_function.patch)
    result['inlet_faces'] = len(faces)
    result['samples'] = []
    for t in SAMPLES:
        path = case / format(t, '.15g') / 'U'
        values = written_patch_values(path, config.inlet_function.patch, len(faces))
        mean = mean_at(config.inlet_function.time_values_s_mps, t)
        expected = []
        for _, centre in faces:
            eta = (centre[1] - config.inlet_function.origin_y_m) / config.inlet_function.height_m
            expected.append(mean if config.inlet_function.spatial_profile == 'uniform' else 6 * mean * eta * (1-eta))
        errors = [abs(vector[0]-reference) for vector, reference in zip(values, expected)]
        if any(abs(vector[1]) > 1e-10 or abs(vector[2]) > 1e-10 for vector in values) or max(errors) > 2e-8:
            raise RuntimeError(f'Written U on inlet differs from the configured function at {t} s')
        area = sum(row[0] for row in faces)
        weighted = sum(row[0]*vector[0] for row, vector in zip(faces, values))/area
        result['samples'].append({'time_s': t, 'target_analytic_mean_mps': mean,
            'written_area_weighted_mean_mps': weighted,
            'mean_sampling_error_mps': weighted-mean, 'max_pointwise_error_mps': max(errors),
            'written_peak_mps': max(vector[0] for vector in values),
            'field_sha256': hashlib.sha256(path.read_bytes()).hexdigest()})
    report = case / '.prepfoam/channel-teaching/validation.json'
    report.write_text(json.dumps(result, indent=2, sort_keys=True) + '\n')
    print(json.dumps({'case_id': args.case_id, 'case': case.name, 'report': str(report),
        'cells': result['cells_requested'], 'samples': result['samples']}, sort_keys=True))


if __name__ == '__main__':
    main()
