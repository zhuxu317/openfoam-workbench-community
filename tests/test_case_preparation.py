from __future__ import annotations

import copy
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from tests import test_codex_bridge as helpers
from core import case_access, case_configuration as config, case_preparation as preparation


def parameter(value, unit=None, status='user'):
    return {'value': value, 'unit': unit, 'status': status}


def flow_configuration():
    intent = {q.field: parameter(False) for q in preparation.profile_data().questions if q.value_type == 'boolean'}
    intent.update(predicted_quantities=parameter(['velocity', 'pressure']), fluid=parameter('water'),
                  density_assumption=parameter('constant'), time_mode=parameter('transient'))
    boundaries = []
    for side in preparation.SIDES:
        role = 'inlet' if side == 'xmin' else 'outlet' if side == 'xmax' else 'wall'
        params = {'role': parameter(role)}
        if role == 'inlet':
            params['velocity'] = parameter([0.02, 0, 0], 'm/s')
        if role == 'outlet':
            params['pressure'] = parameter(0, 'm2/s2')
        boundaries.append({'name': 'boundary_' + side, 'target': side, 'parameters': params})
    return {'solver_profile': 'pimpleFoam-v2206', 'intent': intent,
            'geometry': {'domain_min_m': [0, 0, 0], 'domain_max_m': [1, 0.2, 0.2], 'boxes': []},
            'parameters': {
                'kinematic_viscosity': parameter(1e-6, 'm2/s'),
                'initial_velocity': parameter([0, 0, 0], 'm/s'),
                'initial_pressure': parameter(0, 'm2/s2'),
                'turbulence_model': parameter('laminar'),
                'mesh_cells': parameter([10, 4, 4], '1'),
                'end_time': parameter(0.002, 's'), 'delta_t': parameter(0.001, 's'),
                'write_interval': parameter(0.001, 's'),
            }, 'boundaries': boundaries}


def observed_runtime(profile):
    return {'status': 'installation_observed', 'reasons': [],
            'identity': {'distribution': profile.distribution, 'version': profile.version},
            'binary_sha256': '1' * 64, 'runtime_validation': 'not_run'}


def thermal_configuration(open_ends=False):
    data = flow_configuration()
    data['solver_profile'] = 'buoyantPimpleFoam-v2206'
    data['intent'].update(fluid=parameter('air'), predicted_quantities=parameter(['temperature', 'velocity']),
        density_assumption=parameter('variable'), heat_transfer=parameter(True), buoyancy=parameter(True))
    data['geometry'].update(domain_max_m=[0.6, 0.4, 0.5])
    data['parameters'].pop('kinematic_viscosity')
    for name, val, unit in (
        ('initial_pressure', 101325, 'Pa'), ('initial_temperature', 293, 'K'),
        ('gravity', [0, 0, -9.81], 'm/s2'), ('reference_height', 0, 'm'),
        ('molecular_weight', 28.97, 'kg/kmol'), ('specific_heat_cp', 1005, 'J/(kg K)'),
        ('formation_enthalpy', 0, 'J/kg'), ('dynamic_viscosity', 1.81e-5, 'Pa s'),
        ('prandtl_number', 0.71, '1'), ('reference_cell', 0, '1'), ('reference_pressure', 101325, 'Pa'),
        ('radiation_model', 'none', None), ('thermodynamic_model', 'perfect_gas_constant_cp', None),
    ):
        data['parameters'][name] = parameter(val, unit, 'example')
    for boundary in data['boundaries']:
        role = boundary['parameters']['role']['value'] if open_ends else 'wall'
        params = {'role': parameter(role)}
        if role == 'inlet':
            params.update(velocity=parameter([0.02, 0, 0], 'm/s'), temperature=parameter(293, 'K'))
        elif role == 'outlet':
            params.update(pressure=parameter(101325, 'Pa'), backflow_temperature=parameter(293, 'K'))
        else:
            heated = boundary['target'] == 'zmin'
            params['thermal_condition'] = parameter('fixed_temperature' if heated else 'adiabatic')
            if heated:
                params['temperature'] = parameter(323, 'K')
        boundary['parameters'] = params
    return data


def syntax_pass(files, profile):
    return {'status': 'passed', 'scope': 'test double, no installed executable',
            'files': [{'file': name, 'status': 'passed'} for name in sorted(files)], 'runtime_validation': 'not_run'}


def fixture_probe(runtime_id, application):
    from core.solvers import get_solver
    preset = get_solver(application + '-v2206')
    return {'id': runtime_id, 'application': application, 'status': 'identity_verified',
            'distribution': 'openfoam-com', 'version': 'v2206', 'fingerprint': 'a' * 64,
            'bashrc': preset.bashrc, 'solver_available': True, 'checkmesh_available': True,
            'blockmesh_available': True, 'dictionary_available': True}


