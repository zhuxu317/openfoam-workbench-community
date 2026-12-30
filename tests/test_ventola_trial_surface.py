"""Binary Ventola fixture exercises the trial reader without starting OpenFOAM."""
import json
from pathlib import Path
import struct
import tempfile
import unittest

from scripts.ventola_trial_surface import ventola_surface


def header(name, kind):
    location = '10/aluminium' if name == 'T' else 'constant/aluminium/polyMesh'
    return f'''FoamFile
{{
    version 2.0;
    format binary;
    arch "LSB;label=32;scalar=64";
    class {kind};
    location "{location}";
    object {name};
}}
// * * * //
'''.encode()


def binary(count, fmt, rows):
    pack = struct.Struct('<' + fmt).pack
    return f'{count}\n('.encode() + b''.join(pack(*r) for r in rows) + b')'


def fixtures():
    end = b'\n\n// ******** //\n'
    points = ((i * .0572 / 43919, .0207 if i % 2 else -.0207, .0218 if i % 3 else -.0084)
              for i in range(43920))
    patches = [('walls', 1560, 89363), ('heat_source', 185, 90923), ('insulated_base', 2744, 91108),
               ('aluminium_to_air', 16189, 93852)]
    boundary = ''.join(f'{key} {{ nFaces {count}; startFace {start}; }}\n' for key, count, start in patches)
    faces = [(0, 1, 2, 3)] * 89363 + [tuple((i + j) % 20680 for j in (3, 0, 1, 2)) for i in range(20678)]
    return {
        'boundary': header('boundary', 'polyBoundaryMesh') + b'4\n(' + boundary.encode() + b')' + end,
        'owner': header('owner', 'labelList') + binary(110041, 'i', [(0,)] * 89363 +
                                                      [(33233-i,) for i in range(20678)]) + end,
        'neighbour': header('neighbour', 'labelList') + binary(89363, 'i', [(1,)] * 89363) + end,
        'points': header('points', 'vectorField') + binary(43920, 'ddd', points) + end,
        'faces': (header('faces', 'faceCompactList') + binary(110042, 'i', ((i * 4,) for i in range(110042)))
                  + b'\n' + binary(440164, '4i', faces) + end),
        'T': (header('T', 'volScalarField') + b'dimensions [0 0 0 1 0 0 0];\ninternalField nonuniform List<scalar> \n'
              + binary(33234, 'd', ((300 + i / 1000,) for i in range(33234)))
              + b';\nboundaryField\n{\n walls { value uniform 799; }\n}\n' + end),
    }


class VentolaSurfaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.inputs = fixtures()

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.mesh = self.root / 'constant/aluminium/polyMesh'
        self.field = self.root / '10/aluminium/T'
        self.mesh.mkdir(parents=True)
        self.field.parent.mkdir(parents=True)
        for name, data in self.inputs.items():
            (self.field if name == 'T' else self.mesh / name).write_bytes(data)

    def test_preserves_order_and_uses_owner_values(self):
        payload = ventola_surface(self.root)
        self.assertEqual(payload['kind'], 'ventola')
        self.assertEqual(len(payload['points']), 20680)
        self.assertEqual(len(payload['faces']), 20678)
        self.assertEqual(len(payload['values']), 20678)
        for index in (0, 1559, 1560, 1745, 4489, 20677):
            self.assertEqual(payload['values'][index], 300 + (33233 - index) / 1000)
            quad = payload['faces'][index]
            self.assertEqual([payload['points'][i][0] for i in quad],
                             [((index + j) % 20680) * .0572 / 43919 for j in (3, 0, 1, 2)])
        self.assertLess(len(json.dumps(payload, separators=(',', ':'), allow_nan=False)), 3900000)

    def test_rejects_format_size_and_addressing_errors(self):
        invalid = [
            ('T', b'LSB', b'MSB'), ('T', b'volScalarField', b'volVectorField'),
            ('T', b'[0 0 0 1', b'[0 1 0 0'), ('T', b'33234\n(', b'33233\n('),
            ('T', struct.pack('<d', 300), struct.pack('<d', float('nan'))),
            ('points', struct.pack('<d', .0572), struct.pack('<d', float('inf'))),
            ('owner', struct.pack('<i', 33233), struct.pack('<i', 33234)),
            ('neighbour', b'89363\n(', b'89364\n('),
            ('boundary', b'startFace 90923', b'startFace 90924'),
            ('faces', b'110042\n(\x00', b'110042\n(\x01'),
            ('faces', b'440164\n(\x00\x00\x00\x00', b'440164\n(\xff\xff\xff\xff'),
        ]
        for name, old, new in invalid:
            with self.subTest(file=name, old=old):
                original = self.inputs[name]
                self.assertIn(old, original)
                path = self.field if name == 'T' else self.mesh / name
                path.write_bytes(original.replace(old, new, 1))
                try:
                    with self.assertRaises(ValueError):
                        ventola_surface(self.root)
                finally:
                    path.write_bytes(original)

    def test_rejects_incomplete_and_oversized_inputs(self):
        for data in (b'', self.inputs['T'][:2000], self.inputs['T'] + b' ' * 1100000):
            self.field.write_bytes(data)
            with self.assertRaises(ValueError):
                ventola_surface(self.root)
        self.field.unlink()
        with self.assertRaises(ValueError):
            ventola_surface(self.root)

    def test_rejects_linked_inputs(self):
        other = self.root / 'other'
        self.field.rename(other)
        try:
            self.field.symlink_to(other)
        except OSError:
            self.skipTest('Symlinks unavailable')
        with self.assertRaises(ValueError):
            ventola_surface(self.root)
        self.field.unlink()
        other.rename(self.field)
        folder = self.root / 'elsewhere'
        self.mesh.rename(folder)
        self.mesh.symlink_to(folder, target_is_directory=True)
        with self.assertRaises(ValueError):
            ventola_surface(self.root)
