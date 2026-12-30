"""No native program or server is launched by these Ventola Project tests."""
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi import HTTPException

from tests import test_tutorial_plan_inputs as fixtures
from core.interactive_plan import ShareRequest, share
from core.plan_design import Design
from core.plan_preparation import prepare
from core.simulation_plan import read_plan_record, save_plan
from core.tutorial_projects import TUTORIAL_ROOT
from core.ventola_mesh import VENTOLA
from scripts.project_ventola_trial import commands, staged_files, summarize


class VentolaTrialInputs(unittest.TestCase):
    pair = fixtures.TutorialPlanTests.pair
    call = fixtures.TutorialPlanTests.call
    plan_request = fixtures.TutorialPlanTests.plan_request
    snapshot = fixtures.TutorialPlanTests.snapshot

    def setUp(self):
        fixtures.TutorialPlanTests.setUp(self)
        fixtures.TutorialPlanTests.create(self, VENTOLA)

    def save(self, target='aluminium'):
        request = self.plan_request()
        values = dict(self.design.values, heat_source_power_w=70, inlet_temperature_k=302, inlet_speed_m_s=6.25)
        goal = dict(name=target + ' · max(T)', mode='lt', unit='°C', limit=85)
        self.design = Design(model='cooling', values=values, goals=[goal], brief='private engineering request')
        document = read_plan_record(self.case)[1].document.model_copy(update={'design': self.design})
        save_plan(self.case, document, request.plan_revision, case_revision=request.case_revision,
                  shared_revision=request.shared_revision)

    def confirm(self):
        request = self.plan_request()
        preview = prepare(self.case, request)
        confirm = request.model_copy(update={'confirm': True, 'preview_hash': preview['preview_hash']})
        self.assertTrue(prepare(self.case, confirm)['applied'])

    def test_only_confirmed_inputs_are_reconstructed_and_bounded(self):
        with self.assertRaises(ValueError):
            staged_files(self.case)
        self.save()
        with self.assertRaises(ValueError):
            staged_files(self.case)
        self.confirm()
        before = self.snapshot()
        files = staged_files(self.case)
        self.assertEqual(before, self.snapshot())
        self.assertEqual(files, staged_files(self.case))
        self.assertIn(b'Q 70.0;', files['0/aluminium/T'])
        self.assertIn(b'value uniform (6.25 0 0);', files['0/air/U'])
        self.assertIn(b'value uniform 302.0;', files['0/air/T'])
        control = files['system/controlDict']
        self.assertIn(b'startFrom startTime;', control)
        self.assertIn(b'endTime 10;', control)
        self.assertNotIn(b'writeInterval 50;', control)
        self.assertIn(b'endTime 300;', (self.case / 'system/controlDict').read_bytes())
        self.assertIn(b'application blockMesh;', files['mesh/system/controlDict'])
        self.assertFalse(any(p.startswith('.') or p.endswith(('.scad', '.stl')) for p in files))
        self.assertNotIn(b'private engineering request', b''.join(files.values()))
        self.assertEqual([('blockMesh',), ('splitMeshRegions', '-cellZones', '-overwrite'),
                          ('checkMesh', '-allRegions', '-allTopology', '-allGeometry')], commands('mesh'))
        self.assertEqual([('chtMultiRegionSimpleFoam',)], commands('solve'))
        with self.assertRaises(ValueError):
            commands('other')

    def test_patch_monitor_and_pending_shared_draft(self):
        self.save('aluminium/heat_source')
        self.confirm()
        files = staged_files(self.case)
        monitor = files['system/controlDict'].split(b'ofw_plan_max_T')[1]
        self.assertIn(b'type surfaceFieldValue;', monitor)
        self.assertIn(b'name heat_source;', monitor)
        request = self.plan_request()
        share(self.case, ShareRequest(case_path=str(self.case), case_revision=request.case_revision,
                                      plan_revision=request.plan_revision, expected_revision=request.shared_revision,
                                      design=self.design))
        with self.assertRaisesRegex(ValueError, 'shared'):
            staged_files(self.case)

    def test_custom_or_extra_native_files_cannot_reach_trial(self):
        self.save()
        self.confirm()
        for name in ('system/controlDict', '0/air/T', 'constant/air/turbulenceProperties', 'freeform.scad'):
            source = self.case / name
            original = source.read_bytes()
            source.write_bytes(original + b'\n// extra user text\n')
            with self.subTest(name=name), self.assertRaises(ValueError):
                staged_files(self.case)
            source.write_bytes(original)
        (self.case / 'system/customDict').write_text('extra 1;')
        with self.assertRaisesRegex(ValueError, 'additional inputs'):
            staged_files(self.case)

    def test_modified_bundle_manifest_or_input_rejected(self):
        self.save()
        self.confirm()
        root = self.root / 'tutorials'
        bundle = copytree(TUTORIAL_ROOT / VENTOLA, root / VENTOLA)
        manifest = bundle / 'bundle-manifest.json'
        original = manifest.read_bytes()
        with patch('scripts.project_ventola_trial.TUTORIAL_ROOT', root):
            manifest.write_bytes(original + b'\n')
            with self.assertRaisesRegex(ValueError, 'manifest'):
                staged_files(self.case)
            manifest.write_bytes(original)
            (bundle / 'case/system/controlDict').write_text('endTime 1000;')
            with self.assertRaisesRegex(ValueError, 'original Ventola tutorial file system/controlDict'):
                staged_files(self.case)

    def test_linked_native_input_rejected(self):
        self.save()
        self.confirm()
        path = self.case / '0/air/T'
        other = self.root / 'temperature'
        path.rename(other)
        path.symlink_to(other)
        with self.assertRaises((ValueError, HTTPException)):
            staged_files(self.case)


