"""Extract the final top plane of the reviewed one-cell-thick rotor trial."""
import math
import re
from pathlib import Path


def rotor_surface(case: Path) -> dict:
    cells, vertices, faces, start = 6376, 13568, 25912, 13160

    def require(condition):
        if not condition:
            raise ValueError('Invalid or incomplete 0.05 s rotor surface evidence.')

    def read(name, foam_class):
        path = case
        try:
            require(not case.is_symlink())
            for part in Path(name).parts:
                path = path / part
                require(not path.is_symlink())
            require(path.is_file() and path.stat().st_nlink == 1)
            with path.open('rb') as stream:
                data = stream.read(2_000_001)
            require(len(data) <= 2_000_000)
            text = data.decode('ascii')
        except OSError as exc:
            raise ValueError('Missing rotor surface evidence.') from exc
        header = re.search(r'(?m)^FoamFile\s*\{([^{}]+)\}', text)
        require(header)
        location, obj = name.rsplit('/', 1)
        for key, value in [('format', 'ascii'), ('class', foam_class), ('object', obj), ('location', f'"{location}"')]:
            require(re.findall(r'(?m)^\s*' + key + r'\s+([^;\n]+);', header[1]) == [value])
        return text[header.end():]

    def rows(text, count):
        match = re.search(r'(?m)^(\d+)\n\(\n([^;]+?)\n\)$', text)
        require(match and int(match[1]) == count)
        entries = match[2].splitlines()
        require(len(entries) == count)
        return entries

    def vector(entry):
        require(entry.startswith('(') and entry.endswith(')'))
        v = list(map(float, entry[1:-1].split()))
        require(len(v) == 3 and all(map(math.isfinite, v)))
        return v

    time_text = read('0.05/uniform/time', 'dictionary')
    require(re.search(r'(?m)^index\s+250;', time_text) and re.search(r'(?m)^name\s+"0\.05";', time_text))
    recorded = re.search(r'(?m)^value\s+(\S+);', time_text)
    require(recorded and math.isclose(float(recorded[1]), .05, abs_tol=1e-13))
    u = read('0.05/U', 'volVectorField')
    require(re.search(r'(?m)^dimensions\s+\[0 1 -1 0 0 0 0\];\s+internalField\s+nonuniform List<vector>\s+6376\n\(', u))
    speeds = [math.hypot(*vector(line)) for line in rows(u, cells)]
    require(all(map(math.isfinite, speeds)))

    coords = [vector(line) for line in rows(read('0.05/polyMesh/points', 'vectorField'), vertices)]
    require(all(abs(z) == .0005 and .00799999 < math.hypot(x, y) < .05000001 for x, y, z in coords))
    # Keep independent AMI vertices even where points on its two sides coincide.
    upper = [i for i, point in enumerate(coords) if point[2] > 0]
    require(len(upper) == vertices // 2)
    index = {original: compact for compact, original in enumerate(upper)}

    mesh = 'constant/polyMesh/'
    boundary = read(mesh + 'boundary', 'polyBoundaryMesh')
    patch = re.search(r'\bfrontAndBack\s*\{([^{}]+)\}', boundary)
    require(patch and re.search(r'\btype\s+empty;', patch[1])
            and re.search(r'\bnFaces\s+12752;', patch[1]) and re.search(r'\bstartFace\s+13160;', patch[1]))
    owners = list(map(int, rows(read(mesh + 'owner', 'labelList'), faces)))
    require(min(owners) >= 0 and max(owners) < cells)
    top, bottom, polygons, values = {}, {}, [], []
    for i, entry in enumerate(rows(read(mesh + 'faces', 'faceList'), faces)):
        require(entry.startswith('4(') and entry.endswith(')'))
        face = list(map(int, entry[2:-1].split()))
        require(len(face) == len(set(face)) == 4 and min(face) >= 0 and max(face) < vertices)
        if i < start:
            continue
        points = [coords[j] for j in face]
        z = points[0][2]
        require(all(p[2] == z for p in points))
        area = sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(points, points[1:] + points[:1]))
        require(area * z > 0)
        owner = owners[i]
        plane = top if z > 0 else bottom
        require(owner not in plane)
        plane[owner] = sorted(p[:2] for p in points)
        if z > 0:
            polygons.append([index[j] for j in face])
            values.append(speeds[owner])
    require(len(top) == cells and top == bottom)
    require(len({j for face in polygons for j in face}) == len(upper))
    return dict(kind='rotor', points=[coords[i] for i in upper], faces=polygons, values=values)
