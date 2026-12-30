from __future__ import annotations

import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from pydantic import ValidationError

from tests import test_codex_bridge as helpers
from core import tutorial_projects as tutorials


class TutorialProjectTests(unittest.TestCase):
    setUp = helpers.CodexBridgeTests.setUp
    pair = helpers.CodexBridgeTests.pair
    call = helpers.CodexBridgeTests.call

    def test_geometry_rebuild_targets_only_editable_cad_bundles(self):
        from scripts import build_tutorial_projects as builder
        self.assertEqual(set(builder.CAD_TEMPLATES), {
            'fm-cartons-tutorial', 'car-aero-tutorial', 'datacenter-cooling-tutorial',
        })
        for key in set(tutorials.TUTORIAL_KEYS) - set(builder.CAD_TEMPLATES):
            with self.assertRaisesRegex(ValueError, 'No editable build123d source'):
                builder.build(key)

    def test_catalog_advertises_all_implemented_tutorial_presets(self):
        catalog = self.call('GET', 'catalog').json()
        self.assertTrue(set(tutorials.TUTORIAL_KEYS).issubset(catalog['case_creation']['presets']))

    def test_templates_create_independent_portable_cases_and_retry_exactly(self):
        expected = {
            'fm-cartons-tutorial': ('firefoam', 4, 4),
            'datacenter-cooling-tutorial': ('foam-generic', 8, 4),
            'car-aero-tutorial': ('simplefoam', 5, 5),
            'cht-two-layer-tutorial': ('foam-generic', 0, 3),
            'urban-heatwave-campus': ('foam-generic', 5, 4),
            'simple-rotor-tutorial': ('foam-generic', 0, 4),
            'electronics-cooling-ventola': ('foam-generic', 1, 4),
        }
        for index, key in enumerate(tutorials.TUTORIAL_KEYS):
            request = {'preset': key, 'name': f'tutorial_{index}', 'request_id': f'tutorial-create-{index}'}
            response = self.call('POST', 'cases', request)
            self.assertEqual(200, response.status_code, response.text)
            record = response.json()
            self.assertEqual('applied', record['status'], record)
            self.assertEqual(record['case_id'], self.call('POST', 'cases', request).json()['case_id'])
            case = self.cases / request['name']
            state = self.call('GET', f'cases/{record["case_id"]}').json()
            project = state['workflow']['projectDescription']
            analysis, bodies, cards = expected[key]
            self.assertEqual('available', project['status'])
            from core.simulation_plan import read_plan
            plan = read_plan(case)
            self.assertEqual('authored', plan['status'])
            self.assertTrue(plan['document']['background'])
            self.assertTrue(plan['document']['references'])
            self.assertEqual(key, project['tutorial_id'])
            self.assertIn(analysis, project['layout']['visibleSystems'])
            self.assertEqual(cards, len(project['layout']['visibleSystems']))
            self.assertEqual(cards - 1, len(project['layout']['connections']))
            from api.case import load_case, LoadRequest
            loaded = load_case(LoadRequest(case_path=str(case)))
            self.assertEqual(key, loaded.workflow_patch['projectDescription']['tutorial_id'])
            geometry = loaded.workflow_patch['geometry']
            if key == 'simple-rotor-tutorial':
                self.assertEqual('openfoam-blockmesh', geometry['params']['source'])
                self.assertEqual([0.1, 0.1, 0.001], geometry['domain'])
                self.assertEqual(['impeller', 'vessel', 'rotorAMI', 'statorAMI', 'frontAndBack'],
                                 geometry['patches'])
            else:
                self.assertEqual(bodies, len(geometry['params']['modules']))
            self.assertEqual(bodies, len(state['workflow']['geometry']['params']['modules']))
            self.assertFalse(state['has_mesh'])
            self.assertFalse(state['has_results'])
            self.assertNotEqual('native_generated', state['configuration']['stage'])
            self.assertFalse((case / 'geometry/sessions').exists())
            self.assertEqual('car-aero-tutorial' == key, bool(state['workflow']['geometry']['params']['geometry_parameters']))
            if key == 'fm-cartons-tutorial':
                provenance = json.loads((case / '.prepfoam/tutorial-source.json').read_text())
                for name, digest in provenance['input_hashes'].items():
                    self.assertEqual(digest, hashlib.sha256((case / name).read_bytes()).hexdigest(), name)
            if key == 'urban-heatwave-campus':
                self.assertTrue((case / 'LICENSES/OpenStreetMap.md').is_file())
                self.assertTrue((case / 'sources/building-height-inventory.json').is_file())
            if key == 'electronics-cooling-ventola':
                self.assertIn('chtMultiRegionSimpleFoam', (case / 'system/controlDict').read_text())
                self.assertIn('air_to_aluminium', (case / '0/air/T').read_text())
                self.assertIn('aluminium_to_air', (case / '0/aluminium/T').read_text())
                self.assertEqual('blockMesh', loaded.workflow_patch['geometry']['mesh_kind'])
                self.assertEqual(
                    {'min': [-0.1144, -0.03735, -0.0084], 'max': [0.3432, 0.03735, 0.1307]},
                    loaded.workflow_patch['geometry']['params']['domain_bounds'],
                )
            second = self.call('POST', 'cases', {**request, 'request_id': 'other-' + str(index)})
            self.assertEqual(409, second.status_code)

    def test_layout_rejects_nonfinite_positions_unknown_systems_and_invalid_links(self):
        for payload in ({'positions': {'geometry': [float('nan'), 2]}}, {'positions': {'surprise': [1, 2]}},
                        {'positions': {'geometry': [101, 2]}},
                        {'connections': [{'source': 'geometry-out', 'target': 'report-results-in'}]}):
            with self.assertRaises(ValidationError):
                tutorials.Layout.model_validate(payload)

    def test_changed_bundle_is_rejected_before_any_case_files_are_copied(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / tutorials.TUTORIAL_KEYS[0]
            (source / 'case').mkdir(parents=True)
            (source / 'case/README.md').write_text('changed')
            (source / 'bundle-manifest.json').write_text(json.dumps({'tutorial_id': source.name, 'files': {'README.md': '0' * 64}}))
            target = root / 'target'
            target.mkdir()
            with patch.object(tutorials, 'TUTORIAL_ROOT', root), self.assertRaises(ValueError):
                tutorials.install_tutorial(target, source.name)
            self.assertEqual([], list(target.iterdir()))

    def test_invalid_project_is_reported_without_mutating_or_blocking_case(self):
        target = self.case / tutorials.PROJECT_FILE
        target.parent.mkdir(exist_ok=True)
        target.write_text('{"schema_version": 999}')
        self.assertEqual('invalid', tutorials.read_project(self.case)['status'])
        self.assertEqual('{"schema_version": 999}', target.read_text())
        self.assertIsNone(tutorials.read_project(self.cases))
