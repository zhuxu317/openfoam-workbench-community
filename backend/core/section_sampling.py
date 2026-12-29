"""Read a saved plane over a bounded static Cartesian OpenFOAM mesh, without a subprocess."""
from __future__ import annotations

import math
from pathlib import Path
import re

from core.case_documents import document_path

# Small ASCII cases only. The OpenFOAM dictionary remains available for other meshes.
MAX_BYTES = 2_000_000
MAX_CELLS = 12_000


def velocity_dictionary(location) -> str:
    """OpenCFD v2206 postProcess -dict input. Only validated numeric vectors enter the text."""
    def vector(values):
        return '(' + ' '.join(str(x) if x else '0' for x in values) + ')'

    return f"""FoamFile
{{
    version 2.0;
    format ascii;
    class dictionary;
    object sectionU;
}}
functions
{{
    sectionU
    {{
        type surfaceFieldValue;
        libs (fieldFunctionObjects);
        log true;
        writeControl timeStep;
        writeInterval 1;
        writePrecision 15;
        regionType sampledSurface;
        name sectionU;
        sampledSurfaceDict
        {{
            type plane;
            planeType pointAndNormal;
            pointAndNormalDict
            {{
                point {vector(location.origin)};
                normal {vector(location.normal)};
            }}
            interpolate false;
            triangulate false;
        }}
        operation areaAverage;
        writeArea true;
        writeFields false;
        fields (U);
    }}
}}
"""


def _require(condition):
    if not condition:
        raise ValueError('unsupported Cartesian mesh or field')


def _payload(path: Path, kind: str) -> str:
    with path.open('rb') as stream:
        raw = stream.read(MAX_BYTES + 1)
    _require(len(raw) <= MAX_BYTES)
    text = re.sub(r'/\*.*?\*/|//[^\n]*', '', raw.decode('ascii'), flags=re.S)
    header = re.match(r'\s*FoamFile\s*\{([^{}]*)\}', text)
    _require(header and re.search(r'\bformat\s+ascii\s*;', header[1]))
    _require(re.search(r'\bclass\s+' + kind + r'\s*;', header[1]))
    _require(re.search(r'\bobject\s+' + path.name + r'\s*;', header[1]))
    return text[header.end():].strip()


def _list(text, limit):
    block = re.fullmatch(r'(\d+)\s*\((.*)\)\s*;?', text, re.S)
    _require(block and int(block[1]) <= limit)
    return int(block[1]), block[2].strip()


def _vectors(text, limit):
    count, body = _list(text, limit)
    _require(body.count('(') == count and body.count(')') == count)
    values = []
    pos = 0
    for match in re.finditer(r'\(([^()]*)\)', body):
        _require(not body[pos:match.start()].strip())
        parts = match[1].split()
        _require(len(parts) == 3)
        row = tuple(float(part) for part in parts)
        _require(all(math.isfinite(x) for x in row))
        values.append(row)
        pos = match.end()
    _require(count == len(values) and not body[pos:].strip())
    return values


def _labels(path):
    count, body = _list(_payload(path, 'labelList'), MAX_CELLS * 6)
    labels = [int(token) for token in body.split()]
    _require(len(labels) == count and all(0 <= n < MAX_CELLS for n in labels))
    return labels


def _boxes(paths):
    points = _vectors(_payload(paths['points'], 'vectorField'), MAX_CELLS * 8)
    owner, neighbour = _labels(paths['owner']), _labels(paths['neighbour'])
    n_faces, body = _list(_payload(paths['faces'], 'faceList'), MAX_CELLS * 6)
    _require(0 < n_faces == len(owner) and len(neighbour) <= n_faces)
    n_cells = 1 + max(max(owner), max(neighbour, default=-1))
    _require(n_faces + len(neighbour) == 6 * n_cells)
    cells = [[] for _ in range(n_cells)]
    pos = 0
    for i, face in enumerate(re.finditer(r'4\s*\(([^()]*)\)', body)):
        _require(i < n_faces and not body[pos:face.start()].strip())
        ids = [int(v) for v in face[1].split()]
        _require(len(set(ids)) == len(ids) == 4 and all(0 <= v < len(points) for v in ids))
        coords = frozenset(points[v] for v in ids)
        _require(len(coords) == 4)
        cells[owner[i]].append(coords)
        if i < len(neighbour):
            cells[neighbour[i]].append(coords)
        pos = face.end()
    _require(not body[pos:].strip())
    for faces in cells:
        _require(len(faces) == len(set(faces)) == 6)
        corners = set().union(*faces)
        axes = [sorted(set(a)) for a in zip(*corners)]
        _require(len(corners) == 8 and all(len(a) == 2 for a in axes))
        _require(all(any(len(set(a)) == 1 for a in zip(*face)) for face in faces))
        yield axes


