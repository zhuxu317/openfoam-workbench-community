from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from core import case_access, cht_plate, rans_step
from core.case_configuration import CONFIG_FILE, Configuration
from core.interactive_plan import evidence
from core.plan_design import Design, design_rows
from core.tutorial_projects import TUTORIAL_ROOT, install_tutorial


class GoalTests(unittest.TestCase):
    def test_bound_metric_and_zero_limit(self):
        source = dict(study='channel_study', metric='dp', revision='a'*64)
        goal = dict(name='Pressure drop', unit='Pa', mode='gte', limit=0, source=source)
        design = Design(model='channel', goals=[goal])
        self.assertIn(('Goal · Pressure drop', '≥ 0.0 Pa · channel_study/dp @ aaaaaaaaaaaa'),
                      design_rows(design.model_dump()))
        self.assertEqual([], Design(model='general').goals)
        for change in [dict(mode='minimize'), dict(limit=None), dict(limit=True), dict(limit=float('inf')),
                       dict(name=' '), dict(mode='apply'), dict(source={**source, 'revision':'latest'}),
                       dict(source={**source, 'metric':'../dp'})]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                Design(model='channel', goals=[{**goal, **change}])
        with self.assertRaises(ValueError):
            Design(model='channel', goals=[goal, {**goal, 'name':' pressure DROP '}])


class TeachingPlanEvidenceTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.case = Path(temporary.name).resolve()

    def write(self, files):
        for name, value in files.items():
            path = self.case / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(value)

    def observe(self):
        before = case_access.revision(self.case)
        observed = evidence(self.case)
        self.assertEqual(before, case_access.revision(self.case))
        return observed

    def test_channel_before_preparation_uses_only_the_saved_constant_profile(self):
        from core.channel_teaching import configuration
        for variant in ('constant_uniform', 'ramp_uniform', 'ramp_parabolic'):
            self.write({CONFIG_FILE: configuration(variant).model_dump_json()})
            observed = self.observe()
            self.assertEqual('channel', observed['initial']['model'])
            self.assertEqual({'configuration'}, {f['basis'] for f in observed['facts']})
            expected = dict(length_m=.3, width_m=.04, height_m=.01, outlet_m2_s2=0)
            if variant == 'constant_uniform':
                expected['flow_m3_s'] = 8e-6
            self.assertEqual(expected, observed['initial']['values'])
        self.write({'0/U': '#include "externalInlet"'})
        self.assertNotEqual('channel', self.observe()['initial']['model'])

    def test_backward_step_distinguishes_configuration_and_native_inputs(self):
        config = Configuration.model_validate(rans_step.example_configuration())
        self.write({CONFIG_FILE: config.model_dump_json()})
        observed = self.observe()
        self.assertEqual(observed['initial']['model'], 'backward_step')
        self.assertEqual({row['basis'] for row in observed['facts']}, {'configuration'})
        self.assertEqual(observed['initial']['values']['step_height_m'], .0127)
        files = rans_step.step_files(config)
        files['0/k'] = files['0/k'].replace('value uniform 0.00109;', 'value $internalField;', 1)
        self.write(files)
        observed = self.observe()
        self.assertEqual({row['basis'] for row in observed['facts']}, {'native'})
        self.assertEqual(observed['initial']['values'], {
            'step_height_m': .0127, 'inlet_speed_m_s': 44.2, 'outlet_m2_s2': 0,
            'viscosity_m2_s': 1.56e-5, 'inlet_k_m2_s2': 1.09e-3, 'inlet_omega_s_inv': 181728,
        })
        self.assertIn('internalField', next(row['selector'] for row in observed['facts'] if row['source'] == '0/k'))
        self.write({'0/p': files['0/p'].replace('[0 2 -2 0 0 0 0]', '[1 -1 -2 0 0 0 0]'),
                    '0/omega': files['0/omega'].replace('value uniform 181728;', 'value $other;', 1)})
        observed = self.observe()
        self.assertNotIn('outlet_m2_s2', observed['initial']['values'])
        self.assertNotIn('inlet_omega_s_inv', observed['initial']['values'])

    def test_two_layer_plan_reads_regional_boundary_evidence(self):
        install_tutorial(self.case, 'cht-two-layer-tutorial')
        observed = self.observe()
        self.assertEqual(observed['initial']['model'], 'cht_two_layer')
        self.assertEqual(observed['initial']['values'], {'hot_wall_k': 350, 'cold_wall_k': 300})
        self.assertEqual({row['basis'] for row in observed['facts']}, {'configuration'})
        self.assertFalse(observed['patches'])

        config = Configuration.model_validate(cht_plate.example_configuration())
        files = cht_plate.files(config)
        self.write(files)
        observed = self.observe()
        self.assertEqual({row['basis'] for row in observed['facts']}, {'native'})
        self.assertEqual(observed['initial']['values'], {
            'hot_wall_k': 350, 'cold_wall_k': 300, 'plate_layer_m': .01,
            'air_layer_m': .01, 'solid_conductivity_w_m_k': 1,
        })
        self.assertEqual({(row['region'], row['name']) for row in observed['patches'] if 'Coupled' in row['T']},
                         {('air', 'air_to_plate'), ('plate', 'plate_to_air')})
        self.write({'0/plate/T': files['0/plate/T'].replace('fixedValue', 'zeroGradient')})
        observed = self.observe()
        self.assertNotIn('hot_wall_k', observed['initial']['values'])
        self.assertIn(('Air outer-wall temperature', '300 K'), design_rows(observed['initial']))

    def test_ventola_heating_power_and_inlet_temperature_are_native(self):
        install_tutorial(self.case, 'electronics-cooling-ventola')
        observed = self.observe()
        self.assertEqual(observed['initial']['values'], {
            'inlet_speed_m_s': 5.530922465685235, 'inlet_temperature_k': 296.95, 'heat_source_power_w': 56.64,
        })
        self.assertEqual({row['basis'] for row in observed['facts']}, {'native'})
        self.assertFalse(observed['initial']['objects'])
        t = self.case / '0/aluminium/T'
        t.write_text(t.read_text().replace('mode power;', 'mode flux;'))
        self.assertNotIn('heat_source_power_w', self.observe()['initial']['values'])

    def test_car_configuration_is_separate_from_adopted_cad(self):
        bundle = TUTORIAL_ROOT / 'car-aero-tutorial' / 'case'
        files = ('.prepfoam/project.json', CONFIG_FILE, 'geometry/active.json',
                 'geometry/revisions/r000001/model-spec.json')
        self.write({name: (bundle / name).read_text() for name in files})
        observed = self.observe()
        self.assertEqual(observed['initial']['model'], 'car_aero')
        values = {row['field']: (row['value'], row['basis']) for row in observed['facts']}
        self.assertEqual(values['inlet_speed_m_s'], (20, 'configuration'))
        self.assertEqual(values['body_length_m'], (4.5, 'cad'))
        self.assertEqual(values['cabin_height_m'], (.65, 'cad'))
        self.assertNotIn('outlet_m2_s2', values)
        self.write({'0/U': 'dimensions [0 1 -1 0 0 0 0]; boundaryField '
                           '{ inlet { type fixedValue; value uniform (3 4 0); } }'})
        observed = self.observe()
        self.assertEqual(observed['initial']['values']['inlet_speed_m_s'], 5)
        self.assertEqual(next(row['basis'] for row in observed['facts'] if row['field'] == 'inlet_speed_m_s'), 'native')

    def test_design_types_keep_existing_drafts_and_reject_wrong_fields(self):
        self.assertEqual(Design(model='cooling', values={'ambient_c': 23}).values, {'ambient_c': 23})
        for model, values in [('cht_two_layer', {'hot_wall_k': 0}),
                              ('backward_step', {'step_height_m': -1}),
                              ('car_aero', {'flow_m3_s': .01})]:
            with self.assertRaises(ValueError):
                Design(model=model, values=values)

    def test_mixer_keeps_literal_patch_types_when_other_field_values_are_unresolved(self):
        self.write({
            'constant/dynamicMeshDict': 'cellZone rotor; solidBodyMotionFunction rotatingMotion; axis (0 0 1); omega -6.2832;',
            '0/U': 'dimensions [0 1 -1 0 0 0]; internalField uniform (0 0 0); boundaryField { '
                   'rotor { type cyclicAMI; } inlet { type fixedValue; value $internalField; } }',
        })
        observed = self.observe()
        self.assertEqual(observed['initial']['model'], 'mixer')
        self.assertEqual(observed['initial']['values']['omega_rad_s'], -6.2832)
        self.assertTrue(observed['partial'])
