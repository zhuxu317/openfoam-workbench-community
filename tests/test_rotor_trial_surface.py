"""Synthetic one-layer input with the exact sizes and order of the reviewed format."""
import json
import math
from pathlib import Path
import tempfile
import unittest

from scripts.rotor_trial_surface import rotor_surface


def _write(root, name, kind, content):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    header = f'FoamFile\n{{\n format ascii;\n class {kind};\n location "{Path(name).parent}";\n object {path.name};\n}}\n'
    path.write_text(header + content + '\n')


def _rows(entries):
    return str(len(entries)) + '\n(\n' + '\n'.join(entries) + '\n)'


def _fixture(root):
    xy, quads = [], []
    for angles, rings, radius, thickness in [(256, 16, .008, .027), (152, 15, .035, .015)]:
        base = len(xy)
        for j in range(rings + 1):
            r = radius + j * thickness / rings
            for s in range(angles):
                theta = s * math.tau / angles
                xy.append((r * math.cos(theta), r * math.sin(theta)))
                if j < rings:
                    row = base + j * angles
                    i, k = row + s, row + (s + 1) % angles
                    quads.append((i, i + angles, k + angles, k))
    points = [f'({x:.10f} {y:.10f} {z})' for z in (-.0005, .0005) for x, y in xy]
    _write(root, '0.05/polyMesh/points', 'vectorField', _rows(points))
    _write(root, '0.05/uniform/time', 'dictionary', 'value 0.0499999999999998085;\nname "0.05";\nindex 250;')
    _write(root, '0.05/U', 'volVectorField',
           'dimensions [0 1 -1 0 0 0 0];\ninternalField nonuniform List<vector>\n'
           + _rows(['(3 4 0)'] + ['(0 0 0)'] * 6374 + ['(1 2 2)']) + '\n;')
    folder = 'constant/polyMesh/'
    _write(root, folder + 'boundary', 'polyBoundaryMesh',
           '5\n(\nfrontAndBack { type empty; nFaces 12752; startFace 13160; }\n)')
    # Interior and side faces are not drawn. Top and bottom use reversed owner IDs.
    faces = ['4(0 1 6785 6784)'] * 13160
    faces.extend('4(' + ' '.join(map(str, reversed(q))) + ')' for q in quads)
    faces.extend('4(' + ' '.join(str(i + len(xy)) for i in q) + ')' for q in quads)
    _write(root, folder + 'faces', 'faceList', _rows(faces))
    owners = ['0'] * 13160 + [str(i) for i in reversed(range(6376))] * 2
    _write(root, folder + 'owner', 'labelList', _rows(owners))


class RotorTrialSurfaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.case = Path(tmp.name)
        _fixture(cls.case)

    def test_true_top_order_and_owner_mapping(self):
        data = rotor_surface(self.case)
        self.assertEqual('rotor', data['kind'])
        self.assertEqual(6784, len(data['points']))
        self.assertTrue(all(p[2] == .0005 for p in data['points']))
        self.assertEqual(6376, len(data['faces']))
        self.assertEqual([0, 256, 257, 1], data['faces'][0])
        self.assertEqual([3.] + [0.] * 6374 + [5.], data['values'])
        self.assertLess(len(json.dumps(data, separators=(',', ':'), allow_nan=False)), 3_900_000)

    def test_invalid_time_units_numbers_mesh_and_topology_fail(self):
        for name, old, new in [
            ('0.05/uniform/time', 'index 250', 'index 249'),
            ('0.05/U', 'location "0.05"', 'location "0"'),
            ('0.05/U', '0 1 -1 0', '0 2 -2 0'),
            ('0.05/U', '(3 4 0)', '(nan 4 0)'),
            ('0.05/polyMesh/points', '-0.0005)', '-0.002)'),
            ('constant/polyMesh/boundary', 'nFaces 12752', 'nFaces 12750'),
            ('constant/polyMesh/owner', '\n25912\n', '\n25913\n'),
            ('constant/polyMesh/owner', '\n6375\n', '\n6374\n'),
            ('constant/polyMesh/faces', '4(0 1 6785 6784)', '4(0 1 99999 6784)'),
        ]:
            with self.subTest(name=name, old=old):
                path = self.case / name
                original = path.read_text()
                try:
                    path.write_text(original.replace(old, new, 1))
                    with self.assertRaises(ValueError):
                        rotor_surface(self.case)
                finally:
                    path.write_text(original)

    def test_missing_or_linked_moving_points_are_never_replaced_with_static_points(self):
        path = self.case / '0.05/polyMesh/points'
        saved = self.case / 'constant/polyMesh/points'
        path.rename(saved)
        try:
            with self.assertRaises(ValueError):
                rotor_surface(self.case)
            path.symlink_to(saved)
            with self.assertRaises(ValueError):
                rotor_surface(self.case)
        finally:
            path.unlink(missing_ok=True)
            saved.rename(path)
