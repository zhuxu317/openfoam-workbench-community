"""Exercise the actual Project tutorial presets in a disposable Workbench."""
import hashlib
import json
import unittest

from fastapi import HTTPException

from tests import test_codex_bridge as helpers
from tests.test_rans_step import assert_native
from core import case_access, rans_step
from core.case_configuration import CONFIG_FILE, META_FILE, Configuration, read_config
from core.interactive_plan import evidence, shared
from core.plan_design import Design
from core.plan_preparation import PlanPreparation, prepare
from core.simulation_plan import PLAN_FILE, PlanDocument, PlanRecord, read_plan_record, save_plan
from core.tutorial_plan_inputs import compile_tutorial


class TutorialPlanTests(unittest.TestCase):
    setUp = helpers.CodexBridgeTests.setUp
    pair = helpers.CodexBridgeTests.pair
    call = helpers.CodexBridgeTests.call

    def create(self, preset):
        response = self.call('POST', 'cases', {
            'name': 'project_case', 'request_id': 'project-tutorial-001', 'preset': preset,
        })
        self.assertEqual(200, response.status_code, response.text)
        self.assertEqual('applied', response.json()['status'])
        self.case_id = response.json()['case_id']
        self.case = (self.cases / 'project_case').resolve()
        self.design = Design.model_validate(evidence(self.case)['initial'])

    def snapshot(self):
        return {p.relative_to(self.case): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in self.case.rglob('*') if p.is_file()}

    def preview(self, **values):
        before = self.snapshot()
        draft = self.design.model_copy(deep=True)
        draft.values.update(values)
        try:
            return compile_tutorial(self.case, Design.model_validate(draft.model_dump()))
        finally:
            self.assertEqual(before, self.snapshot())

    def changed(self, **values):
        files = self.preview(**values)
        self.assertEqual({CONFIG_FILE, META_FILE}, set(files))
        workflow = json.loads(files[META_FILE])['workflow']
        config = Configuration.model_validate_json(files[CONFIG_FILE])
        self.assertEqual(config, Configuration.model_validate(workflow['configurationDraft']))
        self.assertFalse(workflow['configurationStatus']['runnable'])
        self.assertEqual('stale_or_not_generated', workflow['configurationStatus']['dictionaries'])
        return config, workflow

    def blocked(self, message, **values):
        with self.assertRaises(HTTPException) as caught:
            self.preview(**values)
        self.assertEqual(422, caught.exception.status_code)
        self.assertIn(message, str(caught.exception.detail))

    def test_step_plan_compiles_synchronized_settings_only(self):
        self.create('backward-step-teaching')
        self.assertEqual({}, self.preview())
        original = read_config(self.case)
        updated, workflow = self.changed(step_height_m=.01, inlet_speed_m_s=35, outlet_m2_s2=-2,
                                         inlet_k_m2_s2=.003, inlet_omega_s_inv=1000, viscosity_m2_s=1.6e-5)
        self.assertEqual(original.boundaries, updated.boundaries)
        self.assertEqual(original.backward_step.cells, updated.backward_step.cells)
        self.assertEqual(original.parameters['initial_velocity'], updated.parameters['initial_velocity'])
        self.assertEqual('user', updated.parameters['inlet_velocity'].status)
        self.assertEqual([1.8, .09, .01], workflow['geometry']['domain'])
        self.assertTrue(workflow['geometry']['params']['mesh_pending'])
        # The real native adapter must still be able to consume this configuration.
        files = rans_step.step_files(updated)
        self.assertEqual(11, len(files))
        self.assertEqual(6, files['system/blockMeshDict'].count('hex '))
        self.assertIn('scale 0.01;', files['system/blockMeshDict'])
        self.assertEqual(8, len(updated.boundaries))
        self.assertIn('1.6e-05', files['constant/transportProperties'])
        assert_native(self, files['0/U'], 'boundaryField/inlet/value', 'uniform (35 0 0)')
        assert_native(self, files['0/p'], 'boundaryField/outlet/value', 'uniform -2')
        assert_native(self, files['0/k'], 'boundaryField/inlet/value', 'uniform 0.003')
        assert_native(self, files['0/omega'], 'boundaryField/inlet/value', 'uniform 1000')
        self.assertFalse((self.case / 'system/blockMeshDict').exists())

    def test_step_requires_complete_plan_and_supported_ranges(self):
        self.create('backward-step-teaching')
        self.blocked('inlet_velocity', inlet_speed_m_s=102)
        self.blocked('inlet_velocity', inlet_speed_m_s=0)
        self.blocked('step_height_m', step_height_m=11)
        self.design.values.pop('inlet_k_m2_s2')
        self.blocked('step height', inlet_speed_m_s=35)

    def test_step_rejects_incomplete_native_preparation_record(self):
        self.create('backward-step-teaching')
        (self.case / '.prepfoam/preparation.json').write_text('{}')
        self.blocked('preparation record', inlet_speed_m_s=35)

    def test_step_refuses_to_adopt_external_edits(self):
        self.create('backward-step-teaching')
        native = rans_step.step_files(read_config(self.case))
        for name, text in native.items():
            target = self.case / name
            target.parent.mkdir(exist_ok=True)
            target.write_text(text)
        self.changed(inlet_speed_m_s=35)
        path = self.case / '0/U'
        path.write_text(native['0/U'].replace('44.2', '31'))
        with self.assertRaises(HTTPException) as caught:
            self.preview(inlet_speed_m_s=35)
        self.assertEqual(409, caught.exception.status_code)
        self.assertEqual('native_input_conflict', caught.exception.detail['code'])
        self.assertEqual('0/U', caught.exception.detail['files'][0]['name'])

    def test_car_updates_scalar_and_boundary_vector_without_cad_or_mesh(self):
        self.create('car-aero-tutorial')
        self.assertEqual({}, self.preview())
        original = read_config(self.case)
        updated, workflow = self.changed(inlet_speed_m_s=22, reference_area_m2=2.3,
                                         viscosity_m2_s=1.7e-5, outlet_m2_s2=1)
        self.assertEqual(22, updated.parameters['inlet_speed'].value)
        self.assertEqual(2.3, updated.parameters['reference_area'].value)
        self.assertEqual(1.7e-5, updated.parameters['kinematic_viscosity'].value)
        self.assertEqual(original.parameters['density'], updated.parameters['density'])
        inlet, outlet = updated.boundaries
        self.assertEqual([22, 0, 0], inlet.parameters['velocity'].value)
        self.assertEqual(1, outlet.parameters['pressure'].value)
        self.assertEqual('m2/s2', outlet.parameters['pressure'].unit)
        self.assertEqual('geometry-studio', workflow['geometry']['params']['source'])
        self.assertTrue(workflow['geometry']['params']['mesh_pending'])
        self.assertFalse((self.case / 'system/controlDict').exists())

    def test_car_requires_consistent_geometry_and_no_native_inputs(self):
        self.create('car-aero-tutorial')
        self.blocked('CAD', cabin_height_m=.82)
        self.blocked('CAD', body_length_m=5)
        self.blocked('+X', inlet_speed_m_s=0)
        self.blocked('mesh strategy', cell_m=.02)
        path = self.case / '0/U'
        path.parent.mkdir(exist_ok=True)
        path.write_text('internalField uniform (3 0 0);')
        self.blocked('native inputs', inlet_speed_m_s=22)

    def test_car_refuses_to_replace_custom_vector(self):
        self.create('car-aero-tutorial')
        config = read_config(self.case)
        config.boundaries[0].parameters['velocity'].value = [10, 1, 0]
        (self.case / CONFIG_FILE).write_text(config.model_dump_json())
        self.blocked('Reconcile', inlet_speed_m_s=22)

    def test_car_requires_matching_external_flow(self):
        self.create('car-aero-tutorial')
        active = json.loads((self.case / 'geometry/active.json').read_text())
        entities = json.loads((self.case / 'geometry/revisions/r000001/entity-map.json').read_text())
        flow = dict(revision='r000001', geometry_hash=active['geometry_hash'], body_id=entities['bodies'][0]['id'], speed=21,
                    direction=(1, 0, 0), upstream=3, downstream=9, clearance=4, inlet_face='-X')
        record = PlanRecord(document=PlanDocument(external_flow=flow))
        (self.case / PLAN_FILE).write_text(record.model_dump_json())
        self.blocked('external flow', inlet_speed_m_s=22)

    def test_mismatched_model_and_sweep_do_not_apply(self):
        self.create('car-aero-tutorial')
        self.design = Design(model='backward_step')
        self.blocked('matching')
        self.design = Design(model='car_aero', sweep={'field': 'inlet_speed_m_s', 'count': 3})
        self.blocked('parameter studies')

    def test_fm_stays_historical_even_if_plan_requested_another_solver(self):
        self.create('fm-cartons-tutorial')
        self.assertEqual('fire', self.design.model)
        self.blocked('Historical FM FireFOAM')
        self.design = Design(model='car_aero')
        self.blocked('separate stock OpenFOAM Case')

    def plan_request(self):
        revision = case_access.revision(self.case)
        plan_revision, _ = read_plan_record(self.case)
        return PlanPreparation(case_path=str(self.case), case_revision=revision, plan_revision=plan_revision,
                               shared_revision=shared(self.case, plan_revision, revision)['revision'])

    def save_speed(self, speed):
        request = self.plan_request()
        _, current = read_plan_record(self.case)
        self.design.values['inlet_speed_m_s'] = speed
        document = current.document.model_copy(update={'design': self.design})
        save_plan(self.case, document, request.plan_revision,
                  case_revision=request.case_revision, shared_revision=request.shared_revision)
        return self.plan_request()

    def test_project_car_review_commit_and_reopen(self):
        self.create('car-aero-tutorial')
        request = self.save_speed(22)
        before = self.snapshot()
        preview = prepare(self.case, request)
        self.assertFalse(preview['applied'])
        self.assertEqual(before, self.snapshot())
        self.assertEqual({CONFIG_FILE, META_FILE}, {row['name'] for row in preview['changes']})
        confirm = request.model_copy(update={'confirm': True, 'preview_hash': preview['preview_hash']})
        self.assertTrue(prepare(self.case, confirm)['applied'])
        self.assertEqual(22, evidence(self.case)['initial']['values']['inlet_speed_m_s'])
        self.assertEqual([], prepare(self.case, self.plan_request())['changes'])
        state = self.call('GET', f'cases/{self.case_id}').json()
        self.assertEqual(5, len(state['workflow']['geometry']['params']['modules']))
        self.assertFalse(state['has_mesh'])
        self.assertFalse(state['has_results'])
        self.assertEqual(request.plan_revision, read_plan_record(self.case)[0])

    def test_project_step_review_rejects_stale_confirmation(self):
        self.create('backward-step-teaching')
        request = self.save_speed(35)
        preview = prepare(self.case, request)
        confirm = request.model_copy(update={'confirm': True, 'preview_hash': preview['preview_hash']})
        self.save_speed(36)
        before = self.snapshot()
        with self.assertRaises(HTTPException) as caught:
            prepare(self.case, confirm)
        self.assertEqual(409, caught.exception.status_code)
        self.assertEqual(before, self.snapshot())
        self.assertEqual(44.2, read_config(self.case).parameters['inlet_velocity'].value)
