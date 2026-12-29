import json
from pathlib import Path
import shutil
import unittest
from unittest.mock import patch

from fastapi import HTTPException
from tests import test_case_configuration as helpers
from api import case as api
from core.case_access import revision
from core.case_configuration import CONFIG_FILE, read_config
from core.physics_presets import physics_presets
from core.plugin_workspace import bind_case

ROOT = Path(__file__).resolve().parents[1]


class PhysicsPresetTests(unittest.TestCase):
    setUp = helpers.ConfigurationTests.setUp
    pair = helpers.ConfigurationTests.pair
    call = helpers.ConfigurationTests.call
    contents = helpers.ConfigurationTests.contents

    def copy(self, template='electronics-cooling-ventola'):
        return shutil.copytree(ROOT / 'examples/tutorial-projects' / template / 'case', self.cases / template)

    def test_ventola_read_only_literal_thermo_velocity_and_power(self):
        case = self.copy()
        before = self.contents(case)
        data = api.case_physics_presets(str(case), revision(case))
        self.assertEqual(self.contents(case), before)
        self.assertEqual(data['adapter'], 'ventola')
        self.assertEqual(data['scope'], 'configuration_only')
        self.assertEqual(data['mode'], 'steady')
        air, metal = data['regions']
        self.assertEqual(air['flow'], ['kOmegaSST'])
        self.assertEqual(metal['flow'], [])
        self.assertEqual(air['other'], [])
        self.assertEqual(metal['other'], ['heat_source'])
        self.assertEqual(metal['native']['power'], 56.64)
        self.assertEqual(metal['native']['properties']['kappa'], {'value': 209, 'unit': 'W/(m K)'})
        self.assertEqual(air['native']['properties']['Pr']['unit'], '1')
        self.assertAlmostEqual(air['native']['speed'], 5.5309224657)
        self.assertIn('omegaWallFunction', air['native']['walls']['omega'])
        self.assertIn('air_to_aluminium', air['native']['interfaces'])
        wall = case / '0/aluminium/T'
        wall.write_text(wall.read_text().replace('56.64;', '79.12;'))
        with self.assertRaises(HTTPException) as exc:
            api.case_physics_presets(str(case), data['revision'])
        self.assertEqual(exc.exception.status_code, 409)
        self.assertEqual(physics_presets(case)['regions'][1]['native']['power'], 79.12)

    def test_configuration_preview_commit_reopen_is_independent_of_native_evidence(self):
        case = self.copy()
        record = bind_case(case)
        before = self.contents(case)
        config = json.loads((case / CONFIG_FILE).read_text())
        config['parameters']['heat_source_power'] = {'value': 72, 'unit': 'W', 'status': 'user'}
        config['region_model']['regions'][1]['properties'] = {
            'kappa': {'value': 210, 'unit': 'W/(m K)', 'source': 'Workbench Physics'},
            'custom': {'value': 123, 'unit': '1', 'source': 'local'}}
        request = {'case_id': record['case_id'], 'expected_revision': revision(case), 'request_id': 'physics-preview',
                   'action': {'kind': 'save_case_configuration', 'configuration': config}, 'preview': True}
        preview = self.call('POST', 'execute', request, self.ui)
        self.assertEqual(preview.status_code, 200, preview.text)
        self.assertEqual(before, self.contents(case))
        request.update(preview=False, request_id='physics-confirm')
        request['action']['preview_id'] = preview.json()['preview_id']
        applied = self.call('POST', 'execute', request, self.ui)
        self.assertEqual(applied.status_code, 200, applied.text)
        self.assertEqual(applied.json()['status'], 'applied', applied.text)
        reopened = read_config(case)
        self.assertEqual(reopened.parameters['heat_source_power'].value, 72)
        self.assertEqual(reopened.region_model.regions[1].properties['custom'].value, 123)
        self.assertEqual(reopened.region_model.regions[1].properties['kappa'].value, 210)
        self.assertEqual(physics_presets(case)['regions'][1]['native']['power'], 56.64)
        for key, digest in self.contents(case).items():
            if key.startswith(('system/', 'constant/', '0/')):
                self.assertEqual(before[key], digest)

    def test_identity_region_model_and_wall_function_disagreements_block_presets(self):
        case = self.copy()
        with patch('core.physics_presets.recorded_case_version', return_value=('v2206', 'environment_binding')):
            self.assertIn('identity', physics_presets(case)['issues'])
        for path, old, new in [('system/controlDict', 'chtMultiRegionSimpleFoam', 'simpleFoam'),
                               ('system/air/fvSchemes', 'steadyState', 'Euler'),
                               ('constant/air/turbulenceProperties', 'kOmegaSST', 'customSST'),
                               ('constant/air/turbulenceProperties', 'printCoeffs on', 'Cmu 0.07'),
                               ('0/air/U', '[0 1 -1', '[0 2 -1'),
                               ('0/air/omega', 'omegaWallFunction', 'zeroGradient'),
                               ('0/air/omega', 'omegaWallFunction', 'customWallFunction'),
                               ('0/aluminium/T', 'Tnbr T', 'Tnbr Tsolid'),
                               ('0/aluminium/T', 'solidThermo', 'fluidThermo'),
                               ('0/aluminium/T', 'aluminium_to_air', 'unknown_pair'),
                               ('0/aluminium/T', 'mode power', 'mode flux')]:
            with self.subTest(file=path):
                file = case / path
                text = file.read_text()
                file.write_text(text.replace(old, new))
                result = physics_presets(case)
                self.assertTrue(result['issues'])
                self.assertFalse(result['regions'][0]['flow'])
                self.assertIsNone(result['adapter'])
                file.write_text(text)

    def test_step_and_plate_presets_keep_narrow_generators(self):
        case = self.copy('cht-two-layer-tutorial')
        data = physics_presets(case)
        self.assertEqual(data['adapter'], 'plate')
        self.assertEqual(data['regions'][0]['flow'], ['laminar'])
        self.assertFalse(data['regions'][1]['other'])
        config = read_config(case)
        config.region_model.regions[0].properties['Cp'].value += 1
        (case / CONFIG_FILE).write_text(config.model_dump_json())
        self.assertIn('plate', physics_presets(case)['issues'])
        (case / CONFIG_FILE).write_bytes((ROOT / 'harness/common/backward_step_example.json').read_bytes())
        self.assertEqual(physics_presets(case)['adapter'], 'step')
        config = read_config(case)
        config.parameters['wall_treatment'].value = 'custom'
        (case / CONFIG_FILE).write_text(config.model_dump_json())
        self.assertIn('step', physics_presets(case)['issues'])

    def test_unsupported_and_fm_historical_preserved_les_only_for_transient_planning(self):
        for template, code in [('fm-cartons-tutorial', 'historical'), ('urban-heatwave-campus', 'unsupported')]:
            case = self.copy(template)
            data = physics_presets(case)
            self.assertIn(code, data['issues'])
            self.assertIsNone(data['adapter'])
        car = self.copy('car-aero-tutorial')
        cooling = self.copy('datacenter-cooling-tutorial')
        self.assertEqual(physics_presets(car)['regions'][0]['flow'], ['laminar', 'kOmegaSST', 'kEpsilon'])
        data = physics_presets(cooling)
        self.assertIn('WALE', data['regions'][0]['flow'])
        self.assertIn('Smagorinsky', data['regions'][0]['flow'])
        self.assertEqual(data['regions'][0]['other'], ['rack_heat_load'])
        config = read_config(cooling)
        config.parameters['domain_max_m'].value[2] = 0
        (cooling / CONFIG_FILE).write_text(config.model_dump_json())
        self.assertNotIn('WALE', physics_presets(cooling)['regions'][0]['flow'])
