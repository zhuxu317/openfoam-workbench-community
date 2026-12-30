"""Exercise reviewed channel input reconstruction and evidence without starting OpenFOAM."""
from pathlib import Path
import os
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi import HTTPException

from tests import test_codex_bridge as fixtures
from core import case_access, project_trial as runner
from core.case_configuration import read_config
from core.interactive_plan import evidence, shared
from core.plan_design import Design
from core.plan_preparation import PlanPreparation, prepare
from core.simulation_plan import read_plan_record, save_plan
from scripts.project_channel_trial import commands, staged_files, summarize


class ChannelTrialInputs(unittest.TestCase):
    pair = fixtures.CodexBridgeTests.pair
    call = fixtures.CodexBridgeTests.call

    def setUp(self):
        fixtures.CodexBridgeTests.setUp(self)
        response = self.call('POST', 'cases', dict(name='fresh_channel', request_id='channel-trial-001',
                                                  preset='channel-teaching', teaching_variant='constant_uniform'))
        self.assertEqual(200, response.status_code, response.text)
        self.assertEqual('applied', response.json()['status'])
        self.case = self.cases/'fresh_channel'

    def pin(self):
        revision = case_access.revision(self.case)
        version = read_plan_record(self.case)[0]
        return dict(case_path=str(self.case), case_revision=revision, plan_revision=version,
                    shared_revision=shared(self.case, version, revision)['revision'])

    def save(self, flow):
        pin = self.pin()
        values = evidence(self.case)['initial']['values']
        design = Design(model='channel', values=dict(values, flow_m3_s=flow))
        document = read_plan_record(self.case)[1].document.model_copy(update={'design': design})
        save_plan(self.case, document, pin['plan_revision'], case_revision=pin['case_revision'],
                  shared_revision=pin['shared_revision'])

    def apply(self):
        request = PlanPreparation(**self.pin())
        preview = prepare(self.case, request)
        prepare(self.case, request.model_copy(update=dict(confirm=True, preview_hash=preview['preview_hash'])))

    def test_isolated_fixed_size_inputs_require_applied_settings(self):
        self.save(6e-6)
        with self.assertRaises(ValueError):
            staged_files(self.case)
        self.apply()
        before = self.pin()
        files = staged_files(self.case)
        self.assertEqual(before, self.pin())
        self.assertEqual(len(files), 8)
        self.assertEqual('pimpleFoam-v2206', read_config(self.case).solver_profile)
        self.assertIn(b'uniform (0.015 0 0)', files['0/U'])
        self.assertIn(b'(24 12 2)', files['system/blockMeshDict'])
        self.assertIn(b'endTime 0.04;', files['system/controlDict'])
        self.assertEqual(4, files['system/controlDict'].count(b'type surfaceFieldValue;'))
        self.assertFalse((self.case/'system/controlDict').exists())
        self.assertEqual([('pimpleFoam',)], commands('solve'))
        with self.assertRaises(ValueError):
            commands('other')

    def test_rejects_custom_inputs_and_outside_trial_envelope(self):
        self.save(.00008)
        self.apply()
        with self.assertRaisesRegex(ValueError, 'startup'):
            staged_files(self.case)
        self.save(8e-6)
        self.apply()
        (self.case/'system').mkdir(exist_ok=True)
        (self.case/'system/controlDict').write_text('application unknown;')
        with self.assertRaisesRegex(ValueError, 'native inputs'):
            staged_files(self.case)
        with TemporaryDirectory() as tmp, patch.dict(os.environ, PREPFOAM_TUTORIAL_REVIEW='test'), \
                patch.object(runner, 'DEFAULT_CASES_ROOT', self.cases), \
                patch.object(runner, '_host', return_value=({}, Path(tmp))), \
                patch.object(runner, '_machine') as machine:
            status = runner.trial(self.case, runner.Trial(**self.pin(), action='status'))
            self.assertFalse(status['available'])
            self.assertIn('native files', status['reason'])
            machine.assert_not_called()

    def test_default_install_has_no_guest_access(self):
        self.save(8e-6)
        pin = self.pin()
        with patch.dict(os.environ, PREPFOAM_TUTORIAL_REVIEW=''), patch.object(runner, '_host') as host:
            self.assertEqual({'available': False}, runner.trial(self.case, runner.Trial(**pin, action='status')))
            for stage in ('mesh', 'solve'):
                with self.assertRaises(HTTPException) as exc:
                    runner.trial(self.case, runner.Trial(**pin, action=stage, confirm=True, ticket='f'*64))
                self.assertEqual(422, exc.exception.status_code)
            host.assert_not_called()
        self.assertEqual(self.pin(), pin)

    def test_tickets_stale_revision_and_separate_stage_guards(self):
        self.save(8e-6)
        pin = self.pin()
        with TemporaryDirectory() as tmp, patch.dict(os.environ, PREPFOAM_TUTORIAL_REVIEW='test'), \
                patch.object(runner, 'DEFAULT_CASES_ROOT', self.cases), \
                patch.object(runner, '_host', return_value=({}, Path(tmp))), \
                patch.object(runner, '_machine'), patch.object(runner, '_guest') as guest:
            status = runner.trial(self.case, runner.Trial(**pin, action='status'))
            self.assertEqual(status['kind'], 'channel')
            self.assertEqual(status['state'], 'ready')
            for args in (dict(action='mesh'), dict(action='mesh', confirm=True, ticket='f'*64),
                         dict(action='solve', confirm=True, ticket=status['ticket']),
                         dict(action='surface', ticket=status['ticket'])):
                with self.assertRaises(HTTPException) as exc:
                    runner.trial(self.case, runner.Trial(**pin, **args))
                self.assertEqual(409, exc.exception.status_code)
            self.save(6e-6)
            with self.assertRaises(HTTPException) as exc:
                runner.trial(self.case, runner.Trial(**pin, action='mesh', confirm=True, ticket=status['ticket']))
            self.assertEqual(409, exc.exception.status_code)
            guest.assert_not_called()