class PreparationTests(unittest.TestCase):
    setUp = helpers.CodexBridgeTests.setUp
    pair = helpers.CodexBridgeTests.pair
    call = helpers.CodexBridgeTests.call

    def setUp(self):
        helpers.CodexBridgeTests.setUp(self)
        for mock in (patch('core.project_environment.probe_runtime', side_effect=fixture_probe),
                     patch.object(preparation, 'runtime_evidence', side_effect=observed_runtime),
                     patch.object(preparation, 'validate_native', side_effect=syntax_pass)):
            mock.start(); self.addCleanup(mock.stop)

    def draft(self, name='flow', configuration=None, *, bind=True):
        result = self.call('POST', 'cases', {'name': name, 'request_id': 'new-' + name, 'preset': 'blank'}).json()
        data = configuration if configuration is not None else flow_configuration()
        request = {'case_id': result['case_id'], 'expected_revision': result['revision'], 'request_id': 'preview-' + name,
                   'action': {'kind': 'save_case_configuration', 'configuration': data}, 'preview': True}
        preview = self.call('POST', 'execute', request).json()
        request.update(request_id='save-' + name, preview=False)
        request['action']['preview_id'] = preview['preview_id']
        result = self.call('POST', 'execute', request).json()
        self.assertEqual('applied', result['status'], result)
        if bind and data.get('editor_origin') in ('manual_box_v1', 'backward_step_v1'):
            from core import project_environment as env
            path = self.cases / name
            selected = env.Selection(runtime_id='fixture', capabilities=['native-flow', 'rans'])
            reviewed = env.preview(path, selected)
            result['revision'] = env.save(path, selected, env.document_revision(b''),
                                          reviewed['case_revision'], reviewed['preview_hash'])['case_revision']
        return result

    def request(self, case, **extra):
        return {'case_id': case['case_id'], 'expected_revision': case['revision'], 'request_id': 'prepare-preview',
                'action': {'kind': 'prepare_case'}, 'preview': True, **extra}

    def prepare(self, case, *, unique=False):
        request = self.request(case, request_id='prepare-preview-' + case['case_id'] if unique else 'prepare-preview')
        preview = self.call('POST', 'execute', request).json()
        self.assertIn('preview_id', preview, preview)
        request.update(preview=False, request_id='prepare-apply-' + case['case_id'] if unique else 'prepare-apply')
        request['action']['preview_id'] = preview['preview_id']
        response = self.call('POST', 'execute', request)
        self.assertEqual(200, response.status_code, response.text)
        self.assertEqual('applied', response.json()['status'], response.text)
        return request, response.json()

    def assert_validator_edit_preserved(self, case, name, approved=None):
        root = config.store.resolve_case(case['case_id'])
        action = {'kind': 'prepare_case'}
        if approved:
            action['approved_overwrites'] = approved
        request = self.request(case, action=action, request_id='prepare-race-preview')
        preview = self.call('POST', 'execute', request)
        self.assertEqual(200, preview.status_code, preview.text)
        before = {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob('*') if p.is_file()}
        edited = b'// editor saved during native validation\n'

        def validate_with_edit(files, profile):
            target = root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(edited)
            return syntax_pass(files, profile)

        request.update(preview=False, request_id='prepare-race-apply')
        request['action'] = {**action, 'preview_id': preview.json()['preview_id']}
        with patch.object(preparation, 'validate_native', side_effect=validate_with_edit):
            refused = self.call('POST', 'execute', request)
        self.assertEqual(409, refused.status_code, refused.text)
        self.assertEqual('native_input_conflict', refused.json()['detail']['code'])
        after = {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob('*') if p.is_file()}
        self.assertEqual({**before, name: edited}, after)

    def test_first_prepare_rejects_editor_creating_input_during_validation(self):
        self.assert_validator_edit_preserved(self.draft(), '0/U')

    def test_owned_input_edit_during_validation_is_preserved(self):
        case = self.draft()
        _, prepared = self.prepare(case)
        self.assert_validator_edit_preserved({**case, 'revision': prepared['revision']}, '0/U')

    def test_overwrite_approval_does_not_allow_later_validation_edit(self):
        case = self.draft()
        _, prepared = self.prepare(case)
        root = config.store.resolve_case(case['case_id'])
        path = root / 'system/controlDict'
        path.write_text(path.read_text() + '\n// explicitly reviewed editor change\n')
        self.assert_validator_edit_preserved({**case, 'revision': case_access.revision(root)},
            'system/controlDict', {'system/controlDict': hashlib.sha256(path.read_bytes()).hexdigest()})

    def test_prevalidation_baseline_reaches_commit_guard(self):
        case = self.draft()
        preview = self.call('POST', 'execute', self.request(case)).json()
        root = config.store.resolve_case(case['case_id'])
        before = {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob('*') if p.is_file()}
        original_diff = config.diff
        edited = b'// editor saved after plan, before commit\n'

        def diff_with_edit(case_path, files):
            target = root / '0/U'
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(edited)
            return original_diff(case_path, files)

        request = self.request(case, preview=False, request_id='prepare-gap-apply',
            action={'kind': 'prepare_case', 'preview_id': preview['preview_id']})
        with patch.object(config, 'diff', side_effect=diff_with_edit):
            response = self.call('POST', 'execute', request)
        self.assertEqual(200, response.status_code, response.text)
        self.assertNotEqual('applied', response.json()['status'])
        self.assertEqual('native_input_conflict', response.json()['error'])
        after = {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob('*') if p.is_file()}
        self.assertEqual({**before, '0/U': edited}, after)

    def test_inlet_sampling_without_field_output_keeps_ordinary_cadence(self):
        data = flow_configuration()
        data['inlet_function'] = {'patch': 'boundary_xmin', 'spatial_profile': 'parabolic_y',
            'temporal_profile': 'table', 'time_values_s_mps': [[0, 0], [0.002, 0.02]],
            'origin_y_m': 0, 'height_m': 0.2}
        document = config.Configuration.model_validate(data)
        self.assertIsNone(document.field_output)
        points = preparation.inlet_sample_points(document)
        self.assertEqual(16, len(points))
        self.assertEqual((0, 0.025, 0.025), points[0])
        files = preparation.pimple_files(document)
        self.assertIn('constant/boundaryData/boundary_xmin/points', files)
        self.assertIn('writeControl runTime;', files['system/controlDict'])
        self.assertIn('writeInterval 0.001;', files['system/controlDict'])

    def test_field_output_enabled_disabled_and_invalid_cadence(self):
        for factory, generator in ((flow_configuration, preparation.pimple_files),
                                   (thermal_configuration, preparation.buoyant_files)):
            for enabled in (True, False):
                data = factory()
                data['field_output'] = {'enabled': enabled, 'interval_steps': 25}
                document = config.Configuration.model_validate(data)
                control = generator(document)['system/controlDict']
                self.assertIn('writeControl timeStep;' if enabled else 'writeControl runTime;', control)
                self.assertIn('writeInterval 25;' if enabled else 'writeInterval 0.001;', control)
                self.assertEqual(0.001, document.parameters['write_interval'].value)
                self.assertEqual({'enabled': enabled, 'interval': 25}, config.snapshot_workflow(document))
        for interval in (0, -1, 1.5, '25', True, None):
            with self.subTest(interval=interval), self.assertRaises(ValueError):
                config.Configuration.model_validate({**flow_configuration(), 'field_output': {'enabled': False, 'interval_steps': interval}})
        with self.assertRaises(ValueError):
            config.Configuration.model_validate({**flow_configuration(), 'field_output': {'enabled': 'false', 'interval_steps': 25}})
        with self.assertRaisesRegex(ValueError, 'supported only'):
            config.Configuration.model_validate({'solver_profile': 'fm-firefoam-v2306', 'field_output': {'enabled': True, 'interval_steps': 25}})

    def test_field_output_save_reopen_disable_and_native_pending(self):
        data = flow_configuration(); data['editor_origin'] = 'manual_box_v1'
        data['field_output'] = {'enabled': True, 'interval_steps': 25}
        record = self.draft('cadence', data)
        folder = self.cases / 'cadence'
        self.assertFalse((folder / 'system/controlDict').exists())
        saved = self.call('GET', f'cases/{record["case_id"]}').json()
        self.assertEqual({'enabled': True, 'interval': 25}, saved['workflow']['snapshots'])
        self.assertEqual('not_prepared', saved['configuration']['preparation']['status'])
        _, prepared = self.prepare(record)
        control = folder / 'system/controlDict'
        before = control.read_bytes()
        self.assertIn(b'writeControl timeStep;', before)
        data['field_output']['enabled'] = False
        request = {'case_id': record['case_id'], 'expected_revision': prepared['revision'], 'request_id': 'disable-preview',
                   'action': {'kind': 'save_case_configuration', 'configuration': data}, 'preview': True}
        preview = self.call('POST', 'execute', request).json()
        self.assertNotIn('system/controlDict', [row['name'] for row in preview['changes']])
        request.update(preview=False, request_id='disable-save'); request['action']['preview_id'] = preview['preview_id']
        disabled = self.call('POST', 'execute', request).json()
        self.assertEqual('applied', disabled['status'], disabled)
        self.assertEqual(before, control.read_bytes())
        reopened = self.call('GET', f'cases/{record["case_id"]}').json()
        self.assertEqual({'enabled': False, 'interval': 25}, reopened['workflow']['snapshots'])
        self.assertEqual(0.001, reopened['configuration']['configuration']['parameters']['write_interval']['value'])
        self.assertEqual('stale', reopened['configuration']['preparation']['status'])
        self.prepare(disabled, unique=True)
        self.assertIn('writeControl runTime;', control.read_text())
        self.assertIn('writeInterval 0.001;', control.read_text())

    def test_field_output_preserves_manual_control_until_exact_hash_review(self):
        data = flow_configuration(); data['editor_origin'] = 'manual_box_v1'
        data['field_output'] = {'enabled': True, 'interval_steps': 25}
        record = self.draft('cadence-conflict', data); _, prepared = self.prepare(record)
        folder = self.cases / 'cadence-conflict'; control = folder / 'system/controlDict'
        control.write_text(control.read_text().replace('writeInterval 25;', 'writeInterval 73;'))
        before = control.read_bytes()
        request = self.request({**prepared, 'revision': case_access.revision(folder)}, request_id='cadence-conflict-preview')
        response = self.call('POST', 'execute', request)
        self.assertEqual(409, response.status_code, response.text)
        conflict = response.json()['detail']['files'][0]
        self.assertEqual('system/controlDict', conflict['name'])
        self.assertEqual(hashlib.sha256(before).hexdigest(), conflict['current_sha256'])
        self.assertEqual(before, control.read_bytes())
        request['action']['approved_overwrites'] = {'system/controlDict': conflict['current_sha256']}
        preview = self.call('POST', 'execute', request).json()
        request.update(preview=False, request_id='cadence-conflict-apply'); request['action']['preview_id'] = preview['preview_id']
        control.write_text(control.read_text().replace('writeInterval 73;', 'writeInterval 74;'))
        rejected = self.call('POST', 'execute', request)
        self.assertEqual(409, rejected.status_code)
        self.assertIn('writeInterval 74;', control.read_text())

    def test_field_output_native_adoption_preserves_seconds_and_rejects_mode_change(self):
        from core.native_value_adoption import plan
        data = flow_configuration(); data['editor_origin'] = 'manual_box_v1'
        data['field_output'] = {'enabled': True, 'interval_steps': 25}
        record = self.draft('cadence-adopt', data); self.prepare(record)
        folder = self.cases / 'cadence-adopt'; control = folder / 'system/controlDict'
        control.write_text(control.read_text().replace('writeInterval 25;', 'writeInterval 40;'))
        before = control.read_bytes()
        candidate, evidence, hashes = plan(folder)
        self.assertEqual(40, candidate.field_output.interval_steps)
        self.assertEqual(0.001, candidate.parameters['write_interval'].value)
        self.assertEqual('field_output.interval_steps', evidence['fields'][0]['name'])
        self.assertEqual(before, control.read_bytes())
        self.assertEqual(hashlib.sha256(before).hexdigest(), hashes['system/controlDict'])
        for text in (before.decode().replace('writeInterval 40;', 'writeInterval 2.5;'),
                     before.decode().replace('writeControl timeStep;', 'writeControl runTime;')):
            control.write_text(text)
            with self.assertRaises(Exception) as raised:
                plan(folder)
            self.assertIn('native_adoption_unsupported', str(raised.exception))
            self.assertEqual(text, control.read_text())

    def test_native_adoption_keeps_files_and_rechecks_review_hashes(self):
        from core.native_value_adoption import plan
        configuration = flow_configuration()
        configuration['editor_origin'] = 'manual_box_v1'
        case = self.draft('adopt', configuration)
        _, prepared = self.prepare(case)
        folder = self.cases / 'adopt'
        native = folder / '0/U'
        native.write_text(native.read_text().replace('(0.02 0 0)', '(0.027 0 0)'))
        candidate, evidence, hashes = plan(folder)
        self.assertEqual('review_required', evidence['status'])
        self.assertEqual([0.027, 0, 0], candidate.boundaries[0].parameters['velocity'].value)
        self.assertIn('0/U', hashes)
        revision = case_access.revision(folder)
        preview = self.call('POST', f'cases/{case["case_id"]}/native-adoption', {
            'expected_revision': revision, 'request_id': 'adopt-preview', 'preview': True})
        self.assertEqual(200, preview.status_code, preview.text)
        self.assertEqual('review_required', preview.json()['adoption']['status'])
        original = {name: hashlib.sha256((folder / name).read_bytes()).hexdigest() for name in hashes}
        apply = self.call('POST', f'cases/{case["case_id"]}/native-adoption', {
            'expected_revision': revision, 'request_id': 'adopt-apply', 'preview': False,
            'preview_id': preview.json()['preview_id']})
        self.assertEqual(200, apply.status_code, apply.text)
        self.assertEqual('applied', apply.json()['status'], apply.text)
        self.assertEqual(original, {name: hashlib.sha256((folder / name).read_bytes()).hexdigest() for name in hashes})
        saved = config.read_config(folder)
        self.assertEqual([0.027, 0, 0], saved.boundaries[0].parameters['velocity'].value)
        self.assertEqual('native_generated', preparation.preparation_status(folder, saved)['status'])

        native.write_text(native.read_text().replace('(0.027 0 0)', '(0.031 0 0)'))
        revision = case_access.revision(folder)
        preview = self.call('POST', f'cases/{case["case_id"]}/native-adoption', {
            'expected_revision': revision, 'request_id': 'adopt-stale-preview', 'preview': True}).json()
        native.write_text(native.read_text().replace('(0.031 0 0)', '(0.032 0 0)'))
        refused = self.call('POST', f'cases/{case["case_id"]}/native-adoption', {
            'expected_revision': revision, 'request_id': 'adopt-stale-apply', 'preview': False,
            'preview_id': preview['preview_id']})
        self.assertEqual(409, refused.status_code, refused.text)
        self.assertEqual([0.027, 0, 0], config.read_config(folder).boundaries[0].parameters['velocity'].value)

    def test_native_adoption_rejects_unknown_entries(self):
        configuration = flow_configuration()
        configuration['editor_origin'] = 'manual_box_v1'
        case = self.draft('adopt-unknown', configuration)
        self.prepare(case)
        native = self.cases / 'adopt-unknown' / '0/U'
        base = native.read_text()
        for index, content in enumerate((base + '\ncustomField 4;\n', base + '\n#include "extra"\n',
                                          base.replace('type fixedValue;', 'type codedFixedValue;'))):
            with self.subTest(index=index):
                native.write_text(content)
                revision = case_access.revision(self.cases / 'adopt-unknown')
                response = self.call('POST', f'cases/{case["case_id"]}/native-adoption', {
                    'expected_revision': revision, 'request_id': f'adopt-unknown-preview-{index}', 'preview': True})
                self.assertEqual(422, response.status_code, response.text)
                self.assertEqual('native_adoption_unsupported', response.json()['detail']['code'])

    def test_native_adoption_reads_control_mesh_physics_and_thermal_fields(self):
        from core.native_value_adoption import plan
        for name, original, edits, expected in (
            ('adopt-flow-fields', flow_configuration(), {
                'system/controlDict': [('endTime 0.002;', 'endTime 0.004;')],
                'constant/transportProperties': [('1e-06', '2e-06')],
                'system/blockMeshDict': [('(10 4 4)', '(8 4 4)')],
                '0/p': [('internalField uniform 0;', 'internalField uniform 0.5;')],
            }, {'end_time': 0.004, 'kinematic_viscosity': 2e-6, 'mesh_cells': [8, 4, 4], 'initial_pressure': 0.5}),
            ('adopt-thermal-fields', thermal_configuration(), {
                '0/T': [('internalField uniform 293;', 'internalField uniform 295;')],
                'constant/thermophysicalProperties': [('Cp 1005;', 'Cp 1006;')],
                '0/U': [('internalField uniform (0 0 0)', 'internalField uniform (0.025 0 0)')],
            }, {'initial_temperature': 295, 'specific_heat_cp': 1006, 'initial_velocity': [0.025, 0, 0]}),
        ):
            with self.subTest(name=name):
                original['editor_origin'] = 'manual_box_v1'
                case = self.draft(name, original)
                self.prepare(case, unique=True)
                folder = self.cases / name
                for path, replacements in edits.items():
                    file = folder / path
                    content = file.read_text()
                    for before, after in replacements:
                        self.assertIn(before, content)
                        content = content.replace(before, after)
                    file.write_text(content)
                candidate, review, _ = plan(folder)
                self.assertEqual('review_required', review['status'])
                for field, value in expected.items():
                    self.assertEqual(value, candidate.parameters[field].value)

    def test_native_adoption_guard_rejects_edit_during_settings_commit(self):
        from core.native_value_adoption import planned_writes, plan
        configuration = flow_configuration()
        configuration['editor_origin'] = 'manual_box_v1'
        case = self.draft('adopt-race', configuration)
        self.prepare(case)
        folder = self.cases / 'adopt-race'
        native = folder / '0/U'
        native.write_text(native.read_text().replace('(0.02 0 0)', '(0.027 0 0)'))
        candidate, _, hashes = plan(folder)
        files = planned_writes(folder, candidate, hashes)
        original = (folder / config.CONFIG_FILE).read_bytes()
        real_replace = config.replace_input
        def concurrent_edit(path, name, content):
            real_replace(path, name, content)
            if name == config.CONFIG_FILE:
                native.write_text(native.read_text().replace('(0.027 0 0)', '(0.031 0 0)'))
        with patch.object(config, 'replace_input', side_effect=concurrent_edit):
            with self.assertRaises(Exception):
                config.commit_files(folder, files, 'adopt-race-snapshot', hashes)
        self.assertEqual(original, (folder / config.CONFIG_FILE).read_bytes())
        self.assertIn('(0.031 0 0)', native.read_text())

    def test_teaching_channel_requires_a_reviewed_binding_before_preparation(self):
        from core import project_environment as env
        from core.case_deployment import DOCUMENT
        case = self.draft(configuration=dict(flow_configuration(), editor_origin='manual_box_v1', schema_version=2), bind=False)
        path = self.cases / 'flow'
        current = case_access.revision(path)
        url = f'cases/{case["case_id"]}/preparation'
        state = self.call('GET', url).json()
        self.assertEqual(state['environment']['status'], 'unbound')
        self.assertFalse(state['can_generate'])
        self.assertEqual(state['environment']['requirements']['application'], 'pimpleFoam')
        rejected = self.call('POST', 'execute', self.request(case))
        self.assertEqual(rejected.status_code, 409, rejected.text)
        self.assertIn('environment_required', rejected.text)
        self.assertEqual(case_access.revision(path), current)
        for name in (env.FILE, 'system/controlDict', 'system/blockMeshDict'):
            self.assertFalse((path / name).exists())
        remote = path / DOCUMENT
        remote.parent.mkdir(exist_ok=True)
        remote.write_text(json.dumps({'compute': {'mode': 'direct', 'host': 'remote'}}))
        with patch.object(preparation, 'runtime_evidence') as local:
            remote_state = self.call('GET', url).json()
            local.assert_not_called()
        self.assertEqual(remote_state['environment']['status'], 'remote_workbench_required')
        self.assertFalse(remote_state['can_generate'])
        remote.unlink()
        selection = env.Selection(runtime_id='fixture', capabilities=['native-flow'])
        preview = env.preview(path, selection)
        self.assertEqual(current, case_access.revision(path))
        saved = env.save(path, selection, env.document_revision(b''), current, preview['preview_hash'])
        self.assertTrue(self.call('GET', url).json()['can_generate'])
        self.assertFalse((path / 'system/controlDict').exists())
        self.prepare({**case, 'revision': saved['case_revision']}, unique=True)
        self.assertTrue((path / 'system/blockMeshDict').is_file())
        self.assertEqual(env.get(path)['setup']['status'], 'ready')
        self.assertFalse((path / 'constant/polyMesh').exists())

    def test_assessment_read_only_preserves_zero_and_explicit_selection(self):
        case = self.draft()
        before = case_access.revision(self.cases / 'flow')
        with patch('core.llm_providers.get_provider') as ai, patch('core.plugin_workspace.start_mesh_job') as mesh:
            response = self.call('GET', f'cases/{case["case_id"]}/preparation')
        self.assertEqual(200, response.status_code, response.text)
        result = response.json()
        self.assertTrue(result['can_generate'], result['findings'])
        self.assertNotIn('solver_profile', [q['field'] for q in result['questions']])
        self.assertFalse(any(f.get('field') == 'parameters.initial_pressure' for f in result['findings']))
        self.assertEqual(before, case_access.revision(self.cases / 'flow'))
        self.assertEqual('not_run', result['runtime_validation'])
        ai.assert_not_called(); mesh.assert_not_called()

    def test_native_adapter_bindings_are_immutable_and_explicit(self):
        from dataclasses import FrozenInstanceError
        expected = {
            'cht-two-layer-v1': (preparation.cht_plate.inputs, preparation.cht_plate.files),
            'simple-sst-backward-step-v1': (preparation.step_inputs, preparation.step_files),
            'pimple-laminar-box-v1': (preparation.pimple_inputs, preparation.pimple_files),
            'buoyant-perfect-gas-box-v1': (preparation.buoyant_inputs, preparation.buoyant_files),
        }
        self.assertEqual(set(expected), set(preparation.ADAPTERS))
        for name, (inputs, files) in expected.items():
            adapter = preparation.ADAPTERS[name]
            self.assertIs(inputs, adapter.inputs)
            self.assertIs(files, adapter.files)
            with self.assertRaises(FrozenInstanceError):
                adapter.files = lambda _: {}
        with self.assertRaises(TypeError):
            preparation.ADAPTERS['unimplemented'] = preparation.ADAPTERS['pimple-laminar-box-v1']

    def test_profile_data_cannot_add_executable_adapter_or_fall_back(self):
        data = preparation.profile_data()
        replacement = next(p for p in data.profiles if p.profile_id == 'pimpleFoam-v2206').model_copy(update={'adapter': 'not-an-executor'})
        data = data.model_copy(update={'profiles': [replacement]})
        with patch.object(preparation, 'profile_data', return_value=data):
            report = preparation.assess(config.Configuration.model_validate(flow_configuration()))
        self.assertFalse(report['selected_profile']['implemented'])
        self.assertFalse(report['can_generate'])
        self.assertIn('generator_not_implemented', [row['code'] for row in report['findings']])

    def test_missing_values_remain_unknown_and_no_tutorial_fallback(self):
        data = flow_configuration()
        data['parameters']['kinematic_viscosity'] = parameter(None, 'm2/s', 'unknown')
        original = copy.deepcopy(data)
        report = preparation.assess(config.Configuration.model_validate(data), index={'tutorials': []})
        self.assertFalse(report['can_generate'])
        self.assertEqual('no_matching_tutorial', report['reference_status'])
        self.assertIn('parameters.kinematic_viscosity', [f.get('field') for f in report['findings']])
        self.assertEqual(original, data)

    def test_no_reference_required_for_implemented_from_scratch_adapter(self):
        report = preparation.assess(config.Configuration.model_validate(flow_configuration()), index={'tutorials': []})
        self.assertTrue(report['can_generate'], report['findings'])
        self.assertEqual([], report['references'])
        self.assertFalse(report['rules']['qualified_to_run'])

    def test_low_speed_does_not_imply_constant_density(self):
        data = flow_configuration()
        data['intent']['velocity_scale'] = parameter(0.001, 'm/s')
        data['intent']['density_assumption'] = parameter(None, status='unknown')
        result = preparation.assess(config.Configuration.model_validate(data))
        self.assertFalse(result['can_generate'])
        self.assertIn('density_assumption', [q['field'] for q in result['questions']])

    def test_unsupported_models_profiles_and_generators_are_explicit(self):
        data = flow_configuration()
        data['intent']['moving_boundaries'] = parameter(True)
        report = preparation.assess(config.Configuration.model_validate(data))
        self.assertFalse(report['can_generate'])
        self.assertIn('unsupported_model_combination', [f['code'] for f in report['findings']])
        data['solver_profile'] = 'pimpleFoam-v9999'
        self.assertIn('unsupported_profile', [f['code'] for f in preparation.assess(config.Configuration.model_validate(data))['findings']])
        data = flow_configuration(); data['solver_profile'] = 'fm-firefoam-v2306'
        data['intent'].update(density_assumption=parameter('variable'), combustion=parameter(True), heat_transfer=parameter(True))
        report = preparation.assess(config.Configuration.model_validate(data))
        self.assertIn('generator_not_implemented', [f['code'] for f in report['findings']])
        self.assertFalse(report['can_generate'])

    def test_preview_then_apply_idempotency_and_persisted_native_readback(self):
        case = self.draft()
        before = case_access.revision(self.cases / 'flow')
        denied = self.call('POST', 'execute', self.request(case, preview=False))
        self.assertEqual(409, denied.status_code, denied.text)
        self.assertEqual(before, case_access.revision(self.cases / 'flow'))
        request, result = self.prepare(case)
        self.assertEqual(result, self.call('POST', 'execute', request).json())
        self.assertEqual(result, self.call('GET', 'requests/prepare-apply').json())
        document = self.call('GET', f'cases/{case["case_id"]}/configuration').json()
        self.assertEqual('native_generated', document['stage'])
        self.assertEqual('not_runtime_validated', document['qualification'])
        self.assertEqual('not_run', document['preparation']['runtime_validation'])
        self.assertIn('application pimpleFoam;', (self.cases / 'flow/system/controlDict').read_text())
        self.assertFalse((self.cases / 'flow/constant/polyMesh').exists())
        self.assertEqual(1, (self.cases / 'flow/0/U').read_text().count('boundary_xmin\n    {'))
        inspection = self.call('GET', f'cases/{case["case_id"]}/check').json()
        self.assertEqual('native_generated', inspection['preparation_stage'])
        self.assertFalse(inspection['overall']['qualified_to_run'])
        catalog = self.call('GET', 'catalog?case_id=' + case['case_id']).json()
        self.assertTrue(catalog['action_availability']['generate_blockmesh']['executable'])
        from core.blockmesh_import import assert_execution_allowed
        self.assertTrue(assert_execution_allowed(self.cases / 'flow')['safe_for_mvp'])
        with self.assertRaises(Exception):
            config.block_draft_execution(self.cases / 'flow')
        native = self.cases / 'flow/0/U'
        native.write_text(native.read_text() + '\n// external edit\n')
        with self.assertRaises(Exception):
            config.require_managed_blockmesh(self.cases / 'flow')
        from core.blockmesh_import import register_curated_case
        register_curated_case(self.cases / 'flow', template_id='workbench-mesh-smoke-v1')
        with self.assertRaises(Exception):
            assert_execution_allowed(self.cases / 'flow')
        stale = self.call('GET', 'catalog?case_id=' + case['case_id']).json()
        self.assertFalse(stale['action_availability']['generate_blockmesh']['executable'])

    def test_invalid_unit_bad_vector_and_component_not_silently_ignored(self):
        data = flow_configuration()
        data['parameters']['kinematic_viscosity']['unit'] = 'Pa s'
        data['boundaries'][0]['parameters']['velocity']['value'] = [1, 2]
        data['sprinklers'] = [{'name': 'head', 'parameters': {}}]
        report = preparation.assess(config.Configuration.model_validate(data))
        codes = {f['code'] for f in report['findings']}
        self.assertTrue({'unit_mismatch', 'invalid_input', 'component_not_supported_by_adapter'} <= codes)
        self.assertFalse(report['can_generate'])

    def test_ui_and_mcp_share_preview_and_exact_file_contract(self):
        case = self.draft()
        a = self.call('POST', 'execute', self.request(case)).json()
        b = self.call('POST', 'execute', self.request(case, request_id='ui-preview'), self.ui).json()
        self.assertEqual(a['changes'], b['changes'])
        self.assertEqual(a['preparation'], b['preparation'])
        self.assertEqual('not_executed', a['status'])

    def test_stale_revision_and_cross_case_preview_do_not_write(self):
        case = self.draft(); other = self.draft('second')
        preview = self.call('POST', 'execute', self.request(case)).json()
        request = self.request(other, preview=False, request_id='wrong-target',
                               action={'kind': 'prepare_case', 'preview_id': preview['preview_id']})
        self.assertEqual(409, self.call('POST', 'execute', request).status_code)
        request.update(expected_revision='0' * 64, request_id='stale')
        self.assertEqual(409, self.call('POST', 'execute', request).status_code)
        self.assertFalse((self.cases / 'second/system/controlDict').exists())

    def test_case_rule_change_and_native_edit_invalidate_preparation(self):
        case = self.draft(); self.prepare(case)
        directory = self.cases / 'flow'
        self.assertEqual('native_generated', config.read_document(directory)['preparation']['status'])
        p = directory / '0/U'; p.write_text(p.read_text().replace('(0 0 0)', '(1 0 0)'))
        self.assertEqual('stale', config.read_document(directory)['preparation']['status'])
        self.assertIn('0/U', config.read_document(directory)['preparation']['changed_inputs'])
        data = config.read_config(directory); data.parameters['kinematic_viscosity'].value = 2e-6
        (directory / config.CONFIG_FILE).write_text(config.encode(data))
        self.assertIn('configuration', config.read_document(directory)['preparation']['changed_inputs'])

    def test_nonowned_native_file_and_symlink_rejected(self):
        case = self.draft(); directory = self.cases / 'flow'
        (directory / 'system').mkdir(); (directory / 'system/controlDict').write_text('endTime 123;')
        case['revision'] = case_access.revision(directory)
        response = self.call('POST', 'execute', self.request(case))
        self.assertEqual(409, response.status_code, response.text)
        self.assertEqual('native_input_conflict', response.json()['detail']['code'])
        self.assertEqual('system/controlDict', response.json()['detail']['files'][0]['name'])
        self.assertIn('endTime 123;', response.json()['detail']['files'][0]['diff'])
        (directory / '0').symlink_to(self.case / '0')
        with self.assertRaises(Exception):
            config.safe_path(directory, '0/U')
        self.assertEqual('endTime 123;', (directory / 'system/controlDict').read_text())

    def test_external_native_edit_requires_exact_hash_confirmation(self):
        case = self.draft(); _, generated = self.prepare(case)
        directory = self.cases / 'flow'
        path = directory / 'system/controlDict'
        path.write_text(path.read_text().replace('endTime 0.002;', 'endTime 0.003;'))
        current = case_access.revision(directory)
        request = self.request({**generated, 'revision': current}, request_id='conflict-preview')
        response = self.call('POST', 'execute', request)
        self.assertEqual(409, response.status_code, response.text)
        detail = response.json()['detail']
        self.assertEqual('native_input_conflict', detail['code'])
        conflict = detail['files'][0]
        self.assertEqual('system/controlDict', conflict['name'])
        self.assertIn('endTime 0.003;', conflict['diff'])
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), conflict['current_sha256'])
        self.assertIn('endTime 0.003;', path.read_text())
        request['action']['approved_overwrites'] = {conflict['name']: conflict['current_sha256']}
        path.write_text(path.read_text().replace('endTime 0.003;', 'endTime 0.004;'))
        request['expected_revision'] = case_access.revision(directory)
        rejected = self.call('POST', 'execute', request)
        self.assertEqual(409, rejected.status_code, rejected.text)
        self.assertIn('endTime 0.004;', path.read_text())
        fresh = rejected.json()['detail']['files'][0]
        request['expected_revision'] = case_access.revision(directory)
        request['action']['approved_overwrites'] = {fresh['name']: fresh['current_sha256']}
        preview = self.call('POST', 'execute', request).json()
        self.assertEqual('not_executed', preview['status'])
        request.update(preview=False, request_id='conflict-apply')
        request['action']['preview_id'] = preview['preview_id']
        applied = self.call('POST', 'execute', request).json()
        self.assertEqual('applied', applied['status'], applied)
        self.assertIn('endTime 0.002;', path.read_text())

    def test_failed_native_validation_has_no_case_mutation(self):
        case = self.draft(); before = case_access.revision(self.cases / 'flow')
        with patch.object(preparation, 'validate_native', return_value={'status': 'failed'}):
            response = self.call('POST', 'execute', self.request(case))
        self.assertEqual(422, response.status_code)
        self.assertEqual('native_dictionary_validation_failed', response.json()['detail']['code'])
        self.assertEqual(before, case_access.revision(self.cases / 'flow'))

    def test_changed_generator_cannot_apply_old_preview(self):
        case = self.draft(); preview = self.call('POST', 'execute', self.request(case)).json()
        original = preparation.pimple_files
        def changed(configuration):
            files = original(configuration); files['system/controlDict'] += '\n// policy update\n'; return files
        adapters = {**preparation.ADAPTERS, 'pimple-laminar-box-v1':
                    preparation.NativeAdapter(preparation.pimple_inputs, changed)}
        with patch.object(preparation, 'ADAPTERS', adapters):
            response = self.call('POST', 'execute', self.request(case, request_id='changed-policy', preview=False,
                action={'kind': 'prepare_case', 'preview_id': preview['preview_id']}))
        self.assertEqual(409, response.status_code, response.text)
        self.assertEqual('preparation_preview_stale', response.json()['detail']['code'])
        self.assertFalse((self.cases / 'flow/system/controlDict').exists())

    def test_renamed_boundaries_and_geometry_are_data_not_case_basename(self):
        data = flow_configuration()
        data['geometry'].update(domain_min_m=[2, 3, 4], domain_max_m=[4, 3.4, 4.5])
        for b in data['boundaries']:
            b['name'] = 'custom_' + b['target']
        files = preparation.pimple_files(config.Configuration.model_validate(data))
        self.assertIn('(2 3 4)', files['system/blockMeshDict'])
        self.assertIn('custom_xmin\n    {', files['0/U'])
        self.assertNotIn('boundary_xmin', files['0/U'])
        self.assertNotIn('smallPool', ''.join(files.values()))

    def test_boundary_duplicates_obstacle_and_empty_errors(self):
        data = flow_configuration()
        data['geometry']['boxes'] = [{'name':'obstacle', 'position_m':[0,0,0], 'size_m':[0.1,0.1,0.1]}]
        data['boundaries'][0]['target'] = 'xmax'
        data['boundaries'][2]['parameters']['role'] = parameter('empty')
        _, findings = preparation.pimple_inputs(config.Configuration.model_validate(data))
        self.assertTrue({'boundary_coverage', 'obstacle_meshing_not_supported', 'empty_requires_paired_single_layer_z'}
                        <= {f['code'] for f in findings})

    def test_unauthorized_read_invalid_id_and_consistency(self):
        case = self.draft()
        route = f'cases/{case["case_id"]}/preparation'
        self.assertEqual(403, self.call('GET', route, headers={'Authorization': 'Bearer invalid'}).status_code)
        self.assertEqual(404, self.call('GET', 'cases/not-a-case/preparation').status_code)
        original = preparation.assess
        def change(data):
            report = original(data)
            path = self.cases / 'flow' / config.CONFIG_FILE
            path.write_text(path.read_text() + '\n')
            return report
        with patch.object(preparation, 'assess', side_effect=change):
            self.assertEqual(409, self.call('GET', route).status_code)

    def test_buoyant_preview_apply_and_readback_preserve_explicit_thermal_inputs(self):
        case = self.draft('warm_room', thermal_configuration())
        assessed = self.call('GET', f'cases/{case["case_id"]}/preparation').json()
        self.assertTrue(assessed['can_generate'], assessed['findings'])
        self.assertEqual('buoyantPimpleFoam-v2206', assessed['selected_profile']['profile_id'])
        _, applied = self.prepare(case)
        readback = self.call('GET', f'cases/{case["case_id"]}/configuration').json()
        self.assertEqual(applied['revision'], readback['revision'])
        self.assertEqual('native_generated', readback['stage'])
        case_path = self.cases / 'warm_room'
        self.assertIn('application buoyantPimpleFoam;', (case_path / 'system/controlDict').read_text())
        self.assertIn('value uniform 323;', (case_path / '0/T').read_text())
        self.assertIn('molWeight 28.97;', (case_path / 'constant/thermophysicalProperties').read_text())
        self.assertFalse((case_path / 'constant/transportProperties').exists())
        self.assertEqual('buoyantPimpleFoam', json.loads((case_path / config.META_FILE).read_text())['workflow']['solverConfig']['application'])

    def test_buoyant_requires_thermal_parameters_and_distinguishes_pressure_units(self):
        data = thermal_configuration()
        data['parameters']['specific_heat_cp'] = parameter(None, 'J/(kg K)', 'unknown')
        data['parameters']['initial_pressure']['unit'] = 'm2/s2'
        data['boundaries'][0]['parameters'].pop('thermal_condition')
        result = preparation.assess(config.Configuration.model_validate(data), index={'tutorials': []})
        self.assertFalse(result['can_generate'])
        fields = {r.get('field') for r in result['findings']}
        self.assertTrue({'parameters.specific_heat_cp', 'parameters.initial_pressure',
                         'boundaries.boundary_xmin.parameters.thermal_condition'} <= fields)
        self.assertIsNone(data['parameters']['specific_heat_cp']['value'])

    def test_buoyant_model_and_physical_invalidity_never_fall_back(self):
        data = thermal_configuration()
        data['parameters']['radiation_model'] = parameter('fvDOM')
        data['parameters']['specific_heat_cp'] = parameter(100, 'J/(kg K)')
        data['parameters']['reference_cell'] = parameter(99999, '1')
        result = preparation.assess(config.Configuration.model_validate(data))
        self.assertFalse(result['can_generate'])
        self.assertTrue({'invalid_input', 'nonpositive_ideal_gas_cv', 'pressure_reference_cell_outside_mesh'} <= {r['code'] for r in result['findings']})

    def test_buoyant_open_boundary_has_explicit_hydrostatic_and_backflow_contract(self):
        data = thermal_configuration(True)
        files = preparation.buoyant_files(config.Configuration.model_validate(data))
        self.assertIn('type prghPressure;\n        rho rho;\n        p uniform 101325;', files['0/p_rgh'])
        self.assertIn('type inletOutlet;\n        inletValue uniform 293;', files['0/T'])
        self.assertNotIn('pRefCell', files['system/fvSolution'])
        self.assertNotIn('nu [', ''.join(files.values()))
        data['boundaries'][1]['parameters']['backflow_temperature'] = parameter(None, 'K', 'unknown')
        with self.assertRaises(ValueError):
            preparation.buoyant_files(config.Configuration.model_validate(data))

    def test_real_reference_cache_enters_endpoint_and_receipt_then_detects_staleness(self):
        from core import tutorial_evidence as evidence
        source = self.root / 'reference'
        (source / 'sample/system').mkdir(parents=True)
        control = source / 'sample/system/controlDict'
        control.write_text('FoamFile { class dictionary; object controlDict; }\napplication pimpleFoam; endTime 123;')
        root = evidence.TutorialRoot('test-source', source, 'openfoam-com', 'v2206')
        cache = self.root / 'reference-cache'
        evidence.publish_reference_cache(evidence.build_index([root]), cache)
        with patch.object(evidence.settings, 'prepfoam_tutorial_evidence_dir', str(cache)), \
                patch.object(evidence, 'configured_roots', return_value=[root]):
            case = self.draft()
            assessment = self.call('GET', f'cases/{case["case_id"]}/preparation').json()
            self.assertEqual('candidates_found', assessment['reference_status'])
            self.assertEqual('current', assessment['references'][0]['source_review']['status'])
            self.prepare(case)
            receipt = json.loads((self.cases / 'flow' / preparation.RECEIPT).read_text())
            self.assertEqual(assessment['references'], receipt['references'])
            self.assertNotIn('123', (self.cases / 'flow/system/controlDict').read_text())
            control.write_text(control.read_text().replace('123', '456'))
            state = config.read_document(self.cases / 'flow')['preparation']
            self.assertEqual('stale', state['status'])
            self.assertIn('reference_evidence', state['changed_inputs'])

    def test_reference_changed_after_preview_rejects_apply_without_case_writes(self):
        from core import tutorial_evidence as evidence
        source = self.root / 'reference'
        (source / 'sample/system').mkdir(parents=True)
        control = source / 'sample/system/controlDict'
        control.write_text('application pimpleFoam; endTime 123;')
        root = evidence.TutorialRoot('test-source', source, 'openfoam-com', 'v2206')
        cache = self.root / 'reference-cache'
        evidence.publish_reference_cache(evidence.build_index([root]), cache)
        with patch.object(evidence.settings, 'prepfoam_tutorial_evidence_dir', str(cache)), \
                patch.object(evidence, 'configured_roots', return_value=[root]):
            case = self.draft()
            request = self.request(case)
            preview = self.call('POST', 'execute', request).json()
            self.assertIn('preview_id', preview, preview)
            before = case_access.revision(self.cases / 'flow')
            control.write_text('application pimpleFoam; endTime 456;')
            request.update(preview=False, request_id='apply-stale-reference')
            request['action']['preview_id'] = preview['preview_id']
            response = self.call('POST', 'execute', request)
            self.assertEqual(409, response.status_code, response.text)
            self.assertEqual('preparation_preview_stale', response.json()['detail']['code'])
            self.assertEqual(before, case_access.revision(self.cases / 'flow'))
            self.assertFalse((self.cases / 'flow' / preparation.RECEIPT).exists())

    def test_incomplete_reference_is_review_candidate_not_verified_receipt_pin(self):
        from core import tutorial_evidence as evidence
        source = self.root / 'reference'
        (source / 'sample/system').mkdir(parents=True)
        (source / 'sample/system/controlDict').write_text('application pimpleFoam;\n#include "$MISSING/input"\n')
        root = evidence.TutorialRoot('test-source', source, 'openfoam-com', 'v2206')
        cache = self.root / 'reference-cache'
        evidence.publish_reference_cache(evidence.build_index([root]), cache)
        with patch.object(evidence.settings, 'prepfoam_tutorial_evidence_dir', str(cache)), \
                patch.object(evidence, 'configured_roots', return_value=[root]):
            case = self.draft()
            assessment = self.call('GET', f'cases/{case["case_id"]}/preparation').json()
            self.assertEqual('review_required', assessment['reference_status'])
            self.assertTrue(assessment['can_generate'])
            self.prepare(case)
            receipt = json.loads((self.cases / 'flow' / preparation.RECEIPT).read_text())
            self.assertEqual([], receipt['references'])
            self.assertEqual(1, len(receipt['reference_candidates']))
            state = config.read_document(self.cases / 'flow')['preparation']
            self.assertEqual('native_generated', state['status'])
            self.assertEqual('review_required', state['reference_status'])
            self.assertFalse(state['qualified_to_run'])