class VentolaTrialEvidence(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def test_both_regions_must_pass_checkmesh(self):
        log = ('Build : OPENFOAM=2306\nExec : checkMesh -allRegions -allTopology -allGeometry\n'
               'Mesh stats air\n points: 1459920\n cells: 1407580\nMesh OK.\n'
               'Mesh stats aluminium\n points: 43920\n cells: 33234\nMesh OK.\nEnd\n')
        path = self.write('mesh/log.checkMesh', log)
        self.assertEqual(1440814, summarize(self.root, 'mesh')['cells'])
        for wrong in ('Failed 1 mesh checks.', '', 'FOAM FATAL ERROR'):
            path.write_text(log.replace('Mesh OK.', wrong, 1))
            with self.assertRaises(ValueError):
                summarize(self.root / 'mesh', 'mesh')

    def mock_logs(self, surface=False):
        kind, region = ('surfaceFieldValue', 'heat_source') if surface else ('volFieldValue', 'aluminium')
        log = 'Build : OPENFOAM=2306\nExec : chtMultiRegionSimpleFoam\n'
        for i in range(1, 11):
            log += f'Time = {i}\nSolving for fluid region air\nSolving for solid region aluminium\nMin/max T:310 400\n'
        log += f'{kind} ofw_plan_max_T write:\n    max({region}) of T = 343.05\nEnd\n'
        solver = self.write('log.chtMultiRegionSimpleFoam', log)
        for side, value in [('inlet', '-0.064'), ('outlet', '0.063')]:
            self.write(f'postProcessing/air/{side}_mass/0/surfaceFieldValue.dat',
                       f'# Region type : patch {side}\n# Faces : 6188\n# Time sum(phi)\n10 {value}\n')
        header = ('# Region type : patch heat_source\n# Faces : 185\n' if surface
                  else '# Region : all aluminium\n# Cells : 33234\n')
        monitor = self.write(f'postProcessing/aluminium/ofw_plan_max_T/0/{kind}.dat',
                             header + '# Time max(T)\n10 343.05\n')
        return solver, monitor

    def test_volume_not_log_extrema_and_signed_mass_flow(self):
        solver, _ = self.mock_logs()
        result = summarize(self.root, 'solve')
        self.assertEqual(dict(stage='solve', iterations=10, max_T_K=343.05, monitor_scope='aluminium',
                              inlet_mass_kg_s=-.064, outlet_mass_kg_s=.063), result)
        log = solver.read_text()
        for broken in (log.replace('Time = 9', 'Time = 7'), log[:-6], log.replace('343.05', '340')):
            solver.write_text(broken)
            with self.assertRaises(ValueError):
                summarize(self.root, 'solve')

    def test_patch_not_average_and_complete_samples_required(self):
        solver, monitor = self.mock_logs(surface=True)
        log = solver.read_text().replace('write:\n', 'write:\n    total faces   = 185\n    total area    = 0.0001555\n\n')
        solver.write_text(log.replace('185','184'))
        with self.assertRaises(ValueError):
            summarize(self.root, 'solve')
        solver.write_text(log)
        self.assertEqual('aluminium/heat_source', summarize(self.root, 'solve')['monitor_scope'])
        original = monitor.read_text()
        for broken in (original.replace('max(T)', 'areaAverage(T)'), original.replace('343.05', 'nan'),
                       original.replace('10 343.05', '9 343.05'), original.replace('185', '100'),
                       original + '10 343.05\n'):
            monitor.write_text(broken)
            with self.assertRaises(ValueError):
                summarize(self.root, 'solve')
