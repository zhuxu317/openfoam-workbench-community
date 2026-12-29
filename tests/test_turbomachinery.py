"""Trusted generator, migration and Studio isolation contracts without native CAD or CFD."""
from __future__ import annotations

import copy
import json
import math
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from api.systems import router
from core import case_access, case_paths, custom_systems, geometry_studio, jobs, turbomachinery
from tests.test_geometry_session_versions import DeterministicKernel

systems = custom_systems
turbo = turbomachinery


class TurbomachineryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.root = Path(temp.name); self.case = self.root / 'case'
        (self.case/'system').mkdir(parents=True)
        (self.case/'system/controlDict').write_text('application simpleFoam; endTime 30;')
        for target, value in [(case_paths, self.root)]:
            p = patch.object(target, 'DEFAULT_CASES_ROOT', value); p.start(); self.addCleanup(p.stop)
        p = patch.object(jobs, '_REGISTRY', jobs.JobRegistry(self.root/'jobs.db')); p.start(); self.addCleanup(p.stop)
        p = patch.dict(os.environ, {'PREPFOAM_PLUGIN_DB': str(self.root/'plugin.sqlite3')}); p.start(); self.addCleanup(p.stop)
        template = turbo.template()
        self.document = systems.Project(plugins=[template['plugin']], instances=[dict(id='rotor_a', type_id=turbo.TYPE_ID,
                            title='Rotor A', values=template['values'])])
        self.saved = systems.save_project(self.case, self.document, systems.read_project(self.case)['revision'], case_access.revision(self.case))
        from api.systems import router
        app = FastAPI(); app.include_router(router)
        self.client = TestClient(app); self.addCleanup(self.client.close)
        self.body = dict(case_path=str(self.case), instance_id='rotor_a', expected_revision=self.saved['revision'], input_revision=self.saved['input_revision'])

    def test_preview_is_read_only_and_has_no_native_execution(self):
        before = {p.relative_to(self.case):p.read_bytes() for p in self.case.rglob('*') if p.is_file()}
        with patch('subprocess.run', side_effect=AssertionError('Preview must not execute a worker')):
            response = self.client.post('/systems/generate', json=self.body)
        self.assertEqual(response.status_code, 200, response.text)
        from importlib.util import spec_from_file_location, module_from_spec
        spec = spec_from_file_location('bounded_source', Path(__file__).resolve().parents[1]/'scripts/geometry_source.py')
        module = module_from_spec(spec); spec.loader.exec_module(module)
        module.validate_source(response.json()['source_code'])
        self.assertNotIn('speed_rpm', response.json()['source_parameters'])
        self.assertEqual(before, {p.relative_to(self.case):p.read_bytes() for p in self.case.rglob('*') if p.is_file()})

    def test_saved_revision_and_pinned_manifest_guard_generation(self):
        changed = copy.deepcopy(self.document)
        changed.instances[0].values['tip_radius'] = .2
        systems.save_project(self.case, changed, self.saved['revision'], self.saved['input_revision'])
        self.assertEqual(self.client.post('/systems/generate', json={**self.body,'preview':False}).status_code, 409)
        current = systems.read_project(self.case)
        self.assertEqual(self.client.post('/systems/generate', json={**self.body,'expected_revision':current['revision'],'instance_id':'not_present'}).status_code, 422)

    def test_custom_manifest_cannot_claim_the_builtin_execution_path(self):
        from core.case_documents import document_path
        altered = copy.deepcopy(self.saved['document'])
        altered['plugins'][0]['manifest']['agent_notes'] = 'Untrusted replacement'
        import json
        document_path(self.case, systems.DOCUMENT).write_text(json.dumps(altered))
        current = systems.read_project(self.case)
        response = self.client.post('/systems/generate', json={**self.body,'expected_revision':current['revision'],'preview':False})
        self.assertEqual(response.status_code,409,response.text)
        self.assertFalse((self.case/'geometry').exists())

    def test_native_input_change_conflicts_before_new_draft(self):
        (self.case/'system/controlDict').write_text('application simpleFoam; endTime 40;')
        response = self.client.post('/systems/generate', json={**self.body,'preview':False})
        self.assertEqual(response.status_code,409,response.text)
        self.assertFalse((self.case/'geometry').exists())

    def test_invalid_and_fractional_geometry_values_are_rejected(self):
        for values in [dict(blade_count=8.5),dict(hub_radius=.1,tip_radius=.05),dict(blade_count=32,blade_thickness=.014),dict(tip_radius=float('nan'))]:
            with self.subTest(values=values),self.assertRaises(ValueError): turbo.recipe(values)
        first = turbo.recipe({}); second = turbo.recipe(dict(tip_radius=.12))
        self.assertNotEqual(first['parameter_basis'],second['parameter_basis'])

    def test_missing_saved_dimension_does_not_silently_use_an_example(self):
        del self.document.instances[0].values['tip_radius']
        saved=systems.save_project(self.case,self.document,self.saved['revision'],self.saved['input_revision'])
        response=self.client.post('/systems/generate',json={**self.body,'expected_revision':saved['revision'],'preview':False})
        self.assertEqual(response.status_code,422,response.text)
        self.assertIn('tip_radius',response.text)
        self.assertFalse((self.case/'geometry').exists())

    def test_mesh_intent_derives_a_fluid_cellzone_and_keeps_geometry_independent(self):
        values=turbo.template()['values'];values.update(mesh_axis_z=-2,mesh_origin_z=.5,mesh_axial_min=-.2,mesh_axial_max=.1,mesh_rotation_model='ami')
        packet=turbo.recipe(values);intent=packet['mesh_plan']['intent']
        self.assertEqual(intent['validation'],'valid-intent')
        self.assertEqual(intent['axis'],[0,0,-1])
        self.assertAlmostEqual(intent['domain']['point1_m'][2],.7)
        self.assertAlmostEqual(intent['domain']['point2_m'][2],.4)
        self.assertEqual(intent['ami_interfaces'],[
            {'position':'upstream','rotating_patch':'rotorInterface','stationary_patch':'statorInterface'},
            {'position':'downstream','rotating_patch':'rotorDownstreamInterface','stationary_patch':'statorDownstreamInterface'},
        ])
        self.assertIsNone(intent['thermophysical_region'])
        self.assertTrue(all(not k.startswith('mesh_') for k in packet['source_parameters']))
        request=systems.request_packet(self.case,'rotor_a')
        self.assertEqual(request['mesh_intent']['cell_zone'],'rotor')
        for scale in (1,1e-300):
            values.update(mesh_axis_x=scale,mesh_axis_y=-2*scale,mesh_axis_z=3*scale)
            actual=turbo.recipe(values)['mesh_plan']['intent']['axis']
            for value,expected in zip(actual,[1/(14**.5),-2/(14**.5),3/(14**.5)]):
                self.assertAlmostEqual(value,expected)

    def test_invalid_mesh_intent_is_visible_without_substituting_defaults(self):
        values=turbo.template()['values'];values.update(mesh_axial_min=.1,mesh_axial_max=-.1)
        packet=turbo.recipe(values)
        self.assertEqual(packet['mesh_plan']['intent']['validation'],'invalid')
        self.assertTrue(packet['mesh_plan']['intent']['issues'])
        self.assertEqual(packet['source_code'],turbo.SOURCE)

        values=turbo.template()['values'];del values['mesh_target_size']
        self.assertEqual(turbo.recipe(values)['mesh_plan']['intent']['validation'],'missing')
        values=turbo.template()['values'];del values['speed_rpm']
        packet=turbo.recipe(values,require_complete=True)
        self.assertNotIn('speed_rpm',packet['values'])
        self.assertEqual(packet['mesh_plan']['intent']['validation'],'missing')
        self.assertEqual(packet['source_code'],turbo.SOURCE)

    def test_ami_requires_four_distinct_patches_and_mrf_creates_no_interface(self):
        values=turbo.template()['values'];values['mesh_rotation_model']='ami'
        names=['mesh_rotor_patch','mesh_stator_patch','mesh_rotor_downstream_patch','mesh_stator_downstream_patch']
        for i,left in enumerate(names):
            for right in names[i+1:]:
                changed={**values,right:values[left]}
                with self.subTest(pair=(left,right)):
                    self.assertEqual(turbo.recipe(changed)['mesh_plan']['intent']['validation'],'invalid')
        values['mesh_rotation_model']='mrf'
        values['mesh_stator_patch']=values['mesh_rotor_patch']
        intent=turbo.recipe(values)['mesh_plan']['intent']
        self.assertEqual(intent['validation'],'valid-intent')
        self.assertEqual(intent['ami_interfaces'],[])
        self.assertFalse(intent['domain']['creates_interface'])

    def test_old_ami_keeps_downstream_unknown_until_explicit_upgrade(self):
        values=turbo.template()['values'];values['mesh_rotation_model']='ami'
        del values['mesh_rotor_downstream_patch'];del values['mesh_stator_downstream_patch']
        intent=turbo.recipe(values)['mesh_plan']['intent']
        self.assertEqual(intent['validation'],'missing')
        self.assertIn('mesh_rotor_downstream_patch',intent['issues'][0])
        self.assertNotIn('ami_interfaces',intent)

    def test_imported_row_counts_stay_unknown_and_do_not_invent_sector_boundaries(self):
        values=turbo.template()['values'];values.update(mesh_reference_geometry=True,mesh_extent_mode='periodic-sector')
        intent=turbo.recipe(values)['mesh_plan']['intent']
        self.assertEqual(intent['validation'],'invalid')
        self.assertEqual(set(intent['periodicity']['unknown_rows']),{'upstream_stationary','runner','downstream_stationary'})
        values.update(mesh_upstream_row_blades=24,mesh_runner_row_blades=12,mesh_downstream_row_blades=0)
        intent=turbo.recipe(values)['mesh_plan']['intent']
        self.assertEqual(intent['validation'],'valid-intent')
        self.assertEqual(intent['periodicity']['sector_angle_deg'],30)
        self.assertFalse(intent['periodicity']['creates_periodic_boundaries'])

    def test_explicit_legacy_upgrade_persists_but_downgrade_and_tampering_do_not(self):
        for version in ('1.0.0','1.1.0'):
            with self.subTest(version=version): self._assert_legacy_upgrade(version)

    def _assert_legacy_upgrade(self,version):
        import json
        legacy=json.loads((Path(__file__).parent/f'fixtures/turbomachinery-{version}.json').read_text())
        old=copy.deepcopy(self.saved['document']);old['plugins'][0]['manifest']=legacy
        new_fields={p['name'] for p in turbo.template()['plugin']['manifest']['parameters']}-{p['name'] for p in legacy['parameters']}
        old['instances'][0]['values']={k:v for k,v in old['instances'][0]['values'].items() if k not in new_fields}
        old['instances'][0]['values']['tip_radius']=.135
        native_before=(self.case/'system/controlDict').read_bytes()
        from core.case_documents import document_path
        document_path(self.case,systems.DOCUMENT).write_text(json.dumps(old))
        before=systems.read_project(self.case)
        self.assertTrue(turbo.is_builtin_manifest(legacy))
        self.assertEqual(before['document']['plugins'][0]['manifest']['version'],version)
        upgraded=copy.deepcopy(before['document']);upgraded['plugins'][0]['manifest']=turbo.template()['plugin']['manifest']
        upgraded['instances'][0]['values'].update({k:v for k,v in turbo.template()['values'].items() if k in new_fields})
        saved=systems.save_project(self.case,upgraded,before['revision'],before['input_revision'])
        self.assertEqual(saved['document']['instances'][0]['values']['tip_radius'],.135)
        self.assertEqual(saved['document']['plugins'][0]['manifest']['version'],'1.2.0')
        self.assertEqual(native_before,(self.case/'system/controlDict').read_bytes())
        for candidate in [old,{**copy.deepcopy(upgraded),'plugins':[{'manifest':{**upgraded['plugins'][0]['manifest'],'agent_notes':'tampered'}}]}]:
            with self.assertRaises(HTTPException) as error:systems.save_project(self.case,candidate,saved['revision'],saved['input_revision'])
            self.assertEqual(error.exception.status_code,409)


