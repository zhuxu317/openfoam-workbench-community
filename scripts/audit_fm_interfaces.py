#!/usr/bin/env python3
"""Read-only ASCII polyMesh audit of gas/1D-solid mappedWall interfaces."""
from __future__ import annotations

import argparse
from collections import Counter
import json
import math
from pathlib import Path
import re
import subprocess


def list_rows(path, parser):
    with path.open() as stream:
        header = []
        for line in stream:
            header.append(line)
            if line.strip() == '}':
                break
        if not any('format' in line and 'ascii' in line for line in header):
            raise ValueError(f'Only ASCII polyMesh is supported: {path}')
        for line in stream:
            if line.strip().isdigit():
                count = int(line.strip())
                break
        else:
            raise ValueError(f'No list length: {path}')
        if next(stream).strip() != '(':
            raise ValueError(f'Malformed list: {path}')
        result = []
        for _ in range(count):
            result.append(parser(next(stream).strip()))
        if next(stream).strip() != ')':
            raise ValueError(f'Unterminated list: {path}')
        return result


def points(path):
    def parse(line):
        if not line.startswith('(') or not line.endswith(')'):
            raise ValueError('Malformed point')
        point = tuple(float(item) for item in line[1:-1].split())
        if len(point) != 3 or not all(math.isfinite(item) for item in point):
            raise ValueError('Invalid point')
        return point
    return list_rows(path, parse)


def boundaries(path):
    text = path.read_text()
    if not re.search(r'\bformat\s+ascii\s*;', text):
        raise ValueError(f'Only ASCII boundary is supported: {path}')
    result = {}
    for match in re.finditer(r'(?m)^\s*([A-Za-z][A-Za-z0-9_]*)\s*\n\s*\{([^{}]*)\}', text):
        name, body = match.groups()
        if 'nFaces' not in body or 'startFace' not in body:
            continue
        row = dict(re.findall(r'\b([A-Za-z][A-Za-z0-9_]*)\s+([^;]+);', body))
        result[name] = row
    return result


def patch_faces(mesh, patch):
    boundary = boundaries(mesh / 'boundary')
    if patch not in boundary:
        raise ValueError(f'Missing patch {patch} in {mesh}')
    row = boundary[patch]
    vertices = points(mesh / 'points')
    start, count = int(row['startFace']), int(row['nFaces'])
    if count <= 0:
        raise ValueError(f'Empty patch {patch}')
    result = []
    def parse(line):
        match = re.fullmatch(r'(\d+)\((\d+(?:\s+\d+)*)\)', line)
        if not match:
            raise ValueError('Malformed face')
        indices = [int(item) for item in match.group(2).split()]
        if len(indices) != int(match.group(1)):
            raise ValueError('Face vertex count mismatch')
        return indices
    with (mesh / 'faces').open() as stream:
        header = []
        for line in stream:
            header.append(line)
            if line.strip() == '}':
                break
        if not any('format' in line and 'ascii' in line for line in header):
            raise ValueError(f'Only ASCII faces supported: {mesh}')
        for line in stream:
            if line.strip().isdigit():
                total = int(line.strip())
                break
        else:
            raise ValueError('No face count')
        if next(stream).strip() != '(' or start + count > total:
            raise ValueError('Invalid face range')
        for index in range(start + count):
            line = next(stream).strip()
            if index >= start:
                result.append(tuple(vertices[i] for i in parse(line)))
    return row, result


def normal(face):
    a, b, c = face[:3]
    u = [b[i] - a[i] for i in range(3)]
    v = [c[i] - a[i] for i in range(3)]
    cross = (u[1]*v[2]-u[2]*v[1], u[2]*v[0]-u[0]*v[2], u[0]*v[1]-u[1]*v[0])
    length = math.sqrt(sum(item*item for item in cross))
    if length < 1e-15:
        raise ValueError('Degenerate interface face')
    return tuple(item/length for item in cross)


def signature(face, tolerance):
    return tuple(sorted(tuple(round(value/tolerance) for value in point) for point in face))


def solid_cell_count(mesh):
    with (mesh / 'owner').open() as stream:
        for line in stream:
            if line.strip().isdigit():
                faces = int(line.strip())
                break
        else:
            raise ValueError(f'No owner list length: {mesh}')
        if next(stream).strip() != '(':
            raise ValueError(f'Malformed owner list: {mesh}')
        highest = -1
        for _ in range(faces):
            row = next(stream).strip()
            if not row.isdigit():
                raise ValueError(f'Invalid owner label: {mesh}')
            highest = max(highest, int(row))
        if next(stream).strip() != ')':
            raise ValueError(f'Unterminated owner list: {mesh}')
    return highest + 1


def volume_check(case, region):
    command = ['checkMesh', '-case', str(case), '-region', region]
    result = subprocess.run(command, capture_output=True, text=True, timeout=120, check=False)
    output = result.stdout + result.stderr
    match = re.search(r'Min volume\s*=\s*([-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?)', output)
    minimum = float(match.group(1)) if match else None
    return {'command': command, 'exit_code': result.returncode,
            'minimum_volume_m3': minimum,
            'mesh_ok': result.returncode == 0 and 'Mesh OK.' in output and
                       minimum is not None and minimum > 0}


def source_surface_coverage(case, source_boundary):
    configuration = json.loads((case / '.prepfoam_configuration.json').read_text())
    expected = [box['name'] for box in configuration['geometry']['boxes']]
    patches = boundaries(source_boundary)
    missing = [name for name in expected if name not in patches]
    empty = [name for name in expected if name in patches and int(patches[name]['nFaces']) == 0]
    return {'expected_bodies': len(expected), 'covered_bodies': len(expected) - len(missing) - len(empty),
            'missing': missing, 'zero_face': empty, 'passed': not missing and not empty}


