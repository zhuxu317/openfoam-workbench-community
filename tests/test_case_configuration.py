from __future__ import annotations
import hashlib
import io
import json
import os
import shutil
import zipfile
from pathlib import Path
import unittest
from unittest.mock import patch

from tests import test_codex_bridge as helpers
from core import case_configuration as config, case_access


class ConfigurationTests(unittest.TestCase):
    setUp = helpers.CodexBridgeTests.setUp
    pair = helpers.CodexBridgeTests.pair
    call = helpers.CodexBridgeTests.call

    def create(self, name='draft', **extra):
        response = self.call('POST', 'cases', {'name': name, 'request_id': 'create-' + name, 'preset': 'blank', **extra})
        self.assertEqual(200, response.status_code, response.text)
        self.assertEqual('applied', response.json()['status'], response.text)
        return response.json()

    def request(self, record, configuration=None, **kwargs):
        return {'case_id': record['case_id'], 'expected_revision': record['revision'], 'request_id': 'save-one',
                'action': {'kind': 'save_case_configuration', 'configuration': configuration or {'schema_version': 1}}, **kwargs}

    def contents(self, case):
        return {p.relative_to(case).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in case.rglob('*') if p.is_file()}

    def test_cad_boundary_sets_preview_save_and_geometry_revision_guards(self):
        record = self.create('surface-roles')
        case = self.cases / 'surface-roles'
        source = Path(__file__).resolve().parents[1] / 'examples/tutorial-projects/car-aero-tutorial/case/geometry'
        shutil.copytree(source,case/'geometry')
        record['revision'] = case_access.revision(case)
        boundary = {'set_id':'body_wall','name':'Car','geometry_revision':'r000001','face_ids':['car_body:face:0000'],'role':'wall'}
        data = {'schema_version':2,'geometry_boundary_sets':[boundary]}
        baseline = self.contents(case)
        preview = self.call('POST','execute',{**self.request(record,data,preview=True),'request_id':'surface-preview'})
        self.assertEqual(200,preview.status_code,preview.text)
        self.assertEqual(baseline,self.contents(case))
        applied = self.call('POST','execute',self.request(record,data))
        self.assertEqual(200,applied.status_code,applied.text)
        opened = self.call('GET',f'cases/{record["case_id"]}')
        self.assertEqual(200,opened.status_code,opened.text)
        saved = opened.json()
        self.assertEqual([boundary],saved['configuration']['configuration']['geometry_boundary_sets'])
        for name,digest in baseline.items():
            if name.startswith('geometry/'):
                self.assertEqual(digest,self.contents(case)[name])
        self.assertFalse((case/'0').exists())
        self.assertFalse((case/'constant/polyMesh').exists())
        current = {**record,'revision':saved['revision']}
        bad = {**data,'geometry_boundary_sets':[{**boundary,'face_ids':['missing:face']}]}
        rejected = self.call('POST','execute',{**self.request(current,bad),'request_id':'bad-face'})
        self.assertEqual(422,rejected.status_code,rejected.text)
        shutil.copytree(case/'geometry/revisions/r000001',case/'geometry/revisions/r000002')
        manifest_path=case/'geometry/revisions/r000002/manifest.json'
        manifest=json.loads(manifest_path.read_text());manifest['revision']='r000002'
        manifest_path.write_text(json.dumps(manifest))
        active=json.loads((case/'geometry/active.json').read_text());active['revision']='r000002'
        (case/'geometry/active.json').write_text(json.dumps(active))
        current['revision'] = case_access.revision(case)
        stale = self.call('POST','execute',{**self.request(current,{**data,'geometry_boundary_sets':[{**boundary,'role':'inlet'}]}),'request_id':'stale-face'})
        self.assertEqual(409,stale.status_code,stale.text)
        retained = self.call('POST','execute',{**self.request(current,{**data,'notes':['retain old revision for review']}),'request_id':'keep-stale'})
        self.assertEqual(200,retained.status_code,retained.text)

    def test_cad_boundary_sets_reject_ambiguous_and_managed_targets(self):
        row = {'set_id':'wall','name':'Wall','geometry_revision':'r000001','face_ids':['car:face:0'],'role':'wall'}
        config.Configuration.model_validate({'schema_version':2,'geometry_boundary_sets':[row]})
        for data in (
            {'schema_version':1,'geometry_boundary_sets':[]},
            {'schema_version':2,'geometry_boundary_sets':[{**row,'face_ids':['car:face:0','car:face:0']}]},
            {'schema_version':2,'geometry_boundary_sets':[row,{**row,'set_id':'other'}]},
            {'schema_version':2,'geometry_boundary_sets':[{**row,'geometry_revision':'../bad'}]},
            {'schema_version':2,'editor_origin':'manual_box_v1','geometry_boundary_sets':[row]},
        ):
            with self.subTest(data=data),self.assertRaises(ValueError):
                config.Configuration.model_validate(data)
        self.assertNotIn('geometry_boundary_sets',config.Configuration().model_dump())

    def test_execution_settings_preview_save_readback_and_conflict(self):
        record = self.create('resources')
        case = self.cases / 'resources'
        data = {'schema_version': 2, 'run_execution': {'target': 'hpc', 'cpu_processes': 8,
                'double_precision': True, 'gpu_enabled': False, 'working_directory': '/scratch/case'}}
        baseline = self.contents(case)
        preview = self.call('POST', 'execute', {**self.request(record, data, preview=True), 'request_id': 'preview-resource'})
        self.assertEqual(200, preview.status_code, preview.text)
        self.assertEqual(baseline, self.contents(case))
        saved = self.call('POST', 'execute', self.request(record, data))
        self.assertEqual(200, saved.status_code, saved.text)
        opened = self.call('GET', f'cases/{record["case_id"]}').json()
        self.assertEqual(data['run_execution'], opened['configuration']['configuration']['run_execution'])
        self.assertEqual(data['run_execution'], opened['workflow']['runExecution'])
        after = self.contents(case)
        self.assertFalse((case / 'system/controlDict').exists())
        stale = self.call('POST', 'execute', {**self.request(record, data), 'request_id': 'stale-resource'})
        self.assertEqual(409, stale.status_code, stale.text)
        self.assertEqual(after, self.contents(case))
        meta = json.loads((case / config.META_FILE).read_text())
        meta['workflow']['geometry'] = {'nodes': 24, 'params': {'mesh_pending': False, 'studio_revision': 'r000002'}}
        meta['workflow']['configurationStatus'] = {'saved': True, 'mesh': 'unchanged_geometry'}
        (case / config.META_FILE).write_text(json.dumps(meta))
        request = self.request({**record, 'revision': case_access.revision(case)},
            {**data, 'run_execution': {**data['run_execution'], 'cpu_processes': 2}})
        request['request_id'] = 'resource-only-update'
        update = self.call('POST', 'execute', request)
        self.assertEqual(200, update.status_code, update.text)
        result = json.loads((case / config.META_FILE).read_text())['workflow']
        self.assertEqual(meta['workflow']['geometry'], result['geometry'])
        self.assertEqual(meta['workflow']['configurationStatus'], result['configurationStatus'])

    def test_execution_settings_strict_schema_and_old_cases(self):
        self.assertNotIn('run_execution', config.Configuration.model_validate({'schema_version': 2}).model_dump())
        record = self.create('invalid-resources')
        case = self.cases / 'invalid-resources'
        baseline = self.contents(case)
        for index, invalid in enumerate(({'cpu_processes': 0}, {'cpu_processes': 129}, {'cpu_processes': True},
            {'cpu_processes': 1.5}, {'cpu_processes': '2'}, {'target': 'shell'}, {'gpu_enabled': 'yes'},
            {'working_directory': 'a\nb'}, {'command': 'run'})):
            request = self.request(record, {'schema_version': 2, 'run_execution': invalid})
            request['request_id'] = f'invalid-resource-{index}'
            response = self.call('POST', 'execute', request)
            self.assertEqual(422, response.status_code, response.text)
            self.assertEqual(baseline, self.contents(case))

    def test_external_file_observation_and_precommit_conflict(self):
        from core import interaction_sessions
        record = self.create('editor-input')
        case = self.cases / 'editor-input'
        _, initial = interaction_sessions.observe(record['case_id'])
        target = case / 'system/editor-note'
        target.parent.mkdir(exist_ok=True)
        target.write_text('external edit\n')
        _, changed = interaction_sessions.observe(record['case_id'])
        self.assertGreater(changed['sequence'], initial['sequence'])
        self.assertIn('system/editor-note', changed['changed_files'])
        self.assertEqual(changed['input_change_origin'], 'external_or_untracked')
        replacement = case / 'system/.editor-note.swap'; replacement.write_text('atomic replacement\n')
        os.replace(replacement, target)
        _, replaced = interaction_sessions.observe(record['case_id'])
        self.assertIn('system/editor-note', replaced['changed_files'])
        target.unlink()
        _, deleted = interaction_sessions.observe(record['case_id'])
        self.assertIn('system/editor-note', deleted['changed_files'])
        results = case / '1.0'; results.mkdir()
        (results / 'T').write_text('solver result\n')
        _, ignored = interaction_sessions.observe(record['case_id'])
        self.assertEqual(deleted['sequence'], ignored['sequence'])
        first = case / 'system/first'; first.write_text('before\n')
        second = case / 'system/second'; second.write_text('before\n')
        replace = config.replace_input
        def concurrent_save(folder, name, content):
            replace(folder, name, content)
            if name == 'system/first':
                second.write_text('saved by editor\n')
        with patch.object(config, 'replace_input', side_effect=concurrent_save):
            with self.assertRaises(Exception):
                config.commit_files(case, {'system/first': 'generated\n', 'system/second': 'generated\n'}, 'conflict-test')
        self.assertEqual(first.read_text(), 'before\n')
        self.assertEqual(second.read_text(), 'saved by editor\n')

    def test_ren2017_example_has_explicit_nonphysical_groups(self):
        from scripts.ren2017_configuration_example import configuration
        sample = configuration()
        checked = config.Configuration.model_validate(sample)
        self.assertEqual(2, checked.schema_version)
        self.assertEqual([36, 36], [len(group.member_ids) for group in checked.geometry_groups])
        self.assertEqual({'CardboardBodies', 'PalletBodies'}, {group.group_id for group in checked.geometry_groups})
        self.assertEqual(['group:CardboardBodies', 'group:PalletBodies'], [item.target for item in checked.materials])
        self.assertTrue(all(box.name in {item for group in checked.geometry_groups for item in group.member_ids}
                            for box in checked.geometry.boxes))
        self.assertTrue(all(ignitor.parameters['position'].value is None for ignitor in checked.ignitors))

    def test_blank_creation_idempotency_query_and_identity(self):
        request = {'name': 'draft', 'request_id': 'create-draft', 'preset': 'blank'}
        a = self.create(); b = self.call('POST', 'cases', request)
        self.assertEqual(a, b.json())
        self.assertEqual(a, self.call('GET', 'requests/create-draft').json())
        self.assertEqual(409, self.call('POST', 'cases', {**request, 'name': 'different'}).status_code)
        self.assertNotEqual(self.record['case_id'], a['case_id'])
        self.assertFalse((self.cases / 'draft/system/controlDict').exists())

    def test_native_export_is_revision_bound_and_contains_only_standard_inputs(self):
        record = self.create('native-export')
        case = self.cases / 'native-export'
        (case / '0').mkdir(exist_ok=True)
        (case / 'system').mkdir(exist_ok=True)
        (case / 'constant').mkdir(exist_ok=True)
        (case / '0/U').write_text('internalField uniform (0 0 0);\n')
        (case / 'system/controlDict').write_text('application pimpleFoam;\n')
        (case / 'constant/transportProperties').write_text('nu 1e-6;\n')
        (case / 'LICENSES').mkdir()
        (case / 'LICENSES/OpenFOAM-v2206-COPYING').write_text('Fixture license text\n')
        (case / 'README.md').write_text('Tutorial source and adaptations\n')
        (case / 'log.solver').write_text('not an input')
        current = case_access.revision(case)
        url = f'cases/{record["case_id"]}/native-export?expected_revision={current}'
        response = self.call('GET', url)
        self.assertEqual(200, response.status_code, response.text)
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            self.assertEqual(['0/U', 'constant/transportProperties', 'system/controlDict',
                              'LICENSES/OpenFOAM-v2206-COPYING', 'README.md'], archive.namelist())
            self.assertEqual((case / '0/U').read_bytes(), archive.read('0/U'))
        (case / 'system/controlDict').write_text('application buoyantPimpleFoam;\n')
        self.assertEqual(409, self.call('GET', url).status_code)
        (case / 'constant/link').symlink_to(case / '0/U')
        current = case_access.revision(case)
        self.assertEqual(403, self.call('GET', f'cases/{record["case_id"]}/native-export?expected_revision={current}').status_code)

    def test_unknown_zero_provenance_and_persisted_readback(self):
        record = self.create()
        data = {'schema_version': 1, 'materials': [{'name': 'wood', 'parameters': {
            'conductivity': {'value': None, 'status': 'unknown', 'unit': 'W/(m K)'},
            'offset': {'value': 0, 'status': 'user', 'unit': 'm'}}}]}
        request = self.request(record, data)
        response = self.call('POST', 'execute', request)
        self.assertEqual('applied', response.json()['status'], response.text)
        persisted = self.call('GET', f'cases/{record["case_id"]}/configuration').json()
        self.assertIsNone(persisted['configuration']['materials'][0]['parameters']['conductivity']['value'])
        self.assertEqual(0, persisted['configuration']['materials'][0]['parameters']['offset']['value'])
        self.assertEqual(response.json(), self.call('POST', 'execute', request).json())
        other = {**request, 'action': {'kind': 'save_case_configuration', 'configuration': {'schema_version': 1}}}
        self.assertEqual(409, self.call('POST', 'execute', other).status_code)
        self.assertEqual(persisted['configuration'], json.loads((self.cases / 'draft' / config.CONFIG_FILE).read_text()))
        self.assertNotIn('geometry_groups', persisted['configuration'])

    def test_solver_selection_is_versioned_without_native_generation(self):
        record = self.create('solver-selection')
        case = self.cases / 'solver-selection'
        legacy = {'schema_version': 2, 'solver_profile': 'fm-firefoam-v2306'}
        old = config.Configuration.model_validate(legacy)
        self.assertNotIn('solver_selection', old.model_dump(mode='json'))
        self.assertNotIn('editor_origin', old.model_dump(mode='json'))
        self.assertEqual(config.encode(old), config.encode(old.model_dump(mode='json')))
        saved = self.call('POST', 'execute', self.request(record, legacy))
        self.assertEqual(200, saved.status_code, saved.text)
        baseline = (case / config.CONFIG_FILE).read_bytes()
        self.assertNotIn(b'solver_selection', baseline)
        self.assertEqual(baseline, config.encode(config.read_config(case)).encode())

        selected = {**legacy, 'solver_selection': {
            'capability_bundle': 'fm-charring-rack', 'fire_phase': 'free_burn'}}
        request = {'case_id': record['case_id'], 'expected_revision': saved.json()['revision'],
            'request_id': 'select-solver', 'action': {'kind': 'save_case_configuration', 'configuration': selected}}
        applied = self.call('POST', 'execute', request)
        self.assertEqual(200, applied.status_code, applied.text)
        self.assertEqual('applied', applied.json()['status'])
        reopened = self.call('GET', f'cases/{record["case_id"]}/configuration').json()
        self.assertEqual(selected['solver_selection'], reopened['configuration']['solver_selection'])
        self.assertEqual('fm-firefoam-v2306', reopened['configuration']['solver_profile'])
        metadata = json.loads((case / '.viscfd_metadata.json').read_text())
        self.assertEqual('free_burn', metadata['workflow']['solverConfig']['fire_phase'])
        self.assertFalse((case / 'system/controlDict').exists())
        self.assertNotIn('passed', json.dumps(reopened['configuration']))
        self.assertEqual(applied.json(), self.call('POST', 'execute', request).json())

        cleared = self.call('POST', 'execute', {'case_id': record['case_id'],
            'expected_revision': applied.json()['revision'], 'request_id': 'clear-solver-bundle',
            'action': {'kind': 'save_case_configuration', 'configuration': {**legacy,
                'solver_selection': {'capability_bundle': None, 'fire_phase': None}}}})
        self.assertEqual(200, cleared.status_code, cleared.text)
        cleared_config = self.call('GET', f'cases/{record["case_id"]}/configuration').json()['configuration']
        self.assertNotIn('solver_selection', cleared_config)
        self.assertNotIn(b'solver_selection', (case / config.CONFIG_FILE).read_bytes())
        cleared_workflow = json.loads((case / '.viscfd_metadata.json').read_text())['workflow']['solverConfig']
        self.assertNotIn('capability_bundle', cleared_workflow)
        self.assertNotIn('fire_phase', cleared_workflow)

    def test_empty_manual_box_domain_does_not_create_openscad_source(self):
        record = self.create('manual-domain')
        case = self.cases / 'manual-domain'
        data = {'schema_version': 2, 'editor_origin': 'manual_box_v1', 'solver_profile': 'pimpleFoam-v2206',
            'geometry': {'domain_min_m': [0, 0, 0], 'domain_max_m': [1, 0.2, 0.2], 'boxes': []}}
        request = self.request(record, data)
        preview = self.call('POST', 'execute', {**request, 'preview': True, 'request_id': 'manual-preview'})
        self.assertEqual(200, preview.status_code, preview.text)
        self.assertNotIn('freeform.scad', [change['name'] for change in preview.json()['changes']])
        self.assertEqual('blockmesh_domain', preview.json()['geometry']['status'])
        saved = self.call('POST', 'execute', request)
        self.assertEqual('applied', saved.json()['status'], saved.text)
        self.assertFalse((case / 'freeform.scad').exists())
        state = self.call('GET', f'cases/{record["case_id"]}').json()
        self.assertEqual('blockmesh', state['workflow']['geometry']['params']['source'])
        self.assertEqual([], state['workflow']['geometry']['params']['modules'])

    def test_solver_selection_invalid_and_stale_revision_do_not_write(self):
        record = self.create('solver-invalid')
        case = self.cases / 'solver-invalid'
        valid = {'schema_version': 2, 'solver_profile': 'fm-firefoam-v2306',
            'solver_selection': {'capability_bundle': 'fm-charring-rack', 'fire_phase': 'startup'}}
        baseline = self.contents(case)
        for index, selection in enumerate((
            {'capability_bundle': 'not-a-bundle', 'fire_phase': 'startup'},
            {'capability_bundle': None, 'fire_phase': 'free_burn'},
            {'capability_bundle': 'fm-charring-rack', 'fire_phase': 'not-a-phase'},
        )):
            request = {'case_id': record['case_id'], 'expected_revision': record['revision'],
                'request_id': f'invalid-selection-{index}', 'action': {'kind': 'save_case_configuration',
                'configuration': {**valid, 'solver_selection': selection}}}
            self.assertEqual(422, self.call('POST', 'execute', request).status_code)
            self.assertEqual(baseline, self.contents(case))
        selected = self.call('POST', 'execute', {'case_id': record['case_id'],
            'expected_revision': record['revision'], 'request_id': 'valid-selection',
            'action': {'kind': 'save_case_configuration', 'configuration': valid}})
        self.assertEqual(200, selected.status_code)
        after = self.contents(case)
        stale = self.call('POST', 'execute', {'case_id': record['case_id'],
            'expected_revision': record['revision'], 'request_id': 'stale-selection',
            'action': {'kind': 'save_case_configuration', 'configuration': {**valid, 'notes': ['changed']}}})
        self.assertEqual(409, stale.status_code)
        self.assertEqual(after, self.contents(case))

    def test_device_object_identity_roundtrip_and_duplicate_rejection(self):
        record = self.create()
        data = {'schema_version': 2, 'sprinklers': [{'name': 'Head_A', 'object_id': 'sprinklers_01',
            'parameters': {'position': {'value': [0, 0, 0], 'unit': 'm', 'status': 'user'}}}],
            'ignitors': [{'name': 'Pilot_A', 'object_id': 'ignitors_01',
            'parameters': {'position': {'value': None, 'unit': 'm', 'status': 'unknown'}}}]}
        saved = self.call('POST', 'execute', self.request(record, data))
        self.assertEqual('applied', saved.json()['status'], saved.text)
        persisted = self.call('GET', f'cases/{record["case_id"]}/configuration').json()['configuration']
        self.assertEqual('sprinklers_01', persisted['sprinklers'][0]['object_id'])
        self.assertEqual('ignitors_01', persisted['ignitors'][0]['object_id'])
        renamed = {**persisted, 'sprinklers': [{**persisted['sprinklers'][0], 'name': 'Renamed_head'}]}
        self.assertEqual('sprinklers_01', config.Configuration.model_validate(renamed).sprinklers[0].object_id)
        invalid = {**renamed, 'ignitors': [{**persisted['ignitors'][0], 'object_id': 'sprinklers_01'}]}
        before = self.contents(self.cases / 'draft')
        response = self.call('POST', 'execute', {'case_id': record['case_id'],
            'expected_revision': saved.json()['revision'], 'request_id': 'duplicate-object-id',
            'action': {'kind': 'save_case_configuration', 'configuration': invalid}})
        self.assertEqual(422, response.status_code)
        self.assertEqual(before, self.contents(self.cases / 'draft'))

    def test_versioned_body_groups_roundtrip_without_creating_physical_patches(self):
        record = self.create()
        data = {'schema_version': 2, 'geometry': {'domain_min_m': [0, 0, 0],
            'domain_max_m': [4, 4, 4], 'boxes': [
                {'name': 'Carton_1', 'position_m': [0, 0, 0], 'size_m': [1, 1, 1], 'purpose': 'visual'},
                {'name': 'Pallet_1', 'position_m': [2, 0, 0], 'size_m': [1, 1, 0.2], 'purpose': 'visual'}]},
            'geometry_groups': [
                {'group_id': 'Cartons', 'name': 'Cartons', 'member_ids': ['Carton_1'], 'semantic_role': 'commodity'},
                {'group_id': 'Pallets', 'name': 'Pallets', 'member_ids': ['Pallet_1'], 'semantic_role': 'commodity'}],
            'ignitors': [{'name': 'Pilot_1', 'parameters': {'position': {'value': None, 'unit': 'm', 'status': 'unknown'}}}],
            'sprinklers': [{'name': 'Head_1', 'parameters': {'position': {'value': [1, 1, 3], 'unit': 'm', 'status': 'example'}}}]}
        request = self.request(record, data)
        with patch.object(config, 'geometry_preview', return_value={'status': 'validated_preview'}):
            preview = self.call('POST', 'execute', {**request, 'preview': True, 'request_id': 'preview-groups'}).json()
        request['action']['preview_id'] = preview['preview_id']
        applied = self.call('POST', 'execute', request)
        self.assertEqual('applied', applied.json()['status'], applied.text)
        state = self.call('GET', f'cases/{record["case_id"]}').json()
        self.assertEqual(data['geometry_groups'], state['configuration']['configuration']['geometry_groups'])
        self.assertEqual(data['geometry_groups'], state['workflow']['managedGeometryGroups'])
        self.assertEqual('Cartons', state['workflow']['geometry']['params']['modules'][0]['group_id'])
        self.assertEqual('Pallets', state['workflow']['geometry']['params']['modules'][1]['group_id'])
        self.assertEqual(2, len(state['workflow']['geometry']['patches']))  # Legacy visual list only.
        from core.case_check import _patch_catalog
        self.assertEqual([], _patch_catalog(self.cases / 'draft'))
        self.assertEqual('configuration_draft', self.call('GET', f'cases/{record["case_id"]}/check').json()['preparation_stage'])

    def test_groups_reject_unknown_duplicate_and_legacy_fields_before_writing(self):
        record = self.create()
        base = {'schema_version': 2, 'geometry': {'domain_min_m': [0, 0, 0], 'domain_max_m': [2, 2, 2],
            'boxes': [{'name': 'Box', 'position_m': [0, 0, 0], 'size_m': [1, 1, 1]}]}}
        before = self.contents(self.cases / 'draft')
        invalid = [
            {**base, 'geometry_groups': [{'group_id': 'Other', 'name': 'Other', 'member_ids': ['Missing']}]},
            {**base, 'geometry_groups': [{'group_id': 'A', 'name': 'A', 'member_ids': ['Box']},
                {'group_id': 'B', 'name': 'B', 'member_ids': ['Box']}]},
            {**base, 'schema_version': 1, 'geometry_groups': []},
            {**base, 'materials': [{'name': 'Wood', 'target': 'group:Missing'}]},
        ]
        for index, candidate in enumerate(invalid):
            request = self.request(record, candidate, request_id=f'invalid-group-{index}', preview=True)
            self.assertEqual(422, self.call('POST', 'execute', request).status_code)
        self.assertEqual(before, self.contents(self.cases / 'draft'))

    def test_device_intent_preview_does_not_require_openscad_when_geometry_unchanged(self):
        record = self.create()
        first = {'schema_version': 2, 'geometry': {'domain_min_m': [0, 0, 0], 'domain_max_m': [2, 2, 2],
            'boxes': [{'name': 'Box', 'position_m': [0, 0, 0], 'size_m': [1, 1, 1]}]}}
        request = self.request(record, first)
        with patch.object(config, 'geometry_preview', return_value={'status': 'validated_preview'}):
            preview = self.call('POST', 'execute', {**request, 'preview': True, 'request_id': 'initial-preview'}).json()
        request['action']['preview_id'] = preview['preview_id']
        applied = self.call('POST', 'execute', request).json()
        self.assertEqual('applied', applied['status'])
        second = {**first, 'sprinklers': [{'name': 'Sprinkler_1', 'parameters': {
            'position': {'value': None, 'unit': 'm', 'status': 'unknown'}}}]}
        device = {'case_id': record['case_id'], 'expected_revision': applied['revision'], 'request_id': 'device-preview',
                  'action': {'kind': 'save_case_configuration', 'configuration': second}, 'preview': True}
        with patch.object(config, 'geometry_preview') as render:
            response = self.call('POST', 'execute', device)
            render.assert_not_called()
        self.assertEqual(200, response.status_code, response.text)
        self.assertEqual('unchanged_geometry', response.json()['geometry']['status'])
        device.update(request_id='device-save', preview=False)
        device['action']['preview_id'] = response.json()['preview_id']
        saved = self.call('POST', 'execute', device).json()
        self.assertEqual('applied', saved['status'])
        loaded = self.call('GET', f'cases/{record["case_id"]}/configuration').json()
        self.assertEqual('Sprinkler_1', loaded['configuration']['sprinklers'][0]['name'])
        self.assertIsNone(loaded['configuration']['sprinklers'][0]['parameters']['position']['value'])
        self.assertEqual('Box', self.call('GET', f'cases/{record["case_id"]}').json()['workflow']['geometry']['params']['modules'][0]['name'])

    def test_blank_configuration_is_loadable_without_claiming_mesh(self):
        from api import case as case_api
        self.create()
        (self.cases / 'unrelated-empty-directory').mkdir()
        with patch.object(case_api, 'CASES_ROOT', self.cases):
            listed = case_api.list_loadable_cases()['cases']
        draft = next(item for item in listed if item['name'] == 'draft')
        self.assertEqual('configuration-draft', draft['mesh_kind'])
        self.assertFalse(draft['has_results'])
        self.assertNotIn('unrelated-empty-directory', [item['name'] for item in listed])

    def test_declared_multi_region_case_is_listed_and_requires_every_regional_mesh(self):
        import gzip
        from api import case as case_api
        case = self.cases / 'thermal'
        (case / 'system').mkdir(parents=True)
        (case / 'system/controlDict').write_text('application chtMultiRegionSimpleFoam;\n')
        (case / 'constant').mkdir()
        (case / 'constant/regionProperties').write_text('regions (fluid (air) solid (plate));\n')
        orphan = self.cases / 'not-a-case/constant'
        orphan.mkdir(parents=True)
        (orphan / 'regionProperties').write_text('regions (fluid (air));\n')
        with patch.object(case_api, 'CASES_ROOT', self.cases):
            cases = {row['name']: row for row in case_api.list_loadable_cases()['cases']}
            self.assertIn('thermal', cases)
            self.assertNotIn('not-a-case', cases)
            self.assertFalse(cases['thermal']['has_results'])
            self.assertEqual('multi-region', cases['thermal']['mesh_kind'])
            request = case_api.LoadRequest(case_path=str(case))
            for region in ('air', 'plate'):
                mesh = case / 'constant' / region / 'polyMesh'
                mesh.mkdir(parents=True)
                for field in ('points', 'faces', 'owner', 'neighbour', 'boundary'):
                    (mesh / field).write_text('0\n(\n)\n')
                status = case_api.load_case(request).workflow_patch['caseStatus']
                self.assertEqual(region == 'plate', status['has_mesh'])
                self.assertEqual(region == 'plate', status['regional_mesh_only'])
                self.assertEqual(region == 'plate', status['has_geometry'])
                self.assertEqual([], status['mesh_boundary_patches'])
            (mesh / 'owner').unlink()
            self.assertFalse(case_api.load_case(request).workflow_patch['caseStatus']['has_mesh'])
            (mesh / 'owner.gz').write_bytes(gzip.compress(b'0\n(\n)\n'))
            self.assertTrue(case_api.load_case(request).workflow_patch['caseStatus']['has_mesh'])
            (case / 'log.checkMesh').write_text('Mesh stats air\n    cells: 160\nMesh stats plate\n    cells: 160\n')
            (case / 'constant/air/polyMesh/owner').write_text('note "nCells:160";\n')
            (mesh / 'owner.gz').write_bytes(gzip.compress(b'note "nCells:160";\n'))
            workflow = case_api.load_case(request).workflow_patch
            self.assertEqual(320, workflow['caseStatus']['mesh_cells'])
            self.assertEqual(320, workflow['geometry']['tets'])
            root_mesh = case / 'constant/polyMesh'
            root_mesh.mkdir()
            (root_mesh / 'points').write_text('0\n(\n)\n')
            with_root = case_api.load_case(request).workflow_patch['caseStatus']
            self.assertTrue(with_root['has_mesh'])
            self.assertFalse(with_root['regional_mesh_only'])
            (root_mesh / 'points').unlink()
            (mesh / 'owner.gz').write_bytes(gzip.compress(b'0\n(\n)\n'))
            self.assertEqual(0, case_api.load_case(request).workflow_patch['caseStatus']['mesh_cells'])
            (case / 'constant/regionProperties').write_text('// no literal region list\n')
            self.assertFalse(case_api.load_case(request).workflow_patch['caseStatus']['has_mesh'])

    def test_case_load_does_not_expose_orphan_boundary_file_as_generated_mesh(self):
        from api import case as case_api
        self.create()
        case = self.cases / 'draft'
        mesh = case / 'constant' / 'polyMesh'; mesh.mkdir(parents=True)
        (mesh / 'boundary').write_text('1\n(\nrealWall\n{\n type wall;\n nFaces 1;\n startFace 0;\n}\n)\n')
        with patch.object(case_api, 'CASES_ROOT', self.cases):
            incomplete = case_api.load_case(case_api.LoadRequest(case_path=str(case)))
        self.assertEqual([], incomplete.workflow_patch['caseStatus']['mesh_boundary_patches'])
        for name in ('points', 'faces', 'owner'):
            (mesh / name).write_text('0\n(\n)\n')
        with patch.object(case_api, 'CASES_ROOT', self.cases):
            present = case_api.load_case(case_api.LoadRequest(case_path=str(case)))
        self.assertEqual([{'name': 'realWall', 'mesh_patch_type': 'wall'}],
                         present.workflow_patch['caseStatus']['mesh_boundary_patches'])

    def test_case_load_reports_exact_saved_field_conditions_without_inferred_role(self):
        from api import case as case_api
        self.create('native-bc')
        case = self.cases / 'native-bc'
        mesh = case / 'constant' / 'polyMesh'; mesh.mkdir(parents=True)
        (mesh / 'boundary').write_text('2\n(\nfloor\n{ type wall; nFaces 1; startFace 0; }\n'
                                       'ceiling\n{ type patch; nFaces 1; startFace 1; }\n)\n')
        for name in ('points', 'faces', 'owner'):
            (mesh / name).write_text('0\n(\n)\n')
        initial = case / '0'; initial.mkdir()
        (initial / 'U').write_text('FoamFile\n{\nclass volVectorField;\n}\n'
                                   'boundaryField\n{\nfloor\n{\ntype fixedValue;\nvalue uniform (0 0 0);\n}\n'
                                   'ceiling\n{\ntype pressureInletOutletVelocity;\n}\n}\n')
        (initial / 'T').write_text('FoamFile\n{\nclass volScalarField;\n}\n'
                                   'boundaryField\n{\nfloor\n{\ntype fixedValue;\nvalue uniform 293.15;\n}\n'
                                   'ceiling\n{\ntype inletOutlet;\n}\n}\n')
        with patch.object(case_api, 'CASES_ROOT', self.cases):
            loaded = case_api.load_case(case_api.LoadRequest(case_path=str(case)))
        status = loaded.workflow_patch['caseStatus']
        self.assertEqual({'type': 'inletOutlet', 'source': '0/T'},
                         status['native_boundary_conditions']['ceiling']['T'])
        self.assertEqual({'type': 'fixedValue', 'source': '0/U'},
                         status['native_boundary_conditions']['floor']['U'])
        self.assertNotIn('semantic_role', status['mesh_boundary_patches'][1])

    def test_saved_draft_hydrates_stale_workflow_without_creating_mesh_patches(self):
        from api import case as case_api
        record = self.create('stale-draft')
        case = self.cases / 'stale-draft'
        draft = config.Configuration.model_validate({
            'schema_version': 2,
            'geometry': {'domain_min_m': [0, 0, 0], 'domain_max_m': [2, 2, 2],
                         'boxes': [{'name': 'Carton', 'position_m': [0, 0, 0],
                                    'size_m': [1, 1, 1], 'purpose': 'visual'}]},
            'geometry_groups': [{'group_id': 'CardboardBodies', 'name': 'Cardboard',
                                 'member_ids': ['Carton'], 'semantic_role': 'cardboard'}],
            'materials': [{'name': 'Cardboard', 'target': 'group:CardboardBodies'}],
            'ignitors': [{'name': 'Ignitor_1'}],
            'sprinklers': [{'name': 'Sprinkler_1'}],
            'monitors': [{'name': 'Monitor_1'}],
        })
        (case / config.CONFIG_FILE).write_text(config.encode(draft))
        metadata = case / config.META_FILE
        old = json.loads(metadata.read_text())
        old['workflow']['geometry'] = {'case_path': str(case), 'patches': ['Carton'],
                                       'params': {'source': 'openscad', 'modules': [
                                           {'name': 'Carton', 'entity_id': 'Carton', 'role': 'visual'}]}}
        metadata.write_text(json.dumps(old))
        with patch.object(case_api, 'CASES_ROOT', self.cases):
            loaded = case_api.load_case(case_api.LoadRequest(case_path=str(case)))
        self.assertEqual(1, len(loaded.workflow_patch['configurationDraft']['sprinklers']))
        self.assertEqual(1, len(loaded.workflow_patch['configurationDraft']['monitors']))
        self.assertEqual('CardboardBodies', loaded.workflow_patch['managedGeometryGroups'][0]['group_id'])
        self.assertEqual([], loaded.workflow_patch['caseStatus']['mesh_boundary_patches'])
        state = self.call('GET', f'cases/{record["case_id"]}').json()
        self.assertEqual(1, len(state['workflow']['configurationDraft']['ignitors']))
        self.assertEqual('CardboardBodies', state['workflow']['managedGeometryGroups'][0]['group_id'])
        self.assertFalse(state['has_mesh'])

    def test_invalid_revision_and_parameter_fail_without_writes(self):
        record = self.create(); before = self.contents(self.cases / 'draft')
        for request in (self.request(record, expected_revision='0'*64), self.request(record, {'schema_version': 3}),
                        self.request(record, {'parameters': {'x': {'value': 2, 'status': 'paper'}}})):
            self.assertIn(self.call('POST', 'execute', request).status_code, (409, 422))
        self.assertEqual(before, self.contents(self.cases / 'draft'))

    def test_geometry_requires_matching_preview_and_no_nested_ai(self):
        record = self.create()
        data = {'geometry': {'domain_min_m': [0,0,0], 'domain_max_m': [4,4,4],
            'boxes': [{'name': 'Box', 'position_m': [0,0,0], 'size_m': [1,1,1]}]}}
        request = self.request(record, data)
        self.assertEqual(409, self.call('POST', 'execute', request).status_code)
        before = self.contents(self.cases / 'draft')
        with patch.object(config, 'geometry_preview', return_value={'status': 'validated_preview'}) as render:
            preview = self.call('POST', 'execute', {**request, 'preview': True, 'request_id': 'preview'}).json()
            render.assert_called_once()
        self.assertEqual(before, self.contents(self.cases / 'draft'))
        request['action']['preview_id'] = preview['preview_id']
        self.assertEqual('applied', self.call('POST', 'execute', request).json()['status'])
        self.assertIn('module Box()', (self.cases / 'draft/freeform.scad').read_text())
        state = self.call('GET', f'cases/{record["case_id"]}').json()
        self.assertEqual('Box', state['workflow']['geometry']['params']['modules'][0]['name'])

    def test_geometry_failure_is_diagnostic_not_ai_repair(self):
        from core.config import settings
        import subprocess
        draft = config.Configuration(geometry={'domain_min_m':[0,0,0], 'domain_max_m':[2,2,2],
            'boxes':[{'name':'Box','position_m':[0,0,0],'size_m':[1,1,1]}]})
        with patch('core.llm_providers.get_provider') as ai, patch.object(config.shutil, 'which', return_value='/fake'), \
             patch.object(config.subprocess, 'run', return_value=subprocess.CompletedProcess([], 1, '', 'ERROR: broken')):
            with self.assertRaises(Exception) as caught:
                config.geometry_preview(draft)
            self.assertEqual('geometry_preview_failed', caught.exception.detail['code'])
            ai.assert_not_called()

    def test_input_preview_snapshot_and_readonly_check(self):
        record = self.create()
        request = self.request(record, action={'kind': 'edit_case_inputs', 'files': {'system/controlDict': 'application blockMesh;\nendTime 3;\n'}}, preview=True)
        preview = self.call('POST', 'execute', request).json()
        applied = {**request, 'request_id': 'apply-files', 'preview': False,
                   'action': {**request['action'], 'preview_id': preview['preview_id']}}
        result = self.call('POST', 'execute', applied).json()
        self.assertEqual('applied', result['status'], result)
        snapshot = self.call('GET', f'cases/{record["case_id"]}/snapshots/{result["operation_id"]}').json()
        self.assertIsNone(snapshot['before']['system/controlDict'])
        before = self.contents(self.cases / 'draft')
        with patch('core.llm_providers.get_provider') as ai, patch('core.plugin_workspace.start_mesh_job') as mesh:
            check = self.call('GET', f'cases/{record["case_id"]}/check')
            self.assertEqual(200, check.status_code, check.text)
            self.assertEqual('configuration_draft', check.json()['preparation_stage'])
            ai.assert_not_called(); mesh.assert_not_called()
        self.assertEqual(before, self.contents(self.cases / 'draft'))

    def test_paths_code_metadata_and_symlink_rejected(self):
        record = self.create(); case = self.cases / 'draft'
        (case / 'system').symlink_to(self.case / 'system')
        record['revision'] = case_access.revision(case)
        source = self.contents(self.case)
        for name in ('../escape', '/tmp/escape', '.prepfoam_configuration.json', 'system/controlDict', 'constant/polyMesh/points', 'Allrun', '0/U.py'):
            request = self.request(record, action={'kind':'edit_case_inputs', 'files':{name:'a 1;'}}, preview=True)
            self.assertEqual(403, self.call('POST', 'execute', request).status_code, name)
        request = self.request(record, action={'kind':'edit_case_inputs','files':{'0/U':'#codeStream { code evil; }'}}, preview=True)
        self.assertEqual(422, self.call('POST', 'execute', request).status_code)
        self.assertEqual(source, self.contents(self.case))

    def test_multifile_failure_compensates_and_does_not_claim_success(self):
        record = self.create(); before = self.contents(self.cases / 'draft')
        request = self.request(record, action={'kind':'edit_case_inputs', 'files':{'system/controlDict':'endTime 3;', '0/T':'internalField uniform 300;'}}, preview=True)
        preview = self.call('POST', 'execute', request).json()
        request.update(request_id='apply', preview=False); request['action']['preview_id'] = preview['preview_id']
        actual = config.replace_input; count = 0
        def fail_second(*args):
            nonlocal count
            count += 1
            if count == 2: raise OSError('injected disk failure')
            return actual(*args)
        with patch.object(config, 'replace_input', side_effect=fail_second):
            response = self.call('POST', 'execute', request)
        self.assertEqual('failed', response.json()['status'], response.text)
        self.assertEqual(before, self.contents(self.cases / 'draft'))

    def test_clone_excludes_mesh_results_metadata_identity_and_source_unchanged(self):
        (self.case / '1').mkdir(); (self.case / '1/T').write_text('result')
        (self.case / 'constant/polyMesh').mkdir(parents=True); (self.case / 'constant/polyMesh/points').write_text('mesh')
        (self.case / 'processor0').mkdir(); (self.case / 'processor0/log').write_text('private')
        before = self.contents(self.case)
        self.create('copy', preset='clone-inputs', source_case_id=self.record['case_id'], source_revision=case_access.revision(self.case))
        copy = self.cases / 'copy'
        self.assertEqual((self.case / 'system/controlDict').read_bytes(), (copy / 'system/controlDict').read_bytes())
        self.assertFalse((copy / '1').exists()); self.assertFalse((copy / 'processor0').exists()); self.assertFalse((copy / 'constant/polyMesh').exists())
        self.assertEqual(before, self.contents(self.case))

    def test_example_copy_keeps_region_mesh_inputs_but_not_results_or_validation(self):
        (self.case / 'LICENSES').mkdir()
        (self.case / 'LICENSES/OpenFOAM-v2206-COPYING').write_text('Fixture license text\n')
        (self.case / 'README.md').write_text('Tutorial source and adaptations\n')
        (self.case / config.CONFIG_FILE).write_text(config.encode(config.Configuration(solver_profile='pimpleFoam-v2206')))
        (self.case / 'constant/polyMesh').mkdir(parents=True)
        (self.case / 'constant/polyMesh/points').write_text('gas mesh')
        (self.case / 'constant/cardboardRegion/polyMesh').mkdir(parents=True)
        (self.case / 'constant/cardboardRegion/polyMesh/points').write_text('region mesh')
        (self.case / '0/cardboardRegion').mkdir(parents=True)
        (self.case / '0/cardboardRegion/T').write_text('initial field')
        (self.case / '0.0001').mkdir()
        (self.case / '0.0001/T').write_text('solved field')
        (self.case / 'postProcessing').mkdir()
        (self.case / 'postProcessing/log').write_text('old validation')
        before = self.contents(self.case)
        request = {'name': 'example_copy', 'request_id': 'example-copy', 'preset': 'clone-inputs',
                   'source_case_id': self.record['case_id'], 'source_revision': case_access.revision(self.case),
                   'include_mesh': True}
        copied = self.call('POST', 'cases', request).json()
        self.assertEqual('applied', copied['status'], copied)
        self.assertEqual('copied_unverified', copied['copy_policy']['mesh'])
        self.assertEqual('not_inherited', copied['copy_policy']['runtime_validation'])
        target = self.cases / 'example_copy'
        for name in ('constant/polyMesh/points', 'constant/cardboardRegion/polyMesh/points',
                     '0/cardboardRegion/T', 'system/controlDict', 'LICENSES/OpenFOAM-v2206-COPYING', 'README.md'):
            self.assertEqual((self.case / name).read_bytes(), (target / name).read_bytes())
        self.assertFalse((target / '0.0001').exists())
        self.assertFalse((target / 'postProcessing').exists())
        self.assertEqual('configuration_draft', config.read_document(target)['stage'])
        self.assertEqual('pimpleFoam-v2206', json.loads((target / config.META_FILE).read_text())['workflow']['solverConfig']['profile'])
        self.assertEqual(before, self.contents(self.case))
        self.assertEqual(copied, self.call('POST', 'cases', request).json())

    def test_cross_case_preview_reuse_and_scope_denied(self):
        record = self.create(); other = self.create('other')
        request = self.request(record, action={'kind':'edit_case_inputs', 'files':{'system/controlDict':'endTime 3;'}}, preview=True)
        preview = self.call('POST', 'execute', request).json()
        request.update(case_id=other['case_id'], expected_revision=other['revision'], preview=False, request_id='apply')
        request['action']['preview_id'] = preview['preview_id']
        self.assertEqual(409, self.call('POST', 'execute', request).status_code)
        self.assertEqual(404, self.call('GET', 'cases/not-granted/configuration').status_code)
        self.assertEqual(403, self.call('POST', 'execute', request, headers={'Authorization':'Bearer invalid'}).status_code)

    def test_geometry_clone_rebuilds_complete_viewer_contract(self):
        record = self.create()
        data = {'geometry': {'domain_min_m': [-1,-2,0], 'domain_max_m': [4,5,6],
            'boxes': [{'name': 'Cardboard', 'position_m': [0,0,0], 'size_m': [1,2,3]}]}}
        request = self.request(record, data)
        with patch.object(config, 'geometry_preview', return_value={'status': 'validated_preview'}):
            preview = self.call('POST', 'execute', {**request, 'preview': True, 'request_id': 'preview'}).json()
        request['action']['preview_id'] = preview['preview_id']
        applied = self.call('POST', 'execute', request).json()
        self.assertEqual('applied', applied['status'])
        source = self.cases / 'draft'
        before = self.contents(source)
        copy = self.create('geometry_copy', preset='clone-inputs', source_case_id=record['case_id'],
                           source_revision=applied['revision'])
        state = self.call('GET', f'cases/{copy["case_id"]}').json()
        workflow = state['workflow']; geometry = workflow['geometry']
        self.assertEqual('geometry_copy', workflow['caseName'])
        self.assertEqual('geometry_copy', geometry['case_name'])
        self.assertEqual(str(self.cases / 'geometry_copy'), geometry['case_path'])
        self.assertEqual([5,7,6], geometry['domain'])
        self.assertEqual([1,2,3], geometry['stack'])
        self.assertEqual(['Cardboard'], geometry['patches'])
        self.assertEqual('quick', geometry['params']['preview_mode'])
        self.assertEqual({'min':[0,0,0], 'max':[1,2,3]}, geometry['params']['preview_bounds'])
        self.assertTrue(geometry['params']['mesh_pending'])
        self.assertEqual(0, geometry['nodes'])
        self.assertEqual(before, self.contents(source))

    def test_managed_draft_mesh_rejected_and_catalog_availability(self):
        record = self.create()
        request = self.request(record, action={'kind':'generate_blockmesh'}, confirm=True)
        self.assertEqual(409, self.call('POST','execute', request).status_code)
        catalog = self.call('GET', 'catalog?case_id=' + record['case_id']).json()
        self.assertEqual('configuration_not_prepared', catalog['action_availability']['generate_blockmesh']['reason'])
        self.assertTrue(catalog['action_availability']['save_case_configuration']['executable'])
        self.assertIn('geometry_groups', catalog['configuration_schema']['properties'])
        for action in ('add_sprinkler', 'add_burner_source'):
            self.assertFalse(catalog['action_availability'][action]['implemented'])
            self.assertEqual('executor_not_exposed', catalog['action_availability'][action]['reason'])
        self.assertFalse(catalog['action_availability']['run_solver']['implemented'])

    def test_interrupted_operation_returns_unknown_without_replay(self):
        record = self.create(); request = self.request(record)
        request.update(preview=False, confirm=False)
        from core import plugin_workspace as service
        key = self.credentials['identity_id'] + ':save-one'
        with service.db() as db:
            service.put(db, 'operation', key, {'status':'started','request':request})
        with patch.object(config, 'commit_files') as write:
            self.assertEqual('unknown', self.call('POST','execute',request).json()['status'])
            self.assertEqual('unknown', self.call('GET','requests/save-one').json()['status'])
            write.assert_not_called()

    def test_legacy_checkpoint_cannot_erase_versioned_configuration(self):
        from api.case import WorkflowCheckpointRequest, checkpoint_workflow
        record = self.create(); case = self.cases / 'draft'
        before = self.contents(case)
        self.assertFalse(checkpoint_workflow(WorkflowCheckpointRequest(case_path=str(case), workflow={}, label='case loaded', expected_revision=record['revision']))['changed'])
        with self.assertRaises(Exception) as caught:
            checkpoint_workflow(WorkflowCheckpointRequest(case_path=str(case), workflow={}, label='workflow edit', expected_revision=record['revision']))
        self.assertEqual('configuration_editor_required', caught.exception.detail['code'])
        self.assertEqual(before, self.contents(case))

    def test_ids_are_shared_between_creation_and_edit_operations(self):
        self.call('POST', 'cases', {'name':'legacy','request_id':'legacy-create'})
        record = self.create()
        request = self.request(record, request_id='legacy-create')
        self.assertEqual(409, self.call('POST','execute',request).status_code)
        self.assertEqual(409, self.call('POST','cases',{'name':'other','request_id':'create-draft'}).status_code)

    def test_clone_link_and_changed_source_are_rejected_without_destination(self):
        source_revision = case_access.revision(self.case)
        (self.case/'system/link').symlink_to(self.root / 'outside')
        request = {'name':'copy','request_id':'copy','preset':'clone-inputs',
                   'source_case_id':self.record['case_id'],'source_revision':source_revision}
        result = self.call('POST','cases',request)
        self.assertEqual('failed', result.json()['status'])
        self.assertFalse((self.cases/'copy').exists())
        request.update(name='stale', request_id='stale', source_revision='0'*64)
        self.assertEqual(409, self.call('POST','cases',request).status_code)
        self.assertFalse((self.cases/'stale').exists())