class InstallationEvidenceTests(unittest.TestCase):
    def test_installation_version_and_libraries_not_solver_name_only(self):
        from dataclasses import replace
        profile = next(p for p in preparation.profile_data().profiles if p.profile_id == 'pimpleFoam-v2206')
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for directory in ('etc', 'META-INFO', 'platforms/testOpt/bin', 'platforms/testOpt/lib'):
                (root / directory).mkdir(parents=True)
            (root / 'etc/bashrc').write_text('')
            (root / 'META-INFO/api-info').write_text('api=2306\n')
            binary = root / 'platforms/testOpt/bin/pimpleFoam'; binary.write_text('fixture'); binary.chmod(0o700)
            preset = replace(preparation.get_solver(profile.profile_id), bashrc=str(root / 'etc/bashrc'))
            with patch.object(preparation, 'get_solver', return_value=preset):
                result = preparation.runtime_evidence(profile)
                self.assertIn('installed_release_mismatch', result['reasons'])
                self.assertIn('required_library_missing', result['reasons'])
                (root / 'META-INFO/api-info').write_text('api=2206\n')
                for name in profile.required_libraries:
                    (root / 'platforms/testOpt/lib' / name).write_text('fixture')
                result = preparation.runtime_evidence(profile)
                self.assertEqual('installation_observed', result['status'])
                self.assertEqual('not_checked', result['loadability'])


