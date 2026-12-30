"""Portable CLI checks and opt-in, isolated FreeCAD validation for the car tutorial."""
from collections import Counter, defaultdict
from contextlib import redirect_stderr
import io
import math
import os
from pathlib import Path
import re
import struct
import subprocess
import tempfile
import unittest

from scripts.project_car_cad import parameters, verify


SCRIPT = Path(__file__).resolve().parents[1] / 'scripts/project_car_cad.py'
PYTHON = Path('/Applications/FreeCAD.app/Contents/Resources/bin/python')


class CarParameterTests(unittest.TestCase):
    def test_metres_to_millimetres(self):
        for length, height, expected in [(4.2, .35, (4200, 350)), (4.5, .65, (4500, 650)), (5.2, .95, (5200, 950))]:
            self.assertEqual(parameters(['--length', str(length), '--height', str(height)]), expected)

    def test_invalid_requests(self):
        for args in [[], ['--length', '4.5', '--height', '.65', '--source', 'model.cad.py'],
                     ['--length', '4.19', '--height', '.5'], ['--length', '5.201', '--height', '.5'],
                     ['--length', '4.5', '--height', '.349'], ['--length', '4.5', '--height', '.951'],
                     ['--length', 'nan', '--height', '.5'], ['--length', '4.5', '--height', 'inf']]:
            with self.subTest(args=args), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                parameters(args)

    def test_missing_parts(self):
        with self.assertRaises(ValueError):
            verify([], 4500, 650)


@unittest.skipUnless(os.environ.get('PREPFOAM_RUN_FREECAD_INTEGRATION') == '1' and PYTHON.is_file(),
                     'Set PREPFOAM_RUN_FREECAD_INTEGRATION=1 on a Mac with FreeCAD.')
class CarFreeCADTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.out = root / 'out'
        for directory in (self.out, root / 'home', root / 'tmp'):
            directory.mkdir()
        self.env = {'HOME': str(root / 'home'), 'TMPDIR': str(root / 'tmp'), 'PATH': '/usr/bin:/bin'}

    def build(self, length, height):
        return subprocess.run([str(PYTHON), '-I', str(SCRIPT), '--length', str(length), '--height', str(height)],
                              cwd=self.out, env=self.env, capture_output=True, timeout=40)

    def check_stl(self, length, height):
        data = (self.out / 'car.stl').read_bytes()
        count, = struct.unpack_from('<I', data, 80)
        self.assertEqual(len(data), 84 + 50 * count)
        edges = Counter()
        adjacent = defaultdict(set)
        for record in struct.iter_unpack('<12fH', data[84:]):
            self.assertTrue(all(math.isfinite(n) for n in record))
            self.assertAlmostEqual(math.hypot(*record[:3]), 1, places=5)
            a, b, c = record[3:6], record[6:9], record[9:12]
            for u, v in ((a, b), (b, c), (c, a)):
                self.assertNotEqual(u, v)
                edges[tuple(sorted((u, v)))] += 1
                adjacent[u].add(v)
                adjacent[v].add(u)
        self.assertEqual(set(edges.values()), {2})
        bounds = []
        while adjacent:
            remaining = [next(iter(adjacent))]
            closed = set()
            while remaining:
                point = remaining.pop()
                if point not in closed:
                    closed.add(point)
                    remaining.extend(adjacent.pop(point) - closed)
            bounds.append(tuple((min(axis), max(axis)) for axis in zip(*closed)))
        wheels = [((x-.32, x+.32), (y-.11, y+.11), (0, .64)) for x in (-1.35, 1.35) for y in (-.85, .85)]
        expected = [((-length/2, length/2), (-.9, .9), (.2, .8 + height)), *wheels]
        self.assertEqual(len(bounds), 5)
        for actual, target in zip(sorted(bounds), expected):
            for limits, desired in zip(actual, target):
                self.assertAlmostEqual(limits[0], desired[0], delta=.00011)
                self.assertAlmostEqual(limits[1], desired[1], delta=.00011)

    def check_step(self):
        step = (self.out / 'car.step').read_text()
        self.assertIn('SI_UNIT(.MILLI.,.METRE.)', step)
        self.assertEqual(step.count('MANIFOLD_SOLID_BREP('), 5)
        for name in ('car_body', 'wheel_0_0', 'wheel_0_1', 'wheel_1_0', 'wheel_1_1'):
            self.assertIn(f"PRODUCT('{name}',", step)
        radii = re.findall(r"CYLINDRICAL_SURFACE\('',#\d+,([\d.]+)\)", step)
        self.assertEqual(Counter(map(float, radii)), {180: 4, 200: 4, 320: 4})

    def test_static_build_and_roundtrip(self):
        for length, height in [(4.5, .65), (4.2, .35), (5.2, .95)]:
            with self.subTest(length=length, height=height):
                result = self.build(length, height)
                self.assertEqual(result.returncode, 0, result.stderr.decode(errors='replace'))
                self.assertEqual({f.name for f in self.out.iterdir()}, {'car.stl', 'car.step'})
                self.check_stl(length, height)
                self.check_step()
                (self.out / 'car.step').unlink()
                (self.out / 'car.stl').unlink()

    def test_nonempty_directory_untouched(self):
        sentinel = self.out / 'car.step'
        sentinel.write_text('existing')
        self.assertNotEqual(self.build(4.5, .65).returncode, 0)
        self.assertEqual(sentinel.read_text(), 'existing')
        self.assertFalse((self.out / 'car.stl').exists())
