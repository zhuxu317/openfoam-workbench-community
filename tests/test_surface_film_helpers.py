import unittest

from backend.core.surface_film import (
    film_checkmesh_registry_only_failure,
    film_field,
    mapping_quality_from_log,
    mesh_quality_from_log,
    last_float,
    last_int,
    normalise_film_boundary_coupling,
    surface_film_orientation_groups,
    surface_film_zone_sources,
    surface_film_topology_from_log,
    surface_film_readiness_projection,
    surface_orientation_from_patch,
)


class SurfaceFilmHelperTests(unittest.TestCase):
    def test_film_field_renders_vector_wall_conditions(self):
        rendered = film_field('Uf', 'volVectorField', '[0 1 -1 0 0 0 0]', '(0 0 0)', {'wall_top': 'wall', 'wall': 'wall'})
        self.assertIn('wall_top', rendered)
        self.assertIn('type            slip;', rendered)
        self.assertIn('type            noSlip;', rendered)

    def test_boundary_normalisation_removes_stale_mapping_metadata(self):
        source = '''    filmTo_wall
    {
        type mappedWall;
        sampleRegion region0;
        samplePatch wall;
        offsetMode uniform;
        offset (0 0 0);
    }
'''
        updated = normalise_film_boundary_coupling(source, {'wall'})
        self.assertIn('type            wall;', updated)
        self.assertNotIn('sampleRegion', updated)
        self.assertNotIn('offsetMode', updated)

    def test_orientation_and_log_helpers_are_deterministic(self):
        self.assertEqual(surface_orientation_from_patch('rack_Xp_Zone'), 'Xp')
        self.assertIsNone(surface_orientation_from_patch('rack_side'))
        self.assertEqual(last_int('cells: 2\ncells: 7', r'^cells: (\d+)$'), 7)
        self.assertEqual(last_float('Max skewness = 1.2\nMax skewness = 0.4', r'Max skewness = ([0-9.]+)'), 0.4)

    def test_quality_projections_keep_ami_and_checkmesh_metrics(self):
        mapping = mapping_quality_from_log(
            'AMI: Patch source sum(weights) min:1 max:1 average:1'
        )
        self.assertTrue(mapping['available'])
        self.assertTrue(mapping['unit_coverage'])
        mesh = mesh_quality_from_log(
            'cells: 4\nhexahedra: 4\nNumber of regions: 1\n'
            'Mesh non-orthogonality Max: 12.5\nMax skewness = 0.2\n'
            'Face interpolation weight: minimum: 0.98\nFace volume ratio: minimum: 0.7\n'
        )
        self.assertTrue(mesh['single_layer_all_hexahedra'])
        self.assertEqual(mesh['cells'], 4)
        self.assertEqual(mesh['max_skewness'], 0.2)
        self.assertTrue(mesh['acceptable'])

    def test_topology_projection_is_pure_and_preserves_diagnostics(self):
        topology = surface_film_topology_from_log(
            'Triangles: 12\nconnected to one face: 2\n'
            'connected to >2 faces: 0\nNumber of unconnected parts: 1\n'
            'Surface has no illegal triangles\nEdges: max 0.25 for edge',
            [[1.0, 2.0, 3.0]],
            log_path='/tmp/preflight.log',
        )
        self.assertTrue(topology['acceptable'])
        self.assertEqual(topology['triangles'], 12)
        self.assertEqual(topology['open_edges'], 2)
        self.assertEqual(topology['self_intersection_points'], [[1.0, 2.0, 3.0]])
        self.assertEqual(topology['log_path'], '/tmp/preflight.log')

        invalid = surface_film_topology_from_log(
            'Triangles: 4\nconnected to >2 faces: 1\n'
            'Surface is self-intersecting.',
        )
        self.assertFalse(invalid['acceptable'])
        self.assertTrue(invalid['illegal_triangles'])
        self.assertTrue(invalid['self_intersecting'])

    def test_orientation_selection_and_zone_source_rules_are_explicit(self):
        self.assertEqual([name for name, _normal in surface_film_orientation_groups(('xp',))], ['xp'])
        self.assertEqual(surface_film_zone_sources(['wall'], meshing_strategy='single_zone', orientation_groups=None), ['wall'])
        self.assertEqual(surface_film_zone_sources(['wall'], meshing_strategy='connected_carrier_zones', orientation_groups=None), [])
        self.assertEqual(surface_film_zone_sources(['wall'], meshing_strategy='axis_split_no_downward', orientation_groups=('xp', 'ym')), ['wall', 'wall'])
        with self.assertRaises(ValueError):
            surface_film_orientation_groups(('unknown',))

    def test_readiness_projection_preserves_missing_and_stale_reasons(self):
        fingerprints = {
            'carrier': {'value': 'a'},
            'film': {'value': 'b'},
        }
        readiness = surface_film_readiness_projection(
            solver_profile='simpleFoam',
            default_solver_profile='fm-firefoam-v2306',
            setup_profile='manual',
            tutorial_reference=None,
            missing=[],
            recorded_fingerprints=fingerprints,
            current_fingerprints=fingerprints,
            active=True,
            atomic_audit=None,
        )
        self.assertTrue(readiness['ready'])
        self.assertTrue(readiness['mesh_fingerprint_valid'])
        self.assertEqual(readiness['reason'], '')

        stale = surface_film_readiness_projection(
            solver_profile='simpleFoam',
            default_solver_profile='fm-firefoam-v2306',
            setup_profile=None,
            tutorial_reference=None,
            missing=[],
            recorded_fingerprints=fingerprints,
            current_fingerprints={'carrier': {'value': 'changed'}, 'film': {'value': 'b'}},
            active=True,
            atomic_audit=None,
        )
        self.assertFalse(stale['ready'])
        self.assertEqual(stale['stale_mesh_regions'], ['carrier'])
        self.assertEqual(stale['reason'], 'surface-film metadata is stale for the current polyMesh')

        missing = surface_film_readiness_projection(
            solver_profile='fm-firefoam-v2306',
            default_solver_profile='fm-firefoam-v2306',
            setup_profile=None,
            tutorial_reference=None,
            missing=['constant/surfaceFilmProperties'],
            recorded_fingerprints={},
            current_fingerprints={},
            active=False,
            atomic_audit={'passed': False, 'failures': ['missing package']},
        )
        self.assertFalse(missing['ready'])
        self.assertEqual(missing['reason'], 'missing film-region setup')
        self.assertEqual(missing['qualification_reason'], 'The full fm-charring-rack atomic audit is required before a v2306 solve')

    def test_registry_lookup_is_advisory_only_for_completed_film_geometry(self):
        text = 'Mesh stats filmRegion\nChecking geometry\nfailed lookup of region0\navailable objects of type polyMesh'
        self.assertTrue(film_checkmesh_registry_only_failure(text))
        self.assertFalse(film_checkmesh_registry_only_failure('Checking geometry\nFATAL ERROR'))


if __name__ == '__main__':
    unittest.main()