class ChannelTrialEvidence(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()

    def test_mesh_requires_correct_size_and_real_success_marker(self):
        path = self.root/'log.checkMesh'
        log = ('Build : OPENFOAM=2306\nExec : checkMesh -allTopology -allGeometry\n'
               'Mesh stats\n points: 975\n cells: 576\nMesh OK.\nEnd\n')
        path.write_text(log)
        self.assertEqual(summarize(self.root, 'mesh')['cells'], 576)
        for before, after in [('2306', '2206'), ('576', '575'), ('Mesh OK.', 'Failed 1 mesh checks.'),
                              ('End', ''), ('End', 'FOAM FATAL\nEnd')]:
            path.write_text(log.replace(before, after))
            with self.assertRaises(ValueError):
                summarize(self.root, 'mesh')

    def test_pressure_flow_time_units_and_incomplete_series(self):
        times = [i * 5 / 1000 for i in range(1, 9)]
        path = self.root/'log.pimpleFoam'
        path.write_text('Build : OPENFOAM=2306\nExec : pimpleFoam\n' +
                        ''.join(f'Courant Number mean: 0.01 max: 0.015\nTime = {t}\n' for t in times) + 'End\n')
        for name, patch, heading, value in [('inletQ', 'xmin', 'sum(phi)', -6e-6),
                                           ('outletQ', 'xmax', 'sum(phi)', 5.99e-6),
                                           ('inletP', 'xmin', 'areaAverage(p)', .05),
                                           ('outletP', 'xmax', 'areaAverage(p)', .01)]:
            file = self.root/'postProcessing'/name/'0/surfaceFieldValue.dat'
            file.parent.mkdir(parents=True)
            source = (f'# Region type : patch boundary_{patch}\n# Faces : 24\n# Time {heading}\n' +
                      ''.join(f'{t} {value}\n' for t in times))
            file.write_text(source)
        regular = path.read_text()
        startup = regular.replace('Exec : pimpleFoam\n', 'Exec : pimpleFoam\n' +
                                  'Courant Number mean: 0.00016 max: 0.004\n' * 2)
        path.write_text(startup.replace('Courant Number mean: 0.01 max: 0.015\nTime = 0.02\n',
                                        'Time = 0.02\n'))
        with self.assertRaisesRegex(ValueError, 'Courant'):
            summarize(self.root, 'solve')
        path.write_text(startup)
        result = summarize(self.root, 'solve')
        self.assertEqual(result['series']['samples'][-1], [.04, 6e-6, 5.99e-6])
        self.assertAlmostEqual(result['pressure_drop_m2_s2'], .04)
        flux = self.root/'postProcessing/inletQ/0/surfaceFieldValue.dat'
        original = flux.read_text()
        for old, bad in [('boundary_xmin', 'boundary_xmax'), ('Faces : 24', 'Faces : 25'),
                         ('sum(phi)', 'sum(p)'), ('-6e-06', '6e-06')]:
            flux.write_text(original.replace(old, bad))
            with self.assertRaises(ValueError):
                summarize(self.root, 'solve')
        flux.write_text(original)
        for bad in ['0.04 nan', '0.03 0.02', '', '0.04 0.5 0.3']:
            file.write_text(source.replace('0.04 0.01', bad))
            with self.assertRaises(ValueError):
                summarize(self.root, 'solve')
