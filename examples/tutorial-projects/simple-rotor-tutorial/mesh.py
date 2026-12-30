"""Print the four-blade tutorial blockMeshDict for reproducible generation."""
from math import cos, radians, sin


def xyz(radius, degrees, z):
    a = radians(degrees)
    return f'({radius*cos(a):.12f} {radius*sin(a):.12f} {z})'


def ids(vertices):
    return '(' + ' '.join(map(str, vertices)) + ')'


def mesh():
    points, arcs, blocks = [], [], []
    faces = {name: [] for name in ('impeller', 'vessel', 'rotorAMI', 'statorAMI', 'frontAndBack')}
    # At 35 mm the separate, nonconforming rings communicate only via the AMI.
    for rotating, sectors, azimuth, radii, counts in [
        (True, 24, 7, [8, 28, 35], [20, 7]),
        (False, 16, 10, [35, 50], [15]),
    ]:
        step = 360 / sectors
        # Centre a blade on +X and put tank vertices at the four compass points.
        offset = -0.5 if rotating else 0
        base = len(points)

        def vertex(r, s, z):
            return base + (z * len(radii) + r) * sectors + s % sectors

        for z in (-0.5, 0.5):
            for radius in radii:
                for s in range(sectors):
                    points.append(xyz(radius, (s + offset) * step, z))
        for r, radius in enumerate(radii):
            for s in range(sectors):
                if rotating and r == 0 and s % 6 == 0:
                    continue
                for z in (0, 1):
                    midpoint = xyz(radius, (s + offset + 0.5) * step, z - 0.5)
                    arcs.append(f'arc {vertex(r,s,z)} {vertex(r,s+1,z)} {midpoint}')
        for r, radial in enumerate(counts):
            for s in range(sectors):
                if rotating and r == 0 and s % 6 == 0:
                    continue  # Solid paddle sector. Adjacent fluid blocks provide all wall faces.
                v = [vertex(i, j, z) for z in (0, 1)
                     for i, j in ((r, s), (r+1, s), (r+1, s+1), (r, s+1))]
                zone = ' rotor' if rotating else ''
                blocks.append(f'hex {ids(v)}{zone} ({radial} {azimuth} 1) simpleGrading (1 1 1)')

                def face(name, *corners):
                    faces[name].append(ids(v[k] for k in corners))

                face('frontAndBack', 0, 3, 2, 1)
                face('frontAndBack', 4, 5, 6, 7)
                if rotating:
                    if r == 0 or s % 6 == 0:
                        face('impeller', 0, 4, 7, 3)
                    if r == 0:
                        if s % 6 == 1:
                            face('impeller', 0, 1, 5, 4)
                        if s % 6 == 5:
                            face('impeller', 3, 7, 6, 2)
                    else:
                        face('rotorAMI', 1, 2, 6, 5)
                else:
                    face('statorAMI', 0, 4, 7, 3)
                    face('vessel', 1, 2, 6, 5)

    def section(name, rows):
        return [name, '(', *('    ' + row for row in rows), ');', '']

    boundary = []
    for name, rows in faces.items():
        kind = 'empty' if name == 'frontAndBack' else ('cyclicAMI' if name.endswith('AMI') else 'wall')
        boundary.extend([name, '{', f'    type {kind};'])
        if kind == 'cyclicAMI':
            other = 'statorAMI' if name == 'rotorAMI' else 'rotorAMI'
            boundary.extend([f'    neighbourPatch {other};', '    transform noOrdering;'])
        boundary.extend(['    faces', '    (', *('        ' + row for row in rows), '    );', '}'])
    return '\n'.join(['FoamFile', '{', '    version 2.0;', '    format ascii;',
                      '    class dictionary;', '    object blockMeshDict;', '}', '',
                      'scale 0.001;', '', *section('vertices', points), *section('blocks', blocks),
                      *section('edges', arcs), *section('boundary', boundary)])


if __name__ == '__main__':
    print(mesh(), end='')
