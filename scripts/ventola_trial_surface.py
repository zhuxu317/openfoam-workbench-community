"""Read the fixed v2306 Ventola trial's exterior quads and adjacent solid-cell T."""
import math
import re
import stat
import struct


def ventola_surface(case):
    """Keep the native face order. Temperatures are cell-centred kelvin, not patch fields."""
    n_points, n_cells, n_faces, n_internal = 43920, 33234, 110041, 89363
    mesh = 'constant/aluminium/polyMesh'

    def require(ok, what):
        if not ok:
            raise ValueError('Invalid Ventola trial ' + what)

    def read(name, kind, limit):
        location = '10/aluminium' if name == 'T' else mesh
        path = case / location / name
        try:
            require(not case.is_symlink() and path.resolve() == case.resolve() / location / name, name)
            info = path.lstat()
            require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and 0 < info.st_size <= limit, name)
            with path.open('rb') as f:
                data = f.read(limit + 1)
            require(len(data) == info.st_size, name)
        except (OSError, RuntimeError) as exc:
            raise ValueError('Cannot read Ventola trial ' + name) from exc
        header = re.search(rb'\bFoamFile\s*\{([^{}]+)\}\s*(?://[^\n]*\n)?', data[:1800])
        require(header, name)
        for key, expected in [('format', 'binary'), ('class', kind), ('object', name),
                              ('location', '"' + location + '"'), ('arch', '"LSB;label=32;scalar=64"')]:
            matches = re.findall(rb'(?m)^\s*' + key.encode() + rb'\s+([^\n]+?);\s*$', header[1])
            require(matches == [expected.encode()], name + ' ' + key)
        return memoryview(data)[header.end():]

    def block(data, count, components, code):
        start = re.match(rb'\s*(\d{1,7})\s*\(', data)
        require(start and int(start[1]) == count, 'list length')
        fmt = '<' + str(count * components) + code
        end = start.end() + struct.calcsize(fmt)
        require(data[end:end+1] == b')', 'binary list')
        return struct.unpack_from(fmt, data, start.end()), data[end+1:]

    def complete(data):
        require(re.fullmatch(rb'\s*(?:// \*+ //\s*)?', data), 'trailing bytes')

    def labels(name, count):
        items, tail = block(read(name, 'labelList', 450000), count, 1, 'i')
        complete(tail)
        require(min(items) >= 0 and max(items) < n_cells, name)
        return items

    patches = read('boundary', 'polyBoundaryMesh', 8192)
    start = re.match(rb'\s*4\s*\(', patches)
    require(start, 'boundary count')
    patches = patches[start.end():]
    first = n_internal
    for name, count in [('walls', 1560), ('heat_source', 185), ('insulated_base', 2744), ('aluminium_to_air', 16189)]:
        row = re.match(rb'\s*' + name.encode() + rb'\s*\{([^{}]+)\}', patches)
        require(row and re.findall(rb'\bnFaces\s+(\d+);', row[1]) == [str(count).encode()]
                and re.findall(rb'\bstartFace\s+(\d+);', row[1]) == [str(first).encode()], 'boundary ' + name)
        first += count
        patches = patches[row.end():]
    close = re.match(rb'\s*\)', patches)
    require(close and first == n_faces, 'boundary coverage')
    complete(patches[close.end():])

    field = read('T', 'volScalarField', 1100000)
    prefix = re.match(rb'\s*dimensions\s+\[0 0 0 1 0 0 0\];\s*internalField\s+nonuniform\s+List<scalar>\s+', field)
    require(prefix, 'T dimensions or internal field')
    temperatures, tail = block(field[prefix.end():], n_cells, 1, 'd')
    require(re.match(rb';\s*boundaryField\s*\{', tail) and re.search(rb'\}\s*// \*+ //\s*$', tail), 'T field ending')
    require(all(math.isfinite(t) and t > 0 for t in temperatures), 'temperature')

    coords, tail = block(read('points', 'vectorField', 1060000), n_points, 3, 'd')
    complete(tail)
    require(all(math.isfinite(c) for c in coords), 'coordinates')
    for i, (low, high) in enumerate([(0, .0572), (-.0207, .0207), (-.0084, .0218)]):
        axis = coords[i::3]
        require(abs(min(axis) - low) < 1e-10 and abs(max(axis) - high) < 1e-10, 'geometry bounds')

    owners = labels('owner', n_faces)
    neighbours = labels('neighbour', n_internal)
    require(all(owner < other for owner, other in zip(owners, neighbours)), 'cell addressing')
    offsets, indices = block(read('faces', 'faceCompactList', 2210000), n_faces + 1, 1, 'i')
    require(all(offset == i * 4 for i, offset in enumerate(offsets)), 'quadrilateral offsets')
    vertices, tail = block(indices, n_faces * 4, 1, 'i')
    complete(tail)
    require(min(vertices) >= 0 and max(vertices) < n_points, 'point index')

    points, faces, values, used = [], [], [], {}
    for face in range(n_internal, n_faces):
        quad = []
        for vertex in vertices[offsets[face]:offsets[face + 1]]:
            if vertex not in used:
                used[vertex] = len(points)
                points.append(list(coords[3*vertex:3*vertex+3]))
            quad.append(used[vertex])
        require(len(set(quad)) == 4, 'repeated vertex')
        faces.append(quad)
        values.append(temperatures[owners[face]])
    require(len(points) == len(set(map(tuple, points))) == 20680, 'surface point count')
    require(len(set(tuple(sorted(f)) for f in faces)) == 20678, 'surface face count')
    return {'kind': 'ventola', 'points': points, 'faces': faces, 'values': values}
