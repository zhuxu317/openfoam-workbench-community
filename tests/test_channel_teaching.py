from __future__ import annotations

import copy
import hashlib
import io
import json
import os
import unittest
import zipfile
from unittest.mock import patch

from pydantic import ValidationError

from tests import test_codex_bridge as helpers
from tests.test_case_preparation import fixture_probe, flow_configuration, observed_runtime, syntax_pass
from core import case_access, case_configuration, case_preparation, native_value_adoption, project_environment
from core.channel_teaching import VARIANTS, configuration


class ChannelTeachingTests(unittest.TestCase):
    def test_old_configuration_roundtrip_has_no_inlet_field(self):
        old = flow_configuration()
        expected = case_configuration.Configuration.model_validate(old).model_dump(mode='json')
        self.assertNotIn('inlet_function', expected)
        self.assertEqual(expected, case_configuration.Configuration.model_validate(expected).model_dump(mode='json'))

    def test_strict_function_schema_and_profile_boundary(self):
        for variant in VARIANTS:
            with self.subTest(variant=variant):
                document = configuration(variant)
                self.assertEqual(document.solver_profile, 'pimpleFoam-v2206')
                self.assertEqual('boundary_xmin', document.inlet_function.patch)
                self.assertLessEqual(24 * 12 * 2, 200000)
        source = configuration('ramp_parabolic').model_dump(mode='json')
        for key, replacement in (
            ('time_values_s_mps', [[0, 0], [0.01, 0.01], [0.01, 0.02]]),
            ('patch', 'boundary_ymin'), ('direction', 'negative_x'),
            ('height_m', 0.03), ('spatial_profile', 'coded'),
        ):
            with self.subTest(key=key):
                invalid = copy.deepcopy(source)
                invalid['inlet_function'][key] = replacement
                with self.assertRaises(ValidationError):
                    case_configuration.Configuration.model_validate(invalid)
        invalid = copy.deepcopy(source)
        invalid['solver_profile'] = 'buoyantPimpleFoam-v2206'
        with self.assertRaises(ValidationError):
            case_configuration.Configuration.model_validate(invalid)

    def test_native_generation_and_exact_supported_readback(self):
        for variant in VARIANTS:
            with self.subTest(variant=variant):
                config = configuration(variant)
                files = case_preparation.pimple_files(config)
                inlet = files['0/U']
                self.assertIn('boundary_xmin', inlet)
                if variant == 'ramp_parabolic':
                    self.assertIn('timeVaryingMappedFixedValue', inlet)
                    self.assertEqual(5, len([name for name in files if name.startswith('constant/boundaryData/')]))
                elif variant == 'ramp_uniform':
                    self.assertIn('uniformFixedValue', inlet)
                    self.assertIn('uniformValue table', inlet)
                else:
                    self.assertIn('type fixedValue;', inlet)
                current = {name: (None, None, content) if name.startswith('constant/boundaryData/')
                           else (*native_value_adoption._entries(content), content) for name, content in files.items()}
                candidate, changes = native_value_adoption._extract_values(config, current)
                self.assertFalse(changes)
                self.assertEqual(config.inlet_function, candidate.inlet_function)

    def test_table_edit_is_adoptable_and_other_direction_is_not(self):
        config = configuration('ramp_uniform')
        files = case_preparation.pimple_files(config)
        files['0/U'] = files['0/U'].replace('(0.02 (0.02 0 0))', '(0.02 (0.025 0 0))').replace(
            '(0.04 (0.02 0 0))', '(0.04 (0.025 0 0))')
        current = {name: (*native_value_adoption._entries(content), content) for name, content in files.items()}
        candidate, changes = native_value_adoption._extract_values(config, current)
        self.assertEqual(0.025, candidate.inlet_function.time_values_s_mps[-1][1])
        self.assertEqual('native', candidate.inlet_function.source)
        self.assertEqual([0.025, 0, 0], candidate.boundaries[0].parameters['velocity'].value)
        self.assertTrue(changes)
        files['0/U'] = files['0/U'].replace('(0.025 0 0)', '(0.025 1 0)')
        current['0/U'] = (*native_value_adoption._entries(files['0/U']), files['0/U'])
        with self.assertRaises(ValueError):
            native_value_adoption._extract_values(config, current)


