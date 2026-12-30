"""Headless FreeCAD builder for the fixed car-aero-tutorial geometry.

The four wheels intentionally overlap the body and touch z=0. These five
closed solids are a CAD reference, not a prepared CFD fluid volume.
"""
import argparse
import math
import os
from pathlib import Path
import struct
import sys
import tempfile


def parameters(args):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--length', type=float, required=True, help='Body length in metres')
    parser.add_argument('--height', type=float, required=True, help='Cabin height in metres')
    values = parser.parse_args(args)
    if not 4.2 <= values.length <= 5.2 or not .35 <= values.height <= .95:
        parser.error('Use a body length of 4.2–5.2 m and cabin height of 0.35–0.95 m.')
    return values.length * 1000, values.height * 1000


def require(ok, message):
    if not ok:
        raise ValueError(message)


def parts(app, part, length, height):
    vector = app.Vector

    def rounded_box(x, y, z, dx, dy, dz, radius):
        box = part.makeBox(dx, dy, dz, vector(x, y, z))
        vertical = [edge for edge in box.Edges if edge.BoundBox.ZLength > .99 * dz]
        require(len(vertical) == 4, 'Review vertical fillet edges.')
        return box.makeFillet(radius, vertical)

    base = rounded_box(-length/2, -900, 200, length, 1800, 600, 200)
    hood = part.makeBox(1200, 1650, 250, vector(-1850, -825, 695))
    cabin = rounded_box(-750, -750, 800, 2100, 1500, height, 180)
    fused = base.fuse([hood, cabin]).removeSplitter()
    require(len(fused.Solids) == 1, 'Expected one continuous car body.')
    body = fused.Solids[0]
    result = {'car_body': body}
    for axle, x in enumerate((-1350, 1350)):
        for side, y in enumerate((-850, 850)):
            wheel = part.makeCylinder(320, 220, vector(x, y+110, 320), vector(0, -1, 0))
            require(0 < body.common(wheel).Volume < wheel.Volume, 'Unexpected wheel-to-body contact.')
            result[f'wheel_{axle}_{side}'] = wheel
    return result


def verify(solids, length, height):
    limits = [(-length/2, -900, 200, length/2, 900, 800+height)]
    limits.extend((x-320, y-110, 0, x+320, y+110, 640)
                  for x in (-1350, 1350) for y in (-850, 850))
    require(len(solids) == len(limits), 'Expected one body and four wheels.')
    for shape, expected in zip(solids, limits):
        require(shape.ShapeType == 'Solid' and shape.isValid() and shape.isClosed() and len(shape.Shells) == 1
                and math.isfinite(shape.Volume) and shape.Volume > 0, 'Expected closed, valid car solids.')
        box = shape.BoundBox
        bounds = (box.XMin, box.YMin, box.ZMin, box.XMax, box.YMax, box.ZMax)
        require(all(abs(a-b) < .001 for a, b in zip(bounds, expected)), 'Unexpected car dimensions.')


def preview(shapes, mesh_part):
    blob = bytearray(b'Workbench car preview, metres, five overlapping solids'.ljust(84, b'\0'))
    count = 0
    for shape in shapes:
        mesh = mesh_part.meshFromShape(Shape=shape, LinearDeflection=.1, AngularDeflection=.1, Relative=False)
        require(mesh.isSolid() and math.isclose(mesh.Volume, shape.Volume, rel_tol=.001),
                'Car tessellation is open or outside tolerance.')
        vertices, triangles = mesh.Topology
        for i, j, k in triangles:
            a, b, c = vertices[i], vertices[j], vertices[k]
            normal = (b-a).cross(c-a)
            require(normal.Length > 0, 'Degenerate triangle in car preview.')
            normal.normalize()
            xyz = [coord * .001 if abs(coord) > 1e-8 else 0. for point in (a, b, c) for coord in point]
            require(all(math.isfinite(n) for n in xyz), 'Invalid car coordinates.')
            blob.extend(struct.pack('<12fH', *normal, *xyz, 0))
            count += 1
    require(0 < count <= 100000, 'Unexpected preview triangle count.')
    struct.pack_into('<I', blob, 80, count)
    return blob


def build(length, height):
    resources = Path('/Applications/FreeCAD.app/Contents/Resources')
    require(sys.flags.isolated and Path(sys.executable).resolve() == (resources/'bin/python').resolve(),
            'Use the bundled FreeCAD Python with -I.')
    require(not any(Path.cwd().iterdir()), 'Use a fresh, empty working directory.')
    home = Path(os.environ['HOME'])
    tmp = Path(os.environ['TMPDIR'])
    require(all(path.is_absolute() and path.is_dir() and not path.samefile(Path.cwd()) for path in (home, tmp)),
            'Use temporary HOME and TMPDIR outside the output directory.')
    os.environ['FREECAD_USER_HOME'] = str(home)
    sys.path.insert(0, str(resources / 'lib'))
    import FreeCAD as app
    import Import
    import MeshPart
    import Part

    require(not app.GuiUp, 'Headless mode required.')
    solids = parts(app, Part, length, height)
    verify(list(solids.values()), length, height)
    with tempfile.TemporaryDirectory(dir=tmp) as staging:
        step = Path(staging) / 'car.step'
        document = app.newDocument('TeachingCar')
        try:
            for name, shape in solids.items():
                feature = document.addObject('Part::Feature', name)
                feature.Label = name
                feature.Shape = shape
            document.recompute()
            Import.export(document.Objects, str(step))
        finally:
            app.closeDocument(document.Name)
        data = step.read_bytes()
        require(b'SI_UNIT(.MILLI.,.METRE.)' in data and all(f"PRODUCT('{key}',".encode() in data for key in solids),
                'Unexpected STEP units or missing components.')
        restored = Part.read(str(step))
        verify(restored.Solids, length, height)
        for before, after in zip(solids.values(), restored.Solids):
            require(math.isclose(before.Volume, after.Volume, rel_tol=1e-8), 'STEP volume changed.')
        stl = preview(restored.Solids, MeshPart)
    for name, content in [('car.stl', stl), ('car.step', data)]:
        with open(name, 'xb') as output:
            output.write(content)


if __name__ == '__main__':
    build(*parameters(sys.argv[1:]))