def audit(case, region, patch, tolerance, thickness=None, layers=None):
    gas = case / 'constant/polyMesh'
    solid = case / 'constant' / region / 'polyMesh'
    gas_row, gas_faces = patch_faces(gas, patch)
    solid_row, solid_faces = patch_faces(solid, patch)
    if gas_row.get('sampleRegion') != region or gas_row.get('samplePatch') != patch:
        raise ValueError(f'Gas mappedWall target mismatch: {patch}')
    if solid_row.get('sampleRegion') != 'region0' or solid_row.get('samplePatch') != patch:
        raise ValueError(f'Solid mappedWall target mismatch: {patch}')
    if gas_row.get('type') != 'mappedWall' or solid_row.get('type') != 'mappedWall':
        raise ValueError(f'Non-mapped interface: {patch}')
    gas_keys = [signature(face, tolerance) for face in gas_faces]
    solid_keys = [signature(face, tolerance) for face in solid_faces]
    gas_count = Counter(gas_keys)
    solid_count = Counter(solid_keys)
    solid_by_key = dict(zip(solid_keys, solid_faces))
    nonunique = sum(count != 1 for count in gas_count.values()) + sum(count != 1 for count in solid_count.values())
    unmatched = sum((gas_count - solid_count).values()) + sum((solid_count - gas_count).values())
    opposed = 0
    minimum_dot = 1.0
    for key, face in zip(gas_keys, gas_faces):
        counterpart = solid_by_key.get(key)
        if counterpart is None:
            continue
        dot = sum(a*b for a, b in zip(normal(face), normal(counterpart)))
        minimum_dot = min(minimum_dot, dot)
        if dot < -0.99:
            opposed += 1
    top_count = None
    top_unmatched = None
    top_nonunique = None
    if thickness is not None:
        group_id = patch.removeprefix(f'region0_to_{region}_')
        top_row, top_faces = patch_faces(solid, group_id + '_top')
        top_count = int(top_row['nFaces'])
        top_keys = Counter(signature(face, tolerance) for face in top_faces)
        top_nonunique = sum(count != 1 for count in top_keys.values())
        expected = []
        for face in solid_faces:
            direction = normal(face)
            translated = tuple(tuple(point[i] - direction[i] * thickness for i in range(3))
                               for point in face)
            expected.append(signature(translated, tolerance))
        top_unmatched = sum((Counter(expected) - top_keys).values()) + sum((top_keys - Counter(expected)).values())
    cells = solid_cell_count(solid)
    cells_expected = len(solid_faces) * layers if layers is not None else None
    return {'region': region, 'patch': patch, 'gas_faces': len(gas_faces),
            'solid_faces': len(solid_faces), 'unmatched_faces': unmatched,
            'nonunique_signatures': nonunique, 'opposed_faces': opposed,
            'minimum_normal_dot': minimum_dot, 'vertex_tolerance_m': tolerance,
            'top_faces': top_count, 'top_pair_unmatched': top_unmatched,
            'top_pair_nonunique': top_nonunique, 'layers_expected': layers,
            'solid_cells': cells, 'solid_cells_expected': cells_expected,
            'passed': (len(gas_faces) == len(solid_faces) == opposed and unmatched == nonunique == 0
                       and (cells_expected is None or cells == cells_expected)
                       and (top_count is None or
                            (top_count == len(solid_faces) and top_unmatched == top_nonunique == 0)))}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--case', type=Path, required=True)
    parser.add_argument('--tolerance', type=float, default=1e-7)
    parser.add_argument('--check-mesh', action='store_true',
                        help='Run ordinary checkMesh for each solid to verify positive cell volumes')
    parser.add_argument('--source-boundary', type=Path,
                        help='Pre-createPatch gas boundary for per-body surface coverage')
    args = parser.parse_args()
    if not 0 < args.tolerance <= 1e-4:
        parser.error('tolerance must be in (0, 1e-4] m')
    case = args.case.resolve(strict=True)
    boundary = boundaries(case / 'constant/polyMesh/boundary')
    manifest_path = case / 'system/fmInterfaceTrial.json'
    manifest = json.loads(manifest_path.read_text()) if manifest_path.is_file() else {}
    interfaces = {row['region']: row for row in manifest.get('region_interfaces', [])}
    results = [audit(case, row['sampleRegion'], name, args.tolerance,
                     interfaces.get(row['sampleRegion'], {}).get('thickness_m'),
                     interfaces.get(row['sampleRegion'], {}).get('layers'))
               for name, row in boundary.items()
               if row.get('type') == 'mappedWall' and row.get('sampleRegion') not in (None, 'region0')]
    if not results:
        parser.error('No mapped gas/solid interfaces')
    if args.check_mesh:
        for row in results:
            row['volume_check'] = volume_check(case, row['region'])
            row['passed'] = row['passed'] and row['volume_check']['mesh_ok']
    coverage = source_surface_coverage(case, args.source_boundary) if args.source_boundary else None
    print(json.dumps({'case': str(case), 'interfaces': results,
                      'body_surface_coverage': coverage if coverage else 'not_checked',
                      'ordinary_solid_check': 'passed' if args.check_mesh else 'not_checked',
                      'strict_3d_determinant': 'not_checked_by_this_audit',
                      'passed': all(row['passed'] for row in results) and
                                (coverage is None or coverage['passed'])}, indent=2))
    if not all(row['passed'] for row in results) or (coverage is not None and not coverage['passed']):
        raise SystemExit(1)


if __name__ == '__main__':
    main()