class ChannelTeachingEndpointTests(unittest.TestCase):
    setUp = helpers.CodexBridgeTests.setUp
    pair = helpers.CodexBridgeTests.pair
    call = helpers.CodexBridgeTests.call

    def setUp(self):
        helpers.CodexBridgeTests.setUp(self)
        for mock in (patch.object(project_environment, 'probe_runtime', side_effect=fixture_probe),
                     patch.object(case_preparation, 'runtime_evidence', side_effect=observed_runtime),
                     patch.object(case_preparation, 'validate_native', side_effect=syntax_pass)):
            mock.start(); self.addCleanup(mock.stop)

    def create(self, name, preset, variant=None):
        data = {'name': name, 'request_id': 'create-' + name, 'preset': preset}
        if variant:
            data['teaching_variant'] = variant
        response = self.call('POST', 'cases', data)
        self.assertEqual(200, response.status_code, response.text)
        self.assertEqual('applied', response.json()['status'])
        return response.json()

    def execute(self, case, action, prefix):
        folder = self.cases / case['name']
        if action['kind'] == 'prepare_case' and project_environment.stored(folder) is None:
            selection = project_environment.Selection(runtime_id='fixture', capabilities=['native-flow'])
            preview = project_environment.preview(folder, selection)
            project_environment.save(folder, selection, project_environment.document_revision(b''),
                                     preview['case_revision'], preview['preview_hash'])
        request = {'case_id': case['case_id'], 'expected_revision': case_access.revision(folder),
                   'request_id': prefix + '-preview', 'preview': True, 'action': action}
        response = self.call('POST', 'execute', request)
        self.assertEqual(200, response.status_code, response.text)
        preview = response.json()
        self.assertIn('preview_id', preview)
        request['request_id'] = prefix + '-apply'
        request['preview'] = False
        request['action'] = {**action, 'preview_id': preview['preview_id']}
        applied = self.call('POST', 'execute', request)
        self.assertEqual(200, applied.status_code, applied.text)
        self.assertEqual('applied', applied.json()['status'], applied.text)
        return applied.json()

    def test_uniform_demo_requires_binding_before_native_preparation(self):
        case = self.create('uniform-demo', 'channel-teaching', 'constant_uniform')
        folder = self.cases / case['name']
        response = self.call('POST', 'execute', {'case_id': case['case_id'], 'expected_revision': case_access.revision(folder),
            'request_id': 'unbound-demo', 'preview': True, 'action': {'kind': 'prepare_case'}})
        self.assertEqual(409, response.status_code)
        self.assertEqual('environment_required', response.json()['detail']['code'])
        self.assertFalse((folder / 'system/controlDict').exists())
        self.execute(case, {'kind': 'prepare_case'}, 'bound-demo')
        self.assertIn('endTime 0.04;', (folder / 'system/controlDict').read_text())

    def test_teaching_preset_and_old_plugin_blank_save_path(self):
        sample = self.create('teaching-parabolic', 'channel-teaching', 'ramp_parabolic')
        self.assertEqual('ramp_parabolic', sample['request']['teaching_variant'])
        config = case_configuration.read_config(self.cases / sample['name'])
        self.assertEqual('example', config.inlet_function.source)
        self.execute(sample, {'kind': 'prepare_case'}, 'teaching-prepare')
        self.assertEqual('native_generated', case_preparation.preparation_status(self.cases / sample['name'], config)['status'])
        exported = self.call('GET', f'cases/{sample["case_id"]}/native-export?expected_revision={case_access.revision(self.cases / sample["name"])}')
        self.assertEqual(200, exported.status_code, exported.text[:200])
        with zipfile.ZipFile(io.BytesIO(exported.content)) as archive:
            self.assertIn('constant/boundaryData/boundary_xmin/0.02/U', archive.namelist())
            self.assertIn('constant/boundaryData/boundary_xmin/points', archive.namelist())
            self.assertIn('system/controlDict', archive.namelist())
        blank = self.create('blank-ai-path', 'blank')
        self.execute(blank, {'kind': 'save_case_configuration', 'configuration': configuration('ramp_uniform').model_dump(mode='json')}, 'ai-save')
        self.assertEqual('table', case_configuration.read_config(self.cases / blank['name']).inlet_function.temporal_profile)
        self.execute(blank, {'kind': 'prepare_case'}, 'ai-prepare')
        self.assertIn('uniformFixedValue', (self.cases / blank['name'] / '0/U').read_text())

    def test_external_file_conflict_and_check_location(self):
        case = self.create('teaching-conflict', 'channel-teaching', 'ramp_parabolic')
        self.execute(case, {'kind': 'prepare_case'}, 'conflict-prepare')
        root = self.cases / case['name']
        path = root / 'constant/boundaryData/boundary_xmin/0.02/U'
        path.write_text(path.read_text().replace('0.0297916666666667', '0.0397916666666667'))
        from core.case_inspection import build_case_inspection
        report = build_case_inspection(root, case['case_id'], case_access.revision)
        self.assertTrue(any(row['id'].startswith('inlet-function-file:') and row['location']['file'] == 'constant/boundaryData/boundary_xmin/0.02/U'
                            for row in report['findings']))
        response = self.call('POST', 'execute', {'case_id': case['case_id'], 'expected_revision': case_access.revision(root),
            'request_id': 'reprepare-conflict', 'preview': True, 'action': {'kind': 'prepare_case'}})
        self.assertEqual(409, response.status_code)
        self.assertEqual('native_input_conflict', response.json()['detail']['code'])

    def test_default_plugin_inputs_clone_preserves_inlet_dependencies(self):
        source = self.create('clone-parabolic-source', 'channel-teaching', 'ramp_parabolic')
        self.execute(source, {'kind': 'prepare_case'}, 'clone-source-prepare')
        root = self.cases / source['name']
        for name in ('constant/polyMesh/boundary', '0.02/U', 'processor0/0/U'):
            target = root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text('not a cloned input')
        before = {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob('*') if p.is_file()}
        request = {'name': 'clone-parabolic-copy', 'preset': 'clone-inputs', 'source_case_id': source['case_id'],
            'source_revision': case_access.revision(root), 'request_id': 'plugin-default-clone'}
        response = self.call('POST', 'cases', request)
        self.assertEqual(200, response.status_code, response.text)
        self.assertEqual('applied', response.json()['status'], response.text)
        copy_root = self.cases / request['name']
        dependencies = case_preparation.inlet_boundary_data(case_configuration.read_config(root))
        self.assertEqual(5, len(dependencies))
        for name in dependencies:
            self.assertEqual(before[name], (copy_root / name).read_bytes(), name)
            read = self.call('GET', f'cases/{response.json()["case_id"]}/input?name={name}')
            self.assertEqual(200, read.status_code, read.text)
            self.assertEqual(before[name].decode(), read.json()['content'])
        for name in ('constant/polyMesh', '0.02', 'processor0', '.prepfoam/preparation.json'):
            self.assertFalse((copy_root / name).exists(), name)
        self.assertEqual(before, {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob('*') if p.is_file()})
        retried = self.call('POST', 'cases', request).json()
        self.assertEqual(response.json()['case_id'], retried['case_id'])

    def test_small_time_clone_and_controlled_read_use_generated_names(self):
        source = self.create('clone-small-time-source', 'blank')
        small = configuration('ramp_parabolic').model_dump(mode='json')
        small['inlet_function']['time_values_s_mps'] = [[0, 0], [1e-6, 0.01], [2e-6, 0.02]]
        self.execute(source, {'kind': 'save_case_configuration', 'configuration': small}, 'small-save')
        self.execute(source, {'kind': 'prepare_case'}, 'small-prepare')
        root = self.cases / source['name']
        response = self.call('POST', 'cases', {'name': 'small-time-copy', 'preset': 'clone-inputs',
            'source_case_id': source['case_id'], 'source_revision': case_access.revision(root),
            'request_id': 'small-time-clone'})
        self.assertEqual('applied', response.json()['status'], response.text)
        copied = self.cases / 'small-time-copy'
        name = 'constant/boundaryData/boundary_xmin/1e-06/U'
        self.assertEqual((root / name).read_bytes(), (copied / name).read_bytes())
        for case_id in (source['case_id'], response.json()['case_id']):
            read = self.call('GET', f'cases/{case_id}/input?name={name}')
            self.assertEqual(200, read.status_code, read.text)
            self.assertEqual((root / name).read_text(), read.json()['content'])
            for invalid in ('constant/boundaryData/boundary_xmin/-1e-06/U',
                            'constant/boundaryData/boundary_xmin/1e-06/custom'):
                self.assertEqual(403, self.call('GET', f'cases/{case_id}/input?name={invalid}').status_code)

    def test_clone_rejects_unsupported_or_missing_inlet_dependencies(self):
        for failure in ('extra', 'missing', 'symlink', 'hardlink', 'size'):
            with self.subTest(failure=failure):
                source = self.create('clone-invalid-' + failure, 'channel-teaching', 'ramp_parabolic')
                self.execute(source, {'kind': 'prepare_case'}, 'clone-invalid-prepare-' + failure)
                root = self.cases / source['name']
                target = root / 'constant/boundaryData/boundary_xmin/0.02/U'
                if failure == 'extra':
                    target = root / 'constant/boundaryData/boundary_xmin/custom.txt'
                    target.write_text('unsupported dependency')
                elif failure == 'size':
                    with target.open('wb') as stream:
                        stream.truncate(10_000_001)
                else:
                    target.unlink()
                    if failure == 'symlink':
                        target.symlink_to(root / '0/U')
                    elif failure == 'hardlink':
                        os.link(root / '0/U', target)
                response = self.call('POST', 'cases', {'name': 'invalid-copy-' + failure, 'preset': 'clone-inputs',
                    'source_case_id': source['case_id'], 'source_revision': case_access.revision(root),
                    'request_id': 'invalid-clone-' + failure})
                self.assertEqual(200, response.status_code, response.text)
                self.assertEqual('failed', response.json()['status'], response.text)
                expected_error = ('link_denied' if failure in ('symlink', 'hardlink') else
                                  'clone_limit' if failure == 'size' else 'clone_dependency_unsupported')
                self.assertEqual(expected_error, response.json()['error']['code'])
                self.assertFalse((self.cases / ('invalid-copy-' + failure)).exists())

    def test_obsolete_sampling_edit_during_validation_is_not_deleted(self):
        case = self.create('obsolete-race', 'channel-teaching', 'ramp_parabolic')
        self.execute(case, {'kind': 'prepare_case'}, 'obsolete-first-prepare')
        root = self.cases / case['name']
        self.execute(case, {'kind': 'save_case_configuration',
            'configuration': configuration('ramp_uniform').model_dump(mode='json')}, 'obsolete-save')
        request = {'case_id': case['case_id'], 'expected_revision': case_access.revision(root),
            'request_id': 'obsolete-preview', 'preview': True, 'action': {'kind': 'prepare_case'}}
        preview = self.call('POST', 'execute', request).json()
        before = {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob('*') if p.is_file()}
        name = 'constant/boundaryData/boundary_xmin/0.02/U'
        edited = b'// editor changed an obsolete dependency during validation\n'

        def validation_with_edit(files, profile):
            (root / name).write_bytes(edited)
            return syntax_pass(files, profile)

        request.update(preview=False, request_id='obsolete-apply')
        request['action']['preview_id'] = preview['preview_id']
        with patch.object(case_preparation, 'validate_native', side_effect=validation_with_edit):
            response = self.call('POST', 'execute', request)
        self.assertEqual(409, response.status_code, response.text)
        self.assertEqual('native_input_conflict', response.json()['detail']['code'])
        self.assertEqual({**before, name: edited},
            {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob('*') if p.is_file()})

    def test_switch_to_uniform_removes_only_owned_old_sampling_files(self):
        case = self.create('teaching-switch', 'channel-teaching', 'ramp_parabolic')
        self.execute(case, {'kind': 'prepare_case'}, 'switch-first-prepare')
        root = self.cases / case['name']
        old = root / 'constant/boundaryData/boundary_xmin/0.02/U'
        self.assertTrue(old.is_file())
        new_config = configuration('ramp_uniform').model_dump(mode='json')
        self.execute(case, {'kind': 'save_case_configuration', 'configuration': new_config}, 'switch-save')
        preview = self.call('POST', 'execute', {'case_id': case['case_id'], 'expected_revision': case_access.revision(root),
            'request_id': 'switch-prepare-preview', 'preview': True, 'action': {'kind': 'prepare_case'}})
        self.assertEqual(200, preview.status_code, preview.text)
        self.assertTrue(any(row['name'] == 'constant/boundaryData/boundary_xmin/0.02/U' and row['operation'] == 'remove'
                            for row in preview.json()['changes']))
        applied = self.call('POST', 'execute', {'case_id': case['case_id'], 'expected_revision': case_access.revision(root),
            'request_id': 'switch-prepare-apply', 'preview': False,
            'action': {'kind': 'prepare_case', 'preview_id': preview.json()['preview_id']}})
        self.assertEqual('applied', applied.json()['status'], applied.text)
        self.assertFalse(old.exists())
        self.assertIn('uniformFixedValue', (root / '0/U').read_text())

        second = self.create('teaching-switch-conflict', 'channel-teaching', 'ramp_parabolic')
        self.execute(second, {'kind': 'prepare_case'}, 'switch-conflict-first')
        second_root = self.cases / second['name']
        edited = second_root / 'constant/boundaryData/boundary_xmin/0.02/U'
        edited.write_text(edited.read_text().replace('0.0297916666666667', '0.0397916666666667'))
        self.execute(second, {'kind': 'save_case_configuration', 'configuration': new_config}, 'switch-conflict-save')
        refused = self.call('POST', 'execute', {'case_id': second['case_id'], 'expected_revision': case_access.revision(second_root),
            'request_id': 'switch-conflict-prepare', 'preview': True, 'action': {'kind': 'prepare_case'}})
        self.assertEqual(409, refused.status_code)
        self.assertIn('constant/boundaryData/boundary_xmin/0.02/U',
                      [row['name'] for row in refused.json()['detail']['files']])
        self.assertIn('0.0397916666666667', edited.read_text())

    def test_parabolic_native_values_adopt_without_rewriting_files(self):
        case = self.create('teaching-adopt', 'channel-teaching', 'ramp_parabolic')
        self.execute(case, {'kind': 'prepare_case'}, 'adopt-first-prepare')
        root = self.cases / case['name']
        candidate = configuration('ramp_parabolic').model_copy(deep=True)
        candidate.inlet_function.time_values_s_mps = [(0, 0), (0.01, 0), (0.02, 0.025), (0.04, 0.025)]
        generated = case_preparation.pimple_files(candidate)
        for time_value in ('0.02', '0.04'):
            name = f'constant/boundaryData/boundary_xmin/{time_value}/U'
            (root / name).write_text(generated[name])
        tracked = {name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in generated}
        revision = case_access.revision(root)
        preview = self.call('POST', f'cases/{case["case_id"]}/native-adoption', {
            'expected_revision': revision, 'request_id': 'channel-adopt-preview', 'preview': True})
        self.assertEqual(200, preview.status_code, preview.text)
        self.assertEqual('review_required', preview.json()['adoption']['status'])
        applied = self.call('POST', f'cases/{case["case_id"]}/native-adoption', {
            'expected_revision': revision, 'request_id': 'channel-adopt-apply', 'preview': False,
            'preview_id': preview.json()['preview_id']})
        self.assertEqual('applied', applied.json()['status'], applied.text)
        saved = case_configuration.read_config(root)
        self.assertEqual(0.025, saved.inlet_function.time_values_s_mps[-1][1])
        self.assertEqual('native', saved.inlet_function.source)
        self.assertEqual('native_generated', case_preparation.preparation_status(root, saved)['status'])
        self.assertEqual(tracked, {name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in generated})
