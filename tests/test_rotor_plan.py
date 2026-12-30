"""The four-blade Project preset must stay portable, bounded and preview-only."""
import math
import runpy
import unittest

from fastapi import HTTPException

from tests import test_codex_bridge as helpers
from core import case_access
from core.interactive_plan import evidence, shared
from core.plan_design import Design
from core.plan_preparation import PlanPreparation, prepare
from core.rotor_plan import INPUTS, MOTION, ROTOR_ID, compile_rotor
from core.simulation_plan import read_plan_record, save_plan
from core.tutorial_projects import TUTORIAL_ROOT
from scripts.project_rotor_trial import commands, staged_files, summarize


def mixer(speed):
    return Design(model='mixer', values={'omega_rad_s': speed})


class RotorPlanTests(unittest.TestCase):
    pair = helpers.CodexBridgeTests.pair
    call = helpers.CodexBridgeTests.call

    def setUp(self):
        helpers.CodexBridgeTests.setUp(self)
        r = self.call('POST', 'cases', {
            'name': 'rotor', 'request_id': 'project-rotor-001', 'preset': ROTOR_ID,
        })
        self.assertEqual(200, r.status_code, r.text)
        self.case = (self.cases / 'rotor').resolve()

    def request(self):
        rev = case_access.revision(self.case)
        plan_rev, _ = read_plan_record(self.case)
        return PlanPreparation(case_path=str(self.case), case_revision=rev, plan_revision=plan_rev,
                               shared_revision=shared(self.case, plan_rev, rev)['revision'])

    def test_reverse_speed_in_plan_preview_confirm_reopen(self):
        self.assertEqual(mixer(math.tau), Design.model_validate(evidence(self.case)['initial']))
        original = staged_files(self.case)
        request = self.request()
        doc = read_plan_record(self.case)[1].document.model_copy(update={'design': mixer(-math.tau)})
        save_plan(self.case, doc, request.plan_revision, case_revision=request.case_revision,
                  shared_revision=request.shared_revision)
        request = self.request()
        preview = prepare(self.case, request)
        self.assertFalse(preview['applied'])
        self.assertEqual([MOTION], [r['name'] for r in preview['changes']])
        self.assertEqual(original, staged_files(self.case))
        confirm = request.model_copy(update={'confirm': True, 'preview_hash': preview['preview_hash']})
        self.assertTrue(prepare(self.case, confirm)['applied'])
        self.assertEqual(mixer(-math.tau), Design.model_validate(evidence(self.case)['initial']))
        self.assertEqual([], prepare(self.case, self.request())['changes'])
        self.assertEqual({MOTION}, {p for p, text in staged_files(self.case).items() if text != original[p]})
        self.assertFalse((self.case / 'constant/polyMesh').exists())

    def test_original_mesh_and_staged_files(self):
        mesh = runpy.run_path(str(TUTORIAL_ROOT / ROTOR_ID / 'mesh.py'))['mesh']
        self.assertEqual(mesh(), (self.case / 'system/blockMeshDict').read_text())
        files = staged_files(self.case)
        self.assertEqual(set(INPUTS), set(files))
        directory = self.case / 'constant/polyMesh'
        directory.mkdir()
        (directory / 'boundary').write_text('existing mesh')
        self.assertEqual(files, staged_files(self.case))
        self.assertEqual([('blockMesh',), ('checkMesh', '-allTopology', '-allGeometry')], commands('mesh'))
        self.assertEqual([('pimpleFoam',)], commands('solve'))
        with self.assertRaises(ValueError):
            commands('custom')

    def test_bounds_and_noop(self):
        self.assertEqual({}, compile_rotor(self.case, mixer(60 * math.pi / 30)))
        for speed in (0, -0.05, math.tau * 2.01):
            with self.subTest(speed=speed), self.assertRaises(HTTPException):
                compile_rotor(self.case, mixer(speed))
        for speed in (math.tau / 60, -2 * math.tau):
            self.assertEqual({MOTION}, set(compile_rotor(self.case, mixer(speed))))
        for design in (Design(model='channel'), Design(model='mixer')):
            with self.assertRaises(HTTPException):
                compile_rotor(self.case, design)

    def test_modified_or_unexpected_native_inputs_stop_preparation_and_staging(self):
        for name, text in [('system/controlDict', 'changed'), (MOTION, 'omega 3;'),
                           ('constant/newProperties', 'other'), ('0/U.gz', 'compressed')]:
            with self.subTest(name=name):
                path = self.case / name
                saved = path.read_bytes() if path.exists() else None
                path.write_text(text)
                with self.assertRaises(HTTPException):
                    compile_rotor(self.case, mixer(-math.tau))
                with self.assertRaises(HTTPException):
                    staged_files(self.case)
                self.assertEqual(text, path.read_text())
                if saved is None:
                    path.unlink()
                else:
                    path.write_bytes(saved)

    def test_mesh_evidence_must_be_the_last_command(self):
        path = self.case / 'log.checkMesh'
        for command in ['checkMesh -allTopology -allGeometry', 'blockMesh', 'checkMesh']:
            path.write_text(f'Build  : OPENFOAM=2306\nExec   : {command}\n'
                            'cells: 6376\npoints: 13568\nrotor 3976\nrotorAMI 168\nstatorAMI 160\nMesh OK.\nEnd\n')
            with self.subTest(command=command):
                if command == 'checkMesh -allTopology -allGeometry':
                    self.assertTrue(summarize(self.case, 'mesh')['mesh_ok'])
                else:
                    with self.assertRaisesRegex(ValueError, 'Incomplete rotor checkMesh'):
                        summarize(self.case, 'mesh')

    def test_no_success_without_evidence(self):
        for stage, name in [('mesh', 'log.checkMesh'), ('solve', 'log.pimpleFoam')]:
            (self.case / name).write_text('End\n')
            with self.assertRaises(ValueError):
                summarize(self.case, stage)
