from __future__ import annotations

import hashlib
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from tests import test_codex_bridge as helpers
from core import case_guide
from api import case as case_api


class CaseGuideTests(unittest.TestCase):
    pair = helpers.CodexBridgeTests.pair
    call = helpers.CodexBridgeTests.call

    def setUp(self):
        helpers.CodexBridgeTests.setUp(self)
        self.client.app.include_router(case_api.router)

    def test_creation_saves_owned_html_and_exact_retry_preserves_the_snapshot(self):
        for index, preset in enumerate(['blank', 'channel-teaching', 'backward-step-teaching', 'car-aero-tutorial', 'datacenter-cooling-tutorial', 'fm-cartons-tutorial', 'mesh-smoke']):
            request = {'preset': preset, 'name': 'guide_' + str(index), 'request_id': 'guide-' + str(index)}
            if preset == 'channel-teaching':request['teaching_variant'] = 'ramp_parabolic'
            response = self.call('POST', 'cases', request)
            self.assertEqual(200, response.status_code, response.text)
            record = response.json()
            self.assertEqual('applied', record.get('status', 'applied'), record)
            guide = self.cases / request['name'] / case_guide.GUIDE_FILE
            html = guide.read_text(encoding='utf-8')
            self.assertIn(request['name'], html)
            self.assertIn('SIMULATION PLAN', html)
            self.assertIn('Initialization snapshot', html)
            self.assertNotIn('.draft-', html)
            self.assertIn('Tutorial references', html)
            digest = hashlib.sha256(guide.read_bytes()).hexdigest()
            self.assertEqual(record['case_id'], self.call('POST', 'cases', request).json()['case_id'])
            self.assertEqual(digest, hashlib.sha256(guide.read_bytes()).hexdigest())
            if preset == 'blank':self.assertIn('No structured settings have been saved yet', html)
            if preset == 'fm-cartons-tutorial':self.assertIn('carton_size', html)

    def test_live_guide_reads_current_saved_values_and_downloads_without_writes(self):
        request = {'preset': 'channel-teaching', 'teaching_variant': 'constant_uniform', 'name': 'channel_guide', 'request_id': 'channel-guide'}
        self.call('POST', 'cases', request)
        case = self.cases / request['name']
        config_path = case / '.prepfoam_configuration.json'
        config = json.loads(config_path.read_text());config['parameters']['end_time']['value'] = .125
        config['parameters']['custom_closure'] = {'value': 'myModel', 'status': 'user', 'note': 'Chosen by the Case author'}
        config_path.write_text(json.dumps(config))
        before = {p.relative_to(case).as_posix():p.read_bytes() for p in case.rglob('*') if p.is_file()}
        response = self.client.get('/case/guide', params={'case_path': str(case)})
        self.assertEqual(200, response.status_code, response.text[:200])
        self.assertIn('Current saved-input view', response.text)
        self.assertIn('<code>0.125</code>', response.text)
        self.assertIn('custom_closure', response.text);self.assertIn('Chosen by the Case author', response.text)
        self.assertIn('example', response.text)
        self.assertIn('Configuration sketch',response.text)
        sketch=self.client.get('/case/schematic',params={'case_path':str(case)})
        self.assertEqual(200,sketch.status_code,sketch.text)
        self.assertEqual('m',sketch.json()['units'])
        self.assertIn('system/blockMeshDict',sketch.json()['source_files']) if (case/'system/blockMeshDict').is_file() else None
        self.assertEqual('no-store', response.headers['cache-control'])
        self.assertIn("default-src 'none'", response.headers['content-security-policy'])
        download = self.client.get('/case/guide', params={'case_path': str(case), 'download': True})
        self.assertIn('attachment;', download.headers['content-disposition'])
        self.assertEqual(before, {p.relative_to(case).as_posix():p.read_bytes() for p in case.rglob('*') if p.is_file()})

    def test_native_expressions_remain_unresolved_and_case_text_is_escaped(self):
        (self.case / '.prepfoam_configuration.json').write_text(json.dumps({'notes': ['<script>window.pwned=1</script>'], 'solver_profile': 'custom-version'}))
        control = self.case / 'system/controlDict'
        control.write_text('application customFlow;\nendTime $stopTime;\n#include "unknownInputs"\n')
        with patch('subprocess.run') as execute:
            html = case_guide.render(self.case)
        execute.assert_not_called()
        self.assertIn('&lt;script&gt;window.pwned=1&lt;/script&gt;', html)
        self.assertNotIn('<script', html)
        self.assertIn('Unresolved expression', html);self.assertIn('$stopTime', html)
        self.assertIn('customFlow', html);self.assertIn('Not recorded', html)
        self.assertEqual('customFlow', case_guide.observe(self.case)['application'])

    def test_reference_matching_explains_differences_without_claiming_compatibility(self):
        for preset, expected in case_guide.PRESET_TOPIC.items():
            response = self.client.get('/case/guide/references', params={'preset': preset}).json()
            self.assertEqual(expected, response['references'][0]['id'])
            self.assertEqual('related_examples_not_compatibility', response['scope'])
            self.assertTrue(all(row['url'].startswith('https://') and row['reason'] and row['version'] for row in response['references']))
        self.assertEqual(['general'], [row['id'] for row in case_guide.references_for('unknown-version')])
        self.assertNotIn('<a', case_guide._link('javascript:alert(1)', 'bad'))

    def test_read_is_scoped_and_a_symlink_cannot_export_outside_data(self):
        outside = self.root / 'outside';outside.mkdir();(outside / 'constant').mkdir();(outside / 'system').mkdir()
        (outside / 'system/controlDict').write_text('application secretSolver;')
        response = self.client.get('/case/guide', params={'case_path': str(outside)})
        self.assertEqual(400, response.status_code)
        secret = self.root / 'secret.json';secret.write_text('{"notes":["private text"]}')
        (self.case / '.prepfoam_configuration.json').symlink_to(secret)
        response = self.client.get('/case/guide', params={'case_path': str(self.case)})
        self.assertEqual(400, response.status_code)
        self.assertNotIn('private text', response.text)
