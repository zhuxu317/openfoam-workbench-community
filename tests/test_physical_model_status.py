import unittest

from backend.core.physical_model_status import physical_model_readiness, runtime_status_from_log


class PhysicalModelStatusTests(unittest.TestCase):
    def test_projects_latest_zone_window_and_runtime_evidence(self):
        log = "\n".join([
            'Evolving pyrolysis in region: panelA',
            'pyrolysis min/max(T) = 300, 450',
            'Total gas mass produced [kg] = 0.2',
            'Total solid mass lost [kg] = -0.1',
            'Total heat release rate [J/s] = 0',
            'Evolving pyrolysis in region: panelB',
            'pyrolysis min/max(T) = 500, 700',
            'Total gas mass produced [kg] = 0.4',
            'Total solid mass lost [kg] = -0.3',
            'Total heat release rate [J/s] = 12.5',
        ])
        runtime = runtime_status_from_log(log, 1, log_path='/cases/demo/log.solver.txt')
        self.assertEqual(runtime['latest_solid_temperature_range'], [500.0, 700.0])
        self.assertEqual(runtime['max_solid_temperature'], 700.0)
        self.assertEqual(runtime['max_added_gas_mass'], 0.4)
        self.assertEqual(runtime['max_solid_mass_loss'], 0.3)
        self.assertEqual(runtime['latest_heat_release_rate'], 12.5)
        self.assertTrue(runtime['validated'])
        self.assertEqual(runtime['log_path'], '/cases/demo/log.solver.txt')

    def test_readiness_projection_keeps_zone_requirements_and_warnings(self):
        active = [{
            'name': 'panelA',
            'region_mesh': True,
            'thermophysical_properties': True,
            'chemistry_properties': False,
            'reactions': True,
        }]
        inert = [{
            'name': 'panelB',
            'region_mesh': False,
            'thermophysical_properties': True,
        }]
        readiness = physical_model_readiness(
            active,
            inert,
            ['fuel_inlet'],
            radiation_enabled=False,
            has_incident_radiation=False,
        )
        self.assertTrue(readiness['pyrolysis']['enabled'])
        self.assertFalse(readiness['pyrolysis']['ready'])
        self.assertTrue(readiness['conjugate_solids']['enabled'])
        self.assertFalse(readiness['conjugate_solids']['ready'])
        self.assertEqual(len(readiness['warnings']), 3)
        self.assertIn('chemistry_properties', readiness['warnings'][0])
        self.assertIn('panelB', readiness['warnings'][1])
        self.assertIn('Radiation is disabled', readiness['warnings'][2])

    def test_empty_log_is_unvalidated_without_runtime_values(self):
        runtime = runtime_status_from_log('', 2)
        self.assertEqual(runtime['evolution_steps'], 0)
        self.assertIsNone(runtime['latest_solid_temperature_range'])
        self.assertIsNone(runtime['latest_heat_release_rate'])
        self.assertFalse(runtime['validated'])


if __name__ == '__main__':
    unittest.main()
