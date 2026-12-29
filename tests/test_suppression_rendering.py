import unittest
from types import SimpleNamespace

from backend.core.suppression_rendering import (
    effective_activation_time,
    foam_vector,
    normalised_direction,
    render_reacting_cloud,
    validate_sprinkler,
)

def head(**overrides):
    values = dict(
        name='sprinkler1', enabled=True, position=(1.0, 2.0, 3.0), direction=(0.0, 0.0, -2.0),
        activation_mode='scheduled', activation_time=4.0, predicted_activation_time=None,
        triggered_activation_time=None, response_time_index=50.0, activation_temperature=341.15,
        ambient_temperature=293.15, conduction_factor=0.0, duration=30.0, mass_flow_rate=0.1,
        parcels_per_injector=4000, injection_velocity=8.0, cone_inner_angle=0.0, cone_outer_angle=55.0,
        droplet_min_diameter=2e-4, droplet_mean_diameter=5e-4, droplet_max_diameter=1.2e-3,
        distribution_spread=2.5, water_temperature=300.0,
    )
    values.update(overrides)
    return SimpleNamespace(**values)


class SuppressionRenderingTests(unittest.TestCase):
    def test_vector_and_direction_are_stable(self):
        self.assertEqual(foam_vector((1, 2, 3)), '(1 2 3)')
        self.assertEqual(normalised_direction(head()).__class__, tuple)
        self.assertEqual(normalised_direction(head()), (0.0, 0.0, -1.0))

    def test_render_keeps_rti_model_and_surface_film_contract(self):
        rendered = render_reacting_cloud(SimpleNamespace(
            enabled=True, wall_interaction='rebound', surface_film=True,
            sprinklers=[head(activation_mode='rti_runtime')],
        ))
        self.assertIn('type                RTIModel;', rendered)
        self.assertIn('surfaceFilmModel thermoSurfaceFilm;', rendered)
        self.assertIn('responseTimeIndex', rendered)

    def test_activation_modes_and_validation_are_explicit(self):
        self.assertEqual(effective_activation_time(head(),), 4.0)
        self.assertEqual(effective_activation_time(head(activation_mode='live_temperature')), 1.0e30)
        self.assertIsNone(effective_activation_time(head(activation_mode='rti_runtime')))
        with self.assertRaises(ValueError):
            validate_sprinkler(head(cone_inner_angle=60.0))


if __name__ == '__main__':
    unittest.main()