class TurbomachineryRecipeTests(unittest.TestCase):
    def setUp(self):
        self.values = copy.deepcopy(turbomachinery.template()['values'])

    def test_complete_dimensions_are_required_without_inventing_rotation_speed(self):
        for name in turbomachinery.Parameters.model_fields:
            if name == 'speed_rpm':
                continue
            with self.subTest(parameter=name), self.assertRaisesRegex(ValueError, name):
                turbomachinery.recipe({k: v for k, v in self.values.items() if k != name}, require_complete=True)
        self.values.pop('speed_rpm')
        packet = turbomachinery.recipe(self.values, require_complete=True)
        self.assertNotIn('speed_rpm', packet['values'])
        self.assertNotIn('speed_rpm', packet['source_parameters'])
        self.assertEqual('missing', packet['mesh_plan']['intent']['validation'])
        self.assertNotIn('angular_velocity_rad_s', packet['mesh_plan']['intent'])

    def test_invalid_counts_dimensions_nonfinite_and_unknown_values_are_rejected(self):
        for change in (
            {'blade_count': True}, {'blade_count': 8.0}, {'blade_count': 1}, {'blade_count': 33},
            {'hub_radius': 0}, {'tip_radius': .03}, {'blade_thickness': .02},
            {'blade_count': 32, 'blade_thickness': .004},
            {'blade_height': float('nan')}, {'speed_rpm': float('inf')},
            {'sweep_angle': 66}, {'shell': 'run something'},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                turbomachinery.recipe({**self.values, **change}, require_complete=True)

    def test_signed_rotation_and_explicit_frame_define_a_mesh_intent_only(self):
        values = {**self.values, 'speed_rpm': -120, 'mesh_rotation_model': 'ami',
                  'mesh_axis_y': 3, 'mesh_axis_z': 4, 'mesh_origin_x': 1,
                  'mesh_axial_min': -.2, 'mesh_axial_max': .3}
        packet = turbomachinery.recipe(values, require_complete=True)
        intent = packet['mesh_plan']['intent']
        self.assertEqual('valid-intent', intent['validation'])
        self.assertEqual([0, .6, .8], intent['axis'])
        self.assertAlmostEqual(-4 * math.pi, intent['angular_velocity_rad_s'])
        for observed, expected in zip(intent['domain']['point1_m'], [1, -.12, -.16]):
            self.assertAlmostEqual(expected, observed)
        for observed, expected in zip(intent['domain']['point2_m'], [1, .18, .24]):
            self.assertAlmostEqual(expected, observed)
        self.assertEqual([
            {'position': 'upstream', 'rotating_patch': 'rotorInterface', 'stationary_patch': 'statorInterface'},
            {'position': 'downstream', 'rotating_patch': 'rotorDownstreamInterface',
             'stationary_patch': 'statorDownstreamInterface'},
        ], intent['ami_interfaces'])
        self.assertFalse(intent['domain']['creates_interface'])
        self.assertIsNone(intent['thermophysical_region'])
        self.assertEqual('requires-domain-and-mesh-review', packet['mesh_plan']['status'])
        for name, value in values.items():
            self.assertEqual(value, packet['values'][name])

    def test_missing_or_invalid_mesh_intent_does_not_become_a_default_recipe(self):
        missing = {k: v for k, v in self.values.items() if k != 'mesh_gap_cells'}
        self.assertEqual('missing', turbomachinery.recipe(missing)['mesh_plan']['intent']['validation'])
        for change in (
            {'mesh_axis_x': 0, 'mesh_axis_y': 0, 'mesh_axis_z': 0},
            {'mesh_axial_min': .03, 'mesh_axial_max': .03},
            {'mesh_rotation_model': 'ami', 'mesh_rotor_patch': 'same', 'mesh_stator_patch': 'same'},
            {'mesh_gap_cells': True}, {'mesh_layers': 2.5}, {'mesh_max_cells': 1000.0},
            {'mesh_rotor_radius': float('nan')}, {'mesh_cell_zone': '../outside'},
        ):
            with self.subTest(change=change):
                intent = turbomachinery.recipe({**self.values, **change})['mesh_plan']['intent']
                self.assertEqual('invalid', intent['validation'])
                self.assertTrue(intent['issues'])
                self.assertNotIn('domain', intent)

    def test_parameter_basis_is_order_independent_and_tracks_rotation_and_mesh_changes(self):
        packet = turbomachinery.recipe(self.values, require_complete=True)
        reversed_values = dict(reversed(list(self.values.items())))
        self.assertEqual(packet['parameter_basis'], turbomachinery.recipe(reversed_values)['parameter_basis'])
        for change in ({'blade_count': 12}, {'speed_rpm': -1000}, {'mesh_target_size': .002}):
            with self.subTest(change=change):
                self.assertNotEqual(packet['parameter_basis'], turbomachinery.recipe({**self.values, **change})['parameter_basis'])
        self.assertEqual('m', packet['units'])
        self.assertEqual(.03, packet['source_parameters']['hub_radius']['value'])
        self.assertEqual('m', packet['source_parameters']['hub_radius']['unit'])
        self.assertNotIn('speed_rpm', packet['source_parameters'])


class TurbomachineryGenerationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.case = self.root / 'concept'
        for folder in ('system', 'constant', '0'):
            (self.case / folder).mkdir(parents=True)
        (self.case / 'system/controlDict').write_text('application simpleFoam;\n')
        (self.case / 'constant/transportProperties').write_text('nu 1e-6;\n')
        (self.case / '0/U').write_text('internalField uniform (0 0 0);\n')
        self.kernel = DeterministicKernel()
        for target in (
            patch.dict(os.environ, {'PREPFOAM_PLUGIN_DB': str(self.root / 'plugin.sqlite3')}),
            patch.object(case_paths, 'DEFAULT_CASES_ROOT', self.root),
            patch.object(jobs, '_REGISTRY', jobs.JobRegistry(self.root / 'jobs.sqlite3')),
            patch.object(geometry_studio, 'adapters', return_value={'build123d': self.kernel}),
            patch('subprocess.run', side_effect=AssertionError('No CAD or CFD subprocess is permitted')),
        ):
            target.start()
            self.addCleanup(target.stop)
        app = FastAPI()
        app.include_router(router)
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        self.input_revision = case_access.revision(self.case)

    def snapshot(self):
        return {p.relative_to(self.case).as_posix(): p.read_bytes()
                for p in self.case.rglob('*') if p.is_file()}

    def install(self, *, values=None, archived=False, manifest_change=None):
        template = turbomachinery.template()
        plugin = copy.deepcopy(template['plugin'])
        plugin['manifest'].update(manifest_change or {})
        document = custom_systems.Project(
            plugins=[plugin],
            instances=[dict(id='impeller', type_id=turbomachinery.TYPE_ID, title='Independent concept',
                            values=template['values'] if values is None else values, archived=archived)],
        )
        return custom_systems.save_project(self.case, document,
                                          custom_systems.read_project(self.case)['revision'], self.input_revision)

    def request(self, saved, **changes):
        return dict(case_path=str(self.case), instance_id='impeller', expected_revision=saved['revision'],
                    input_revision=self.input_revision, **changes)

    def test_preview_reads_saved_parameters_without_creating_studio_or_native_files(self):
        saved = self.install()
        before = self.snapshot()
        with patch.object(self.kernel, 'build', side_effect=AssertionError('Preview cannot build CAD')):
            response = self.client.post('/systems/generate', json=self.request(saved))
        self.assertEqual(200, response.status_code, response.text)
        packet = response.json()
        for name, value in saved['document']['instances'][0]['values'].items():
            self.assertEqual(value, packet['values'][name])
        for name in ('mesh_upstream_row_blades', 'mesh_runner_row_blades', 'mesh_downstream_row_blades'):
            self.assertIsNone(packet['values'][name])
        self.assertEqual(before, self.snapshot())
        self.assertFalse((self.case / 'geometry').exists())
        self.assertEqual(self.input_revision, case_access.revision(self.case))
        self.assertEqual([], jobs.all_jobs())

    def test_saved_system_requires_typed_numeric_parameters(self):
        for value in (True, '0.03', float('inf')):
            values = turbomachinery.template()['values']
            values['hub_radius'] = value
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.install(values=values)
        self.assertFalse((self.case / custom_systems.DOCUMENT).exists())
        self.assertFalse((self.case / 'geometry').exists())

    def test_generation_rejects_incomplete_or_fractional_geometry_before_studio_creation(self):
        for values in ({'blade_count': 8}, {**turbomachinery.template()['values'], 'blade_count': 8.5}):
            with self.subTest(values=values):
                saved = self.install(values=values)
                before = self.snapshot()
                response = self.client.post('/systems/generate', json=self.request(saved, preview=False))
                self.assertEqual(422, response.status_code, response.text)
                self.assertEqual(before, self.snapshot())
                self.assertFalse((self.case / 'geometry').exists())

    def test_untrusted_manifest_cannot_run_builtin_generator(self):
        saved = self.install(manifest_change={'description': 'Locally modified definition'})
        before = self.snapshot()
        response = self.client.post('/systems/generate', json=self.request(saved, preview=False))
        self.assertEqual(409, response.status_code, response.text)
        self.assertEqual(before, self.snapshot())
        self.assertFalse((self.case / 'geometry').exists())

    def test_archived_instance_cannot_run_builtin_generator(self):
        saved = self.install(archived=True)
        before = self.snapshot()
        response = self.client.post('/systems/generate', json=self.request(saved, preview=False))
        self.assertEqual(422, response.status_code, response.text)
        self.assertEqual(before, self.snapshot())
        self.assertFalse((self.case / 'geometry').exists())

    def test_stale_case_or_system_revisions_reject_generation_without_writes(self):
        saved = self.install()
        document = copy.deepcopy(saved['document'])
        document['instances'][0]['values']['blade_count'] = 10
        current = custom_systems.save_project(self.case, document, saved['revision'], self.input_revision)
        before = self.snapshot()
        response = self.client.post('/systems/generate', json=self.request(saved, preview=False))
        self.assertEqual(409, response.status_code, response.text)
        self.assertEqual(before, self.snapshot())
        (self.case / '0/U').write_text('internalField uniform (1 0 0);\n')
        before = self.snapshot()
        response = self.client.post('/systems/generate', json=self.request(current, preview=False))
        self.assertEqual(409, response.status_code, response.text)
        self.assertEqual(before, self.snapshot())
        self.assertFalse((self.case / 'geometry').exists())

    def test_request_rejects_unknown_fields_bad_revisions_and_unknown_instance(self):
        saved = self.install()
        before = self.snapshot()
        for change, status in (({'source_code': 'import os'}, 422), ({'expected_revision': 'main'}, 422),
                               ({'input_revision': '0' * 63}, 422), ({'instance_id': '../escape'}, 422),
                               ({'instance_id': 'not_installed'}, 422)):
            with self.subTest(change=change):
                payload = self.request(saved, preview=False)
                payload.update(change)
                response = self.client.post('/systems/generate', json=payload)
                self.assertEqual(status, response.status_code, response.text)
        self.assertEqual(before, self.snapshot())

    def test_malformed_preview_flags_cannot_select_the_mutating_path(self):
        saved = self.install()
        before = self.snapshot()
        with patch.object(geometry_studio, 'open_session', side_effect=AssertionError('Malformed flag cannot open Studio')):
            for value in ('false', 'true', 0, 1, None):
                with self.subTest(preview=value):
                    response = self.client.post('/systems/generate', json=self.request(saved, preview=value))
                    self.assertEqual(422, response.status_code, response.text)
        self.assertEqual(before, self.snapshot())
        self.assertFalse((self.case / 'geometry').exists())

    def test_explicit_generation_opens_distinct_drafts_and_keeps_adoption_separate(self):
        saved = self.install()
        before = self.snapshot()
        payload = self.request(saved, preview=False)
        first = self.client.post('/systems/generate', json=payload)
        self.assertEqual(200, first.status_code, first.text)
        second = self.client.post('/systems/generate', json=payload)
        self.assertEqual(200, second.status_code, second.text)
        self.assertNotEqual(first.json()['session_id'], second.json()['session_id'])
        for response in (first, second):
            result = response.json()
            session = geometry_studio.GeometrySession(self.case, result['session_id'])
            self.assertEqual('open', session.state['status'])
            self.assertIsNone(session.state['base_revision'])
            self.assertIn('source', session.spec)
            self.assertEqual('m', session.spec['units'])
            self.assertEqual(turbomachinery.SOURCE, session.response()['source_text'])
            receipt = json.loads((session.directory / 'system-recipe.json').read_text())
            self.assertEqual(saved['revision'], receipt['document_revision'])
            self.assertEqual(self.input_revision, receipt['input_revision'])
            self.assertEqual(result['parameter_basis'], receipt['parameter_basis'])
            self.assertFalse(result['native_inputs_changed'])
            self.assertFalse(result['mesh_started'])
            self.assertFalse(result['solver_started'])
        for name, content in before.items():
            self.assertEqual(content, (self.case / name).read_bytes())
        self.assertIsNone(geometry_studio.active(self.case)['revision'])
        self.assertFalse((self.case / 'geometry/revisions').exists())
        self.assertFalse((self.case / 'constant/polyMesh').exists())
        self.assertEqual(self.input_revision, case_access.revision(self.case))
        self.assertEqual([], jobs.all_jobs())


if __name__ == '__main__':
    unittest.main()
