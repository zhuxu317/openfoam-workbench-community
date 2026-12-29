from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from core.geometry_context import geometry_parameters
from core.geometry_context import revision_impact
from core.geometry_studio import ModelSpec


class GeometryParameterUnitsTests(unittest.TestCase):
    def test_shape_changes_require_boundary_and_solver_review_without_compatibility_claims(self):
        before={'geometry_hash':'old','groups':[]}
        after={'geometry_hash':'new','groups':[]}
        impact=revision_impact(before,after)
        self.assertEqual(impact['mesh'],'stale')
        self.assertEqual(impact['boundary_conditions'],'stale')
        self.assertEqual(impact['solver_setup'],'needs_review')
        same=revision_impact(after,after)
        self.assertEqual(same['mesh'],'unchanged')
        self.assertEqual(same['boundary_conditions'],'unchanged')
        self.assertNotEqual(same['solver_setup'],'valid')
    def test_schema_defaults_do_not_become_unrelated_editable_parameters(self):
        spec = ModelSpec(operations=[{'type': 'box', 'id': 'box', 'size': [1, 2, 3]}]).model_dump(mode='json')
        parameters = geometry_parameters(spec, 'mm')
        names = {item['name'] for item in parameters}
        self.assertEqual(names, {'geometry.tolerance'} | {f'box.{field}_{axis}' for field in ('origin', 'size') for axis in 'xyz'})

    def test_direction_and_scale_are_dimensionless_but_translation_is_length(self):
        spec = ModelSpec(operations=[
            {'type': 'cylinder', 'id': 'cylinder', 'direction': [1, 0, 0]},
            {'type': 'translate', 'id': 'move', 'target': 'cylinder', 'vector': [10, 0, 0]},
            {'type': 'scale', 'id': 'stretch', 'target': 'cylinder', 'vector': [2, 1, 1]},
            {'type': 'rotate', 'id': 'rotate', 'target': 'cylinder', 'axis': [0, 0, 1], 'angle': 45},
        ]).model_dump(mode='json')
        parameters = {item['name']: item for item in geometry_parameters(spec, 'mm')}
        for name in ['cylinder.direction_x', 'stretch.vector_x', 'rotate.axis_z']:
            self.assertEqual(parameters[name]['unit'], '1')
        self.assertEqual(parameters['move.vector_x']['unit'], 'mm')
        self.assertEqual(parameters['cylinder.radius']['unit'], 'mm')
        self.assertEqual(parameters['rotate.angle']['unit'], 'deg')
        self.assertNotIn('stretch.radius', parameters)


if __name__ == '__main__':
    unittest.main()