@unittest.skipUnless(os.environ.get('PREPFOAM_RUN_OPENFOAM_INTEGRATION') == '1', 'opt-in installed OpenFOAM; isolated syntax and bounded two-step flow tests')
class NativeParserIntegrationTests(unittest.TestCase):
    def test_two_buoyant_domains_closed_and_open_with_real_heat_equation(self):
        profile = preparation.get_solver('buoyantPimpleFoam-v2206')
        evidence_root = os.environ.get('PREPFOAM_NATIVE_EVIDENCE_DIR')
        if evidence_root:
            root = Path(tempfile.mkdtemp(prefix='buoyant-native-', dir=evidence_root))
        else:
            temporary = tempfile.TemporaryDirectory(prefix='buoyant-native-')
            self.addCleanup(temporary.cleanup); root = Path(temporary.name)
        summaries = []
        for number in range(2):
            data = thermal_configuration(open_ends=bool(number))
            if number:
                data['geometry'].update(domain_min_m=[2, -1, 3], domain_max_m=[2.8, -0.6, 3.6])
                data['parameters']['reference_height'] = parameter(3, 'm')
                data['parameters']['mesh_cells'] = parameter([12, 5, 6], '1')
                data['parameters']['specific_heat_cp'] = parameter(1010, 'J/(kg K)')
                for boundary in data['boundaries']:
                    boundary['name'] = 'other_' + boundary['target']
                    if boundary['target'] == 'zmin':
                        boundary['parameters']['temperature'] = parameter(333, 'K')
            configuration = config.Configuration.model_validate(data)
            report = preparation.assess(configuration)
            self.assertTrue(report['can_generate'], report['findings'])
            files = preparation.buoyant_files(configuration)
            validation = preparation.validate_native(files, profile.key)
            self.assertEqual('passed', validation['status'], validation)
            case = root / f'heat_{number}'; case.mkdir()
            for name, content in files.items():
                path = case / name; path.parent.mkdir(parents=True, exist_ok=True); path.write_text(content)
            logs = {}
            for command, options in (('blockMesh', []), ('checkMesh', ['-allGeometry', '-allTopology']), ('buoyantPimpleFoam', [])):
                proc = subprocess.run(['bash', '-c', 'unset DESTDIR; source "$1" "" >/dev/null 2>&1 || exit; '
                    'cd "$2" || exit; ulimit -t 20; shift 2; exec "$@"', 'thermal-smoke', profile.bashrc, str(case), command, *options],
                    cwd=case, text=True, capture_output=True, timeout=30)
                (case / f'log.{command}').write_text(proc.stdout + proc.stderr)
                self.assertEqual(0, proc.returncode, f'{case} {command}: {proc.stdout[-5000:]} {proc.stderr[-2000:]}')
                self.assertNotIn('FOAM FATAL', proc.stdout + proc.stderr)
                logs[command] = proc.stdout
            self.assertIn('Mesh OK.', logs['checkMesh'])
            self.assertIn('Time = 0.002', logs['buoyantPimpleFoam'])
            temperature = (case / '0.002/T').read_text()
            match = re.search(r'internalField\s+nonuniform\s+List<scalar>\s+\d+\s*\((.*?)\)', temperature, re.S)
            self.assertIsNotNone(match, temperature[:1000])
            values = [float(v) for v in match[1].split()]
            self.assertGreater(max(values), 293)
            self.assertGreaterEqual(min(values), 292)
            self.assertLess(max(values), 334)
            summaries.append({'case': case.name, 'profile': profile.key, 'final_time_s': 0.002,
                'cells': int(re.search(r'cells:\s+(\d+)', logs['checkMesh'])[1]),
                'temperature_min_K': min(values), 'temperature_max_K': max(values),
                'strict_check_mesh': 'passed', 'native_parser': validation,
                'configuration_fingerprint': preparation.fingerprint(configuration),
                'purpose': 'bounded heat-equation startup; not a converged engineering prediction'})
        (root / 'verification.json').write_text(json.dumps(summaries, indent=2) + '\n')
        if evidence_root:
            print(f'Buoyant preparation evidence: {root}')

    def test_generated_dictionaries_native_syntax(self):
        files = preparation.pimple_files(config.Configuration.model_validate(flow_configuration()))
        result = preparation.validate_native(files, 'pimpleFoam-v2206')
        self.assertEqual('passed', result['status'], result)

    def test_two_independent_domains_mesh_and_two_solver_steps(self):
        profile = preparation.get_solver('pimpleFoam-v2206')
        evidence_root = os.environ.get('PREPFOAM_NATIVE_EVIDENCE_DIR')
        if evidence_root:
            root = Path(tempfile.mkdtemp(prefix='pimple-native-', dir=evidence_root))
        else:
            temporary = tempfile.TemporaryDirectory(prefix='pimple-native-')
            self.addCleanup(temporary.cleanup); root = Path(temporary.name)
        summaries = []
        for number in range(2):
            data = flow_configuration()
            if number:
                data['geometry'].update(domain_min_m=[2, 3, 4], domain_max_m=[4, 3.4, 4.5])
                data['parameters']['mesh_cells'] = parameter([14, 6, 4], '1')
                data['parameters']['kinematic_viscosity'] = parameter(2e-6, 'm2/s')
                for b in data['boundaries']:
                    b['name'] = 'second_' + b['target']
            case = root / f'flow_{number}'; case.mkdir()
            configuration = config.Configuration.model_validate(data)
            for name, content in preparation.pimple_files(configuration).items():
                path = case / name; path.parent.mkdir(parents=True, exist_ok=True); path.write_text(content)
            logs = {}
            for command, options in (('blockMesh', []), ('checkMesh', ['-allGeometry', '-allTopology']), ('pimpleFoam', [])):
                proc = subprocess.run(['bash', '-c', 'unset DESTDIR; source "$1" "" >/dev/null 2>&1 || exit; '
                    'cd "$2" || exit; ulimit -t 20; shift 2; exec "$@"', 'native-smoke', profile.bashrc, str(case), command, *options],
                    cwd=case, text=True, capture_output=True, timeout=30)
                (case / f'log.{command}').write_text(proc.stdout + proc.stderr)
                self.assertEqual(0, proc.returncode, f'{command}: {proc.stdout[-4000:]} {proc.stderr[-2000:]}')
                self.assertNotIn('FOAM FATAL', proc.stdout + proc.stderr)
                logs[command] = proc.stdout
            self.assertIn('Mesh OK.', logs['checkMesh'])
            self.assertIn('Time = 0.002', logs['pimpleFoam'])
            self.assertTrue((case / '0.002/U').is_file())
            summary = {'case': case.name, 'cells': int(re.search(r'cells:\s+(\d+)', logs['checkMesh'])[1]),
                       'strict_check_mesh': 'passed', 'solver': 'pimpleFoam-v2206', 'final_time_s': 0.002,
                       'configuration_fingerprint': preparation.fingerprint(configuration),
                       'purpose': 'bounded two-step adapter startup; not physical validation'}
            summaries.append(summary)
        (root / 'verification.json').write_text(json.dumps(summaries, indent=2) + '\n')
        if evidence_root:
            print(f'Native preparation evidence: {root}')


if __name__ == '__main__':
    unittest.main()