def _velocities(path, count):
    text = _payload(path, 'volVectorField')
    dimensions = re.match(r'dimensions\s*\[([^]]*)\]\s*;\s*internalField\s+', text)
    _require(dimensions and dimensions[1].split() == '0 1 -1 0 0 0 0'.split())
    field, separator, _ = text[dimensions.end():].partition(';')
    _require(separator)
    if field.startswith('uniform '):
        return _vectors('1(' + field[7:] + ')', 1) * count
    declaration = re.match(r'nonuniform\s+List<vector>\s*', field)
    _require(declaration)
    values = _vectors(field[declaration.end():].strip(), count)
    _require(len(values) == count)
    return values


def _metadata(paths):
    return [(s.st_ino, s.st_size, s.st_mtime_ns) for s in (p.stat() for p in paths.values())]


def observe(root, location):
    """Sample cell-centred U on axis-normal planes. An exact interface uses the low side."""
    axes = [i for i, n in enumerate(location.normal) if n]
    if len(axes) != 1:
        return {'reason': 'axisOnly'}
    axis = axes[0]
    region = location.region
    if region and not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*', region):
        return {'reason': 'unsupportedRegion'}
    scope = region + '/' if region else ''
    try:
        times = []
        for i, item in enumerate(root.iterdir()):
            if i >= 512:
                return {'reason': 'unsupportedMesh'}
            if not re.fullmatch(r'[+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?', item.name):
                continue
            if item.is_symlink() or not item.is_dir():
                continue
            time = float(item.name)
            if not math.isfinite(time) or document_path(root, f'{item.name}/{scope}polyMesh').exists():
                return {'reason': 'unsupportedMesh'}
            if time > 0:
                times.append((time, item.name))
        if not times:
            return {'reason': 'noVelocity'}
        time, name = max(times)
        field = f'{name}/{scope}U'
        velocity = document_path(root, field)
        if not velocity.is_file() or sum(t == time for t, _ in times) != 1:
            return {'reason': 'noVelocity'}
        paths = {part: document_path(root, f'constant/{scope}polyMesh/{part}')
                 for part in ('points', 'faces', 'owner', 'neighbour')}
        if not all(path.is_file() for path in paths.values()):
            return {'reason': 'unsupportedMesh'}
        paths['U'] = velocity
        before = _metadata(paths)
        boxes = list(_boxes(paths))
        values = _velocities(velocity, len(boxes))
        if before != _metadata(paths):
            return {'reason': 'sourceChanged'}
        x = location.origin[axis]
        if not min(box[axis][0] for box in boxes) < x < max(box[axis][1] for box in boxes):
            return {'reason': 'outsideSection'}
        cells = [(math.prod(hi-lo for i, (lo, hi) in enumerate(box) if i != axis), u)
                 for box, u in zip(boxes, values) if box[axis][0] < x <= box[axis][1]]
        if not cells:
            return {'reason': 'outsideSection'}
        area = math.fsum(a for a, _ in cells)
        _require(area > 0 and math.isfinite(area))
        mean = [math.fsum(a*u[i] for a, u in cells) / area for i in range(3)]
        normal_speed = mean[axis] * math.copysign(1, location.normal[axis])
        flow = 60000 * area * normal_speed
        _require(all(math.isfinite(n) for n in [*mean, flow]))
        return {'sample': {'field': field, 'time': name, 'area_m2': area, 'cells': len(cells),
                           'mean_u_m_s': mean, 'normal_u_m_s': normal_speed, 'flow_l_min': flow,
                           'method': 'areaAverage(U) · Cartesian cell values · lower coordinate at ties'}}
    except (OSError, ValueError, OverflowError):
        return {'reason': 'unsupportedMesh'}
