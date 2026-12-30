"""Confirmed file changes, shared sketches and a disabled-by-default trial host."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi import HTTPException
from pydantic import ValidationError

from tests import test_project_ventola_trial as fixtures
from core import project_trial as runner
from core.case_access import revision
from core.geometry_annotations import get_annotation, save_plan_sketch
from core.interactive_plan import ShareRequest, share
from core.plan_preparation import PlanPreparation, prepare

PNG = ('data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQ'
       'VQIW2P4//8/AwAI/AL+XsqxAAAAAElFTkSuQmCC')


class GuidedPlan(unittest.TestCase):
    setup = fixtures.VentolaTrialInputs
    setUp = setup.setUp
    pair = setup.pair
    call = setup.call
    save = setup.save
    confirm = setup.confirm
    snapshot = setup.snapshot
    plan_request = setup.plan_request

    def test_preview_confirmation_and_nonuniform_input_guard(self):
        self.save()
        request = self.plan_request()
        before = self.snapshot()
        preview = prepare(self.case, request)
        self.assertEqual(before, self.snapshot())
        self.assertEqual({entry['name'] for entry in preview['changes']},
                         {'system/controlDict', '0/air/U', '0/air/T', '0/aluminium/T'})
        for changes in ({'confirm': True}, {'preview_hash': preview['preview_hash']},
                        {'confirm': True, 'preview_hash': 'f'*64}):
            with self.assertRaises(HTTPException) as e:
                prepare(self.case, request.model_copy(update=changes))
            self.assertEqual(e.exception.status_code, 409)
        with self.assertRaises(ValidationError):
            PlanPreparation.model_validate(dict(request.model_dump(), confirm=1))
        self.assertEqual(before, self.snapshot())
        path = self.case/'0/air/U'
        text = path.read_text()
        self.assertIn('type fixedValue;', text)
        path.write_text(text.replace('type fixedValue;', 'type fixedValue; type zeroGradient;', 1))
        with self.assertRaises(HTTPException) as stale:
            prepare(self.case, request.model_copy(update=dict(confirm=True, preview_hash=preview['preview_hash'])))
        self.assertEqual(409, stale.exception.status_code)
        with self.assertRaises(HTTPException) as changed:
            prepare(self.case, self.plan_request())
        self.assertEqual(422, changed.exception.status_code)
        self.assertIn('type fixedValue; type zeroGradient;', path.read_text())

    def test_reapply_monitor_on_a_different_scope(self):
        self.save()
        self.confirm()
        initial = (self.case/'system/controlDict').read_text()
        self.assertIn('type volFieldValue;', initial)
        self.assertEqual([], prepare(self.case, self.plan_request())['changes'])
        self.save('aluminium/heat_source')
        self.confirm()
        updated = (self.case/'system/controlDict').read_text()
        self.assertIn('type surfaceFieldValue;', updated.split('ofw_plan_max_T')[1])
        self.assertEqual(initial.split('ofw_plan_max_T')[0], updated.split('ofw_plan_max_T')[0])
        self.assertEqual(updated.count('ofw_plan_max_T'), 1)

    def test_no_write_if_shared_draft_changes(self):
        self.save()
        req = self.plan_request()
        preview = prepare(self.case, req)
        self.design.brief = 'Wait for my revised geometry.'
        share(self.case, ShareRequest(case_path=req.case_path, expected_revision=req.shared_revision,
              case_revision=req.case_revision, plan_revision=req.plan_revision, design=self.design))
        snapshot = self.snapshot()
        with self.assertRaises(HTTPException) as stale:
            prepare(self.case, req.model_copy(update=dict(confirm=True, preview_hash=preview['preview_hash'])))
        self.assertEqual(409, stale.exception.status_code)
        self.assertEqual(snapshot, self.snapshot())

    def test_sketch_reference_is_scoped_and_never_selects_faces(self):
        pin = revision(self.case)
        packet = dict(image_data_url=PNG, original_image_data_url=PNG, user_intent='base',
                      annotation_document=dict(schema_version=1, renderer='konva', width=1, height=1,
                                               marks=[], groups=[]))
        with self.assertRaises(HTTPException):
            save_plan_sketch(self.case, '0'*64, packet)
        saved = save_plan_sketch(self.case, pin, packet)
        self.assertEqual(pin, revision(self.case))
        row = get_annotation(self.case, saved['annotation_id'], include_images=True)
        self.assertTrue(row['base_is_current'])
        self.assertEqual(row['geometry_context']['selected_face_ids'], [])
        self.assertEqual(row['packet']['image_data_url'], PNG)
        self.save()
        self.confirm()
        self.assertFalse(get_annotation(self.case, saved['annotation_id'])['base_is_current'])

    def test_heater_geometry_requires_matching_native_evidence(self):
        from core.interactive_plan import _heater_bounds
        patch = _heater_bounds(self.case)
        self.assertEqual(patch['faces'], 11)
        self.assertEqual([p['name'] for p in patch['ports']], ['inlet', 'outlet'])
        self.assertAlmostEqual(patch['ports'][0]['min'][0], -.1144)
        self.assertAlmostEqual(patch['ports'][1]['max'][0], .3432)
        self.assertAlmostEqual(patch['max'][0]-patch['min'][0], 0.010)
        self.assertAlmostEqual(patch['max'][1]-patch['min'][1], 0.01555)
        source = self.case/'system/blockMeshDict'
        source.write_text(source.read_text().replace('heat_source', 'different_patch'))
        self.assertIsNone(_heater_bounds(self.case))

    def test_locating_stl_on_load_keeps_the_input_revision(self):
        from api.case import LoadRequest, load_case
        before = revision(self.case)
        load_case(LoadRequest(case_path=str(self.case)))
        self.assertEqual(before, revision(self.case))

    def test_multiple_plan_drawings_are_individually_checked(self):
        from core.geometry_annotations import check_plan_sketch
        from core.plan_design import Design
        packet = dict(image_data_url=PNG, original_image_data_url=PNG,
                      annotation_document=dict(schema_version=1, renderer='konva', width=1, height=1, marks=[]))
        ids = [save_plan_sketch(self.case, revision(self.case), dict(packet, view_source=kind))['annotation_id']
               for kind in ('heat_source','field')]
        check_plan_sketch(self.case, Design(model='cooling', sketch_id=ids[0]))
        check_plan_sketch(self.case, Design(model='cooling', sketch_id=ids[0], extra_sketch_ids=[ids[1]]))
        with self.assertRaises(ValidationError):
            Design(model='cooling', sketch_id=ids[0], extra_sketch_ids=[ids[0]])
        with self.assertRaises(HTTPException):
            check_plan_sketch(self.case, Design(model='cooling', sketch_id=ids[0], extra_sketch_ids=['ga_'+'3'*32]))

    def trial(self, action, **kwargs):
        data = self.plan_request().model_dump(exclude={'preview_hash','confirm'})
        return runner.Trial(**data, action=action, **kwargs)

    def test_default_closed_and_exact_step(self):
        self.save()
        self.confirm()
        with patch.dict(os.environ, PREPFOAM_TUTORIAL_REVIEW=''):
            self.assertFalse(runner.trial(self.case,self.trial('status'))['available'])
            with self.assertRaises(HTTPException):
                runner.trial(self.case, self.trial('mesh'))
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, PREPFOAM_TUTORIAL_REVIEW='test'), \
                patch.object(runner,'DEFAULT_CASES_ROOT',self.case.parent), \
                patch.object(runner,'_machine'), \
                patch.object(runner, '_host', return_value=({'hashes':{}},Path(tmp))), \
                patch.object(runner, '_guest') as guest:
            ticket = runner.trial(self.case, self.trial('status'))['ticket']
            for step in (self.trial('mesh'), self.trial('mesh', ticket=ticket),
                         self.trial('mesh',ticket='e'*64,confirm=True), self.trial('solve',ticket=ticket,confirm=True)):
                with self.assertRaises(HTTPException) as refused:
                    runner.trial(self.case, step)
                self.assertEqual(409, refused.exception.status_code)
            guest.assert_not_called()
            self.assertFalse(list(Path(tmp).iterdir()))

    def test_stop_only_the_running_copy_even_after_an_edit(self):
        self.save()
        self.confirm()
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, PREPFOAM_TUTORIAL_REVIEW='test'), \
                patch.object(runner, 'DEFAULT_CASES_ROOT', self.case.parent), \
                patch.object(runner, '_host', return_value=({},Path(tmp))), \
                patch.object(runner, '_active', (self.case, Path(tmp))), patch.object(runner, '_guest') as guest:
            row = dict(state='running', stage='solve', run_id='abcd', instance=runner._instance)
            runner._put(Path(tmp),row)
            status = runner.trial(self.case, self.trial('status'))
            self.assertTrue(status['prior_inputs'])
            self.assertEqual('abcd', status['run_id'])
            with self.assertRaises(HTTPException):
                runner.trial(self.case, self.trial('cancel', ticket='a'*64, confirm=True))
            with self.assertRaises(HTTPException):
                runner.trial(self.case, self.trial('surface', ticket=status['ticket']))
            guest.assert_not_called()
            runner.trial(self.case, self.trial('cancel', ticket=status['ticket'], confirm=True))
            guest.assert_called_once_with({}, dict(stage='cancel',id='abcd'))
