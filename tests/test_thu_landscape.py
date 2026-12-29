import importlib.util
from pathlib import Path
import sys
import unittest

AVAILABLE = all(importlib.util.find_spec(name) for name in ('numpy', 'pyvista', 'trimesh'))
if AVAILABLE:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
    try:
        import enrich_thu_landscape as landscape
    finally:
        sys.path.pop(0)


@unittest.skipUnless(AVAILABLE, 'requires declared geometry environment')
class LandscapeTests(unittest.TestCase):
    def test_foundation_is_level_and_far_terrain_is_unmodified(self):
        np = landscape.np
        pads = [(np.array([0, 0]), np.array([10, 10]), 1.5)]
        xy = np.array([[0, 0], [5, 5], [10, 10], [100, 100]])
        actual = landscape.terrain(xy, pads)
        np.testing.assert_allclose(actual[:3], 1.5)
        self.assertAlmostEqual(actual[3], landscape.raw_elevation(100, 100))
        np.testing.assert_array_equal(actual, landscape.terrain(xy, pads))

    def test_validation_rejects_open_surface(self):
        mesh = landscape.trimesh.creation.box()
        self.assertTrue(landscape.validate(mesh)['closed'])
        mesh.update_faces(list(range(len(mesh.faces) - 1)))
        with self.assertRaises(ValueError):
            landscape.validate(mesh)

    def test_groups_keep_tree_display_semantics_separate(self):
        modules = [{'name': 'Visual_Tree_Crowns', 'entity_id': 'tree', 'display_only': True},
                   {'name': 'Tsinghua_Auditorium', 'entity_id': 'hall', 'display_only': False}]
        groups = landscape.body_groups(modules)
        self.assertEqual({group['name'] for group in groups}, {'Trees (visual only)', 'Historic landmarks'})
        self.assertEqual(sorted(member for group in groups for member in group['member_ids']), ['hall', 'tree'])

    def test_school_keeps_named_parametric_roof_and_six_steps(self):
        item = {'name': 'Old_Tsinghua_School', 'id': 'way/test', 'height_m': 12,
                'height_status': 'illustrative_estimate', 'details': {},
                'rings_m': [[[0, 0], [30, 0], [30, 20], [0, 20]]]}
        code = landscape.detailed_building(item)
        self.assertIn('module Old_Tsinghua_School()', code)
        self.assertIn('linear_extrude(height=10)', code)
        self.assertEqual(code.count('cube('), 6)
        detailed = landscape.detailed_building(item, photo_detail=True)
        self.assertIn('linear_extrude(height=8)', detailed)
        self.assertGreater(detailed.count('cube('), 6)
        self.assertIn('difference()', detailed)


if __name__ == '__main__':
    unittest.main()
