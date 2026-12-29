import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from core.openscad_csg import parse_csg_primitives


class OpenScadCsgTests(unittest.TestCase):
    def test_transformed_cube_bounds_and_identity(self):
        csg = '''
multmatrix([[0,-1,0,2],[1,0,0,3],[0,0,1,4],[0,0,0,1]]) {
  cube(size = [2,4,6], center = false);
}
'''
        primitives, lo, hi = parse_csg_primitives(csg)
        self.assertEqual(['cube'], [item['kind'] for item in primitives])
        self.assertEqual([-2.0, 3.0, 4.0], lo)
        self.assertEqual([2.0, 5.0, 10.0], hi)

    def test_sphere_and_cylinder_extent(self):
        csg = '''
sphere($fn = 16, r = 2);
cylinder(h = 4, r1 = 1, r2 = 3, center = true);
'''
        primitives, lo, hi = parse_csg_primitives(csg)
        self.assertEqual(['sphere', 'cylinder'], [item['kind'] for item in primitives])
        self.assertEqual([-3.0, -3.0, -2.0], lo)
        self.assertEqual([3.0, 3.0, 2.0], hi)

    def test_unsupported_empty_csg_is_explicit(self):
        with self.assertRaisesRegex(ValueError, 'no supported primitives'):
            parse_csg_primitives('difference() {}')
