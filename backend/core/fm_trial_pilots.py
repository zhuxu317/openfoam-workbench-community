"""Select four distinct floor inlet faces inside a resolved central flue."""

from __future__ import annotations

import math
from pathlib import Path
import re

from .fm_box_mesh import _header, _point


def _mesh_list(path: Path, parse):
    with path.open() as stream:
        for line in stream:
            if line.strip() == '}':
                break
        for line in stream:
            if line.strip().isdigit():
                count = int(line.strip())
                break
        else:
            raise ValueError(f'missing list count: {path}')
        if next(stream).strip() != '(':
            raise ValueError(f'malformed mesh list: {path}')
        return [parse(next(stream).strip()) for _ in range(count)]


def _faces(case: Path):
    mesh = case / 'constant/polyMesh'
    points = _mesh_list(mesh / 'points', lambda row: tuple(float(n) for n in row.strip('()').split()))
    faces = _mesh_list(mesh / 'faces', lambda row: tuple(int(n) for n in re.fullmatch(r'\d+\(([^)]*)\)', row).group(1).split()))
    text = (mesh / 'boundary').read_text()
    floor = re.search(r'\bfloor\s*\{([^}]+)\}', text)
    if not floor:
        raise ValueError('gas mesh has no floor patch')
    start = int(re.search(r'\bstartFace\s+(\d+);', floor.group(1)).group(1))
    count = int(re.search(r'\bnFaces\s+(\d+);', floor.group(1)).group(1))
    result = []
    for index in range(start, start + count):
        vertices = [points[p] for p in faces[index]]
        centre = tuple(sum(v[i] for v in vertices) / len(vertices) for i in range(3))
        area = 0.0
        for i in range(1, len(vertices) - 1):
            a = [vertices[i][j] - vertices[0][j] for j in range(3)]
            b = [vertices[i + 1][j] - vertices[0][j] for j in range(3)]
            cross = (a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0])
            area += math.sqrt(sum(item*item for item in cross)) * 0.5
        result.append((index, centre, area))
    return result


def plan_pilot_patches(case: Path, config, *, flue_half_width_m=0.075):
    if len(config.ignitors) != 4:
        raise ValueError('this bounded trial requires exactly four saved ignitors')
    floor_faces = _faces(case)
    chosen = set()
    entries = []
    evidence = []
    for ignitor in config.ignitors:
        parameter = ignitor.parameters.get('position')
        if parameter is None or parameter.value is None or parameter.unit != 'm':
            raise ValueError(f'{ignitor.name} lacks a metric draft position')
        requested = parameter.value
        candidates = [row for row in floor_faces if row[0] not in chosen
                      and abs(row[1][0]) < 0.5
                      and 0 < abs(row[1][1]) < flue_half_width_m
                      and row[1][0] * requested[0] > 0
                      and row[1][1] * requested[1] > 0]
        if not candidates:
            raise ValueError(f'{ignitor.name} has no distinct central-flue floor face')
        face_id, centre, area = min(candidates, key=lambda row: sum(
            (row[1][i] - requested[i]) ** 2 for i in range(3)))
        chosen.add(face_id)
        name = f'{ignitor.name}_Inlet'
        entries.append((name, face_id))
        evidence.append({'name': ignitor.name, 'patch': name, 'face_id': face_id,
                         'saved_draft_position_m': requested,
                         'actual_face_center_m': centre,
                         'actual_face_area_m2': area,
                         'distance_from_draft_m': math.dist(centre, requested),
                         'position_status': 'explicit_startup_trial_assumption'})
    topo = _header('topoSetDict') + '\nactions\n(\n' + ''.join(
        f'    {{\n        name {name};\n        type faceSet;\n        action new;\n'
        f'        source labelToFace;\n        value ({face_id});\n    }}\n'
        for name, face_id in entries) + ');\n'
    patches = _header('createPatchDict') + '\npointSync false;\n\npatches\n(\n' + ''.join(
        f'    {{\n        name {name};\n        patchInfo {{ type patch; }}\n'
        f'        constructFrom set;\n        set {name};\n    }}\n'
        for name, _ in entries) + ');\n'
    return {'system/topoSetDict.pilots': topo, 'system/createPatchDict.pilots': patches}, evidence
