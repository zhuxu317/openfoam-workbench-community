"""Offline declaration, publication and fail-closed Ventola checks. No executable is run."""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

from fastapi import HTTPException
from pydantic import ValidationError

from api.study import VentolaRequest
from core import case_access, case_preparation, cht_plate, jobs, project_environment, ventola_job, ventola_mesh
from core.boundary_review import boundary_review, VENTOLA
from core.case_configuration import Configuration, read_config
from core.solver_field_catalog import boundary_field_catalog
from core.tutorial_projects import TUTORIAL_ROOT


class VentolaTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name).resolve()
        self.case = self.root / 'cooling'
        shutil.copytree(TUTORIAL_ROOT / VENTOLA / 'case', self.case)
        self.enterContext(patch.object(jobs, '_REGISTRY', jobs.JobRegistry(self.root / 'test.sqlite3')))
        self.enterContext(patch.dict(os.environ, PREPFOAM_PLUGIN_DB=str(self.root / 'plugin.sqlite3')))

    def test_selection_sets_are_separate_case_documents(self):
        from api.study import SaveSurfaceSets, surface_sets, save_surface_sets
        self.enterContext(patch('api.study.resolve', return_value=self.case))
        before = case_access.portable_manifest(self.case)
        current = surface_sets(str(self.case))
        group = dict(name='所有壁面', group_id='selection:' + uuid4().hex,
                     member_ids=['air/walls', 'aluminium/walls'], surface_basis='plan:' + current['revision'])

        def save(snapshot, *groups):
            return save_surface_sets(SaveSurfaceSets(case_path=str(self.case), expected_revision=snapshot['revision'],
                document_revision=snapshot['document_revision'], groups=list(groups)))

        result = save(current, group)
        self.assertEqual(surface_sets(str(self.case))['groups'], [group])
        self.assertEqual(before, case_access.portable_manifest(self.case))
        self.assertEqual(result['revision'], current['revision'])
        with self.assertRaises(HTTPException) as conflict:
            save(current, group)
        self.assertEqual(conflict.exception.status_code, 409)
        for ids in (['walls'], ['air/walls', 'other/walls'], ['air/walls', 'air/walls']):
            with self.assertRaises(HTTPException) as invalid:
                save(result, dict(group, member_ids=ids))
            self.assertEqual(invalid.exception.status_code, 422)
        reused = dict(group, name='air only', group_id='selection:' + uuid4().hex, member_ids=['air/walls'])
        result = save(result, group, reused)
        self.assertEqual(len(result['groups']), 2)
        with self.assertRaises(HTTPException):
            save(result, dict(group, surface_basis='mesh:' + result['revision']))
        path = self.case / 'system' / 'blockMeshDict'
        path.write_text(path.read_text() + chr(10))
        with self.assertRaises(HTTPException) as stale:
            save(result, group)
        self.assertEqual(stale.exception.status_code, 409)
        self.assertEqual(surface_sets(str(self.case))['groups'], [group, reused])

    def test_block_sides_locate_regional_boundaries_without_meshing(self):
        before = case_access.revision(self.case)
        review = boundary_review(self.case, include_surfaces=True)
        sides = review['block_sides']
        self.assertEqual({k: len(v) for k, v in sides.items()},
                         {p['id']: p['source_face_count'] for p in review['patches']})

        def planes(name):
            result = set()
            for index, axis, high in sides[name]:
                box = review['blocks'][index]
                self.assertEqual(box['region'], name.split('/')[0])
                point = box['max' if high else 'min'][axis]
                result.add((axis, point))
            return result

        self.assertEqual(planes('air/inlet'), {(0, -0.1144)})
        self.assertEqual(planes('air/outlet'), {(0, 0.3432)})
        self.assertEqual(planes('aluminium/heat_source'), {(2, -0.0084)})
        self.assertEqual(planes('air/air_to_aluminium'), planes('aluminium/aluminium_to_air'))
        self.assertNotEqual(planes('air/walls'), planes('aluminium/walls'))
        self.assertFalse(set(map(tuple, sides['aluminium/heat_source'])) &
                         set(map(tuple, sides['aluminium/insulated_base'])))
        self.assertEqual(case_access.revision(self.case), before)
        self.assertNotIn('block_sides', boundary_review(self.case))
        path = self.case / 'system/blockMeshDict'
        path.write_text(path.read_text().replace('outlet { type patch;', 'inlet { type patch;', 1))
        broken = boundary_review(self.case, include_surfaces=True)
        self.assertIn('duplicate_patch', broken['issues'])
        self.assertNotIn('block_sides', broken)

    def test_region_ownership_and_pattern_fields_do_not_merge_walls(self):
        before = case_access.revision(self.case)
        review = boundary_review(self.case)
        self.assertEqual(review['issues'], [])
        self.assertEqual(review['regions'], ['air', 'aluminium'])
        self.assertEqual(sum(b['region'] == 'air' for b in review['blocks']), 262)
        self.assertEqual(len(review['blocks']), 397)
        self.assertEqual((review['external_faces'], review['interface_faces'], review['estimated_cells']), (518, 203, 1440814))
        self.assertEqual({p['id']: p['source_face_count'] for p in review['patches']}, {
            'air/inlet': 62, 'air/outlet': 62, 'air/walls': 243, 'air/air_to_aluminium': 203,
            'aluminium/walls': 64, 'aluminium/heat_source': 11, 'aluminium/insulated_base': 76,
            'aluminium/aluminium_to_air': 203,
        })
        self.assertFalse(any(p['generated'] or p['missing_fields'] for p in review['patches']))
        air = {f['field']: f for f in boundary_field_catalog(self.case, 'walls', region='air')}
        metal = {f['field']: f for f in boundary_field_catalog(self.case, 'walls', region='aluminium')}
        self.assertEqual((air['U']['patch_type'], air['U']['selector_kind']), ('noSlip', 'pattern'))
        self.assertNotIn('U', metal)
        self.assertEqual(metal['T']['patch_type'], 'zeroGradient')
        self.assertEqual(case_access.revision(self.case), before)

    def test_missing_field_and_misassigned_faces_are_explicit(self):
        (self.case / '0/air/U').unlink()
        review = boundary_review(self.case)
        self.assertIn('U', review['patches'][0]['missing_fields'])
        source = self.case / 'system/blockMeshDict'
        text = source.read_text()
        start = text.index('faces', text.index('boundary'))
        import re
        first, second = re.findall(r'\(\d+ \d+ \d+ \d+\)', text[start:])[:2]
        source.write_text(text[:start] + text[start:].replace(first, second, 1))
        review = boundary_review(self.case)
        self.assertEqual((review['duplicate_faces'], review['missing_faces']), (1, 1))
        self.assertEqual(review['blocks'], [])
        self.assertFalse(ventola_job.preview(self.case)['can_queue'])

    def test_closed_and_periodic_domains_do_not_assume_openings(self):
        case = self.root / 'closed'
        (case / 'system').mkdir(parents=True)
        source = case / 'system/blockMeshDict'
        base = '''scale 0.001;
vertices ((0 0 0)(1 0 0)(1 1 0)(0 1 0)(0 0 1)(1 0 1)(1 1 1)(0 1 1));
blocks (hex (0 1 2 3 4 5 6 7) (2 2 2) simpleGrading (1 1 1));
boundary (
sides { type wall; faces ((0 1 5 4)(2 6 7 3)(0 3 2 1)(4 5 6 7)); }
left { type wall; faces ((0 4 7 3)); }
right { type wall; faces ((1 2 6 5)); }
);'''
        for text in (base, base.replace('left { type wall;', 'left { type cyclic; neighbourPatch right;')
                     .replace('right { type wall;', 'right { type cyclic; neighbourPatch left;')):
            source.write_text(text)
            review = boundary_review(case)
            self.assertEqual(review['issues'], [])
            self.assertEqual(review['external_faces'], 6)
            self.assertEqual(review['blocks'][0]['max'], [.001] * 3)
            self.assertFalse(any(p['issues'] for p in review['patches']))
        source.write_text(text.replace('neighbourPatch left;', 'neighbourPatch broken;'))
        self.assertTrue(any('interface_pair' in p['issues'] for p in boundary_review(case)['patches']))

    def test_two_layer_keeps_own_topology_and_ventola_cannot_prepare_through_it(self):
        thermal = self.root / 'plate'
        config = Configuration.model_validate(cht_plate.example_configuration())
        for name, text in cht_plate.files(config).items():
            path = thermal / name
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_text(text)
        review = boundary_review(thermal)
        self.assertIsNone(review['adapter'])
        self.assertEqual(len(review['patches']), 6)
        self.assertEqual({row['id'] for row in review['patches'] if row['name'] == 'sides'}, {'air/sides', 'plate/sides'})
        self.assertFalse(any(p['issues'] for p in review['patches']))
        checked = case_preparation.assess(read_config(self.case), index={'tutorials': []})
        self.assertFalse(checked['can_generate'])
        self.assertIsNone(checked['selected_profile']['adapter'])
        self.assertIn('regional_mesh_review', {r['code'] for r in checked['findings']})

    def test_planned_tutorial_rows_are_read_only_and_never_native_fields(self):
        for tutorial, names in (
                ('cht-two-layer-tutorial', {'air/cold', 'air/sides', 'air/air_to_plate',
                                            'plate/hot', 'plate/sides', 'plate/plate_to_air'}),
                ('car-aero-tutorial', {'inlet', 'outlet'}),
                ('datacenter-cooling-tutorial', {'supply', 'return'})):
            case = self.root / tutorial
            shutil.copytree(TUTORIAL_ROOT / tutorial / 'case', case)
            before = case_access.revision(case)
            review = boundary_review(case)
            self.assertEqual({p['id'] for p in review['patches']}, names)
            self.assertTrue(all(p['planned'] and not p['generated'] and not p['missing_fields']
                                and not p['fields'] for p in review['patches']))
            self.assertEqual(boundary_review(case, fields=False)['patches'], [])
            self.assertEqual(case_access.revision(case), before)
            if 'plate/hot' in names:
                self.assertEqual((len(review['blocks']), review['estimated_cells']), (2, 320))
                self.assertEqual((review['external_faces'], review['interface_faces']), (10, 1))
                hot = next(p for p in review['patches'] if p['id'] == 'plate/hot')
                self.assertEqual(hot['parameters']['hot_temperature'], {'value': 350, 'unit': 'K'})
                self.assertFalse((case / 'system').exists())
                self.assertFalse((case / 'constant').exists())
            (case / 'constant/polyMesh').mkdir(parents=True, exist_ok=True)
            self.assertFalse(boundary_review(case).get('planned'))

    def test_historical_carton_gas_boundary_reads_root_dictionary_only(self):
        review = boundary_review(TUTORIAL_ROOT / 'fm-cartons-tutorial/case')
        self.assertTrue(review['historical_root'])
        self.assertEqual({p['id'] for p in review['patches']}, {'sideOpen', 'ground', 'outlet'})
        for row in review['patches']:
            self.assertFalse(row['generated'])
            self.assertIn('U', row['fields'])
            self.assertEqual(row['provenance'], 'system/blockMeshDict')

    def test_fresh_tutorial_layout_preserves_exact_mesh_contract(self):
        from core.tutorial_projects import install_tutorial
        from openfoam_dict import format_generated_foam, dictionary_evidence
        fresh = self.root / 'fresh'
        fresh.mkdir()
        install_tutorial(fresh, VENTOLA)
        ventola_mesh.validate_case(self.case)
        ventola_mesh.validate_case(fresh)
        count = 0
        for path in self.case.rglob('*'):
            if not path.is_file() or not path.read_bytes().startswith(b'FoamFile '):
                continue
            count += 1
            before = path.read_text()
            after = (fresh / path.relative_to(self.case)).read_text()
            self.assertTrue(after.startswith('FoamFile\n{\n    version 2.0;\n'), path)
            self.assertEqual(format_generated_foam(after), after, path)
            def entries(value):
                return [(e['path'], e['value']) for e in dictionary_evidence(value)['entries']]
            self.assertEqual(entries(before), entries(after), path)
        self.assertEqual(count, 28)
        solid = (fresh / 'constant/aluminium/thermophysicalProperties').read_text()
        self.assertIn('    thermodynamics\n    {\n        Cp 897;\n        Hf 0;\n    }', solid)
        self.assertIn('        kappa 209;', solid)
        blocks = fresh / 'system/blockMeshDict'
        self.assertIn('vertices\n(\n    (', blocks.read_text())
        self.assertEqual(boundary_review(fresh)['issues'], [])
        blocks.write_text(blocks.read_text().replace('scale 1;', 'scale 2;'))
        with self.assertRaisesRegex(ValueError, 'Template mismatch'):
            ventola_mesh.validate_case(fresh)

    def test_only_pinned_template_files_and_no_solver(self):
        files = ventola_mesh.recipe()
        self.assertNotIn('functions', files['system/controlDict'])
        self.assertFalse(any(name.startswith('0/') for name in files))
        self.assertEqual(ventola_mesh.LOGS, ('blockMesh', 'splitMeshRegions', 'checkMesh', 'foamToVTK'))
        self.assertIn('-no-fields', ventola_job.COMMANDS[-1])
        for name in ('system/blockMeshDict', 'constant/regionProperties'):
            path = self.case / name
            original = path.read_text()
            path.write_text(original + '\n')
            with self.assertRaisesRegex(ValueError, 'Template mismatch'):
                ventola_mesh.validate_case(self.case)
            path.write_text(original)
        (self.case / '0/air/T').write_text('boundaryField {}')
        with self.assertRaisesRegex(ValueError, 'temperature interface'):
            ventola_mesh.validate_case(self.case)

    def test_no_host_or_wrong_version_no_queue_or_input_changes(self):
        initial = case_access.revision(self.case)
        plan = ventola_job.preview(self.case)
        self.assertEqual(plan['reason'], 'binding_required')
        for version, reason in [('v2206', 'runtime_mismatch'), ('v2306', 'host_review_required')]:
            record = {'binding': {'application': 'chtMultiRegionSimpleFoam', 'version': version}}
            with patch.object(project_environment, 'stored', return_value=record):
                plan = ventola_job.preview(self.case)
                self.assertEqual(plan['reason'], reason)
                request = dict(case_path=str(self.case), expected_revision=initial,
                               preview_hash=plan['preview_hash'], request_id=str(uuid4()))
                with self.assertRaises(ValidationError):
                    VentolaRequest(**request, confirm=False)
                with self.assertRaises(ValidationError):
                    VentolaRequest(**request, confirm=True, commands=[])
                with self.assertRaises(HTTPException) as caught:
                    ventola_job.start(self.case, VentolaRequest(**request, confirm=True))
                self.assertEqual(caught.exception.detail['code'], reason)
        self.assertEqual(jobs.all_jobs(), [])
        self.assertEqual(initial, case_access.revision(self.case))
        (self.case / '0/air/U').unlink()
        with self.assertRaises(HTTPException) as caught:
            ventola_job.start(self.case, VentolaRequest(**request, confirm=True))
        self.assertEqual(caught.exception.status_code, 409)

    def test_protect_existing_mesh_results_links_and_block_failed_checks(self):
        for name in ['constant/polyMesh', 'constant/air/polyMesh', 'postProcessing', '100', '.prepfoam/results']:
            target = self.case / name
            target.mkdir()
            with self.assertRaises(ValueError):
                ventola_mesh.empty_target(self.case)
            target.rmdir()
        link = self.case / 'constant/aluminium/polyMesh'
        link.symlink_to(self.root / 'missing')
        with self.assertRaises(HTTPException):
            ventola_mesh.empty_target(self.case)
        for cmd in ventola_job.COMMANDS:
            text = f"Build : OPENFOAM=2306\nExec : {' '.join(cmd)}\n"
            if cmd[0] == 'checkMesh':
                text += 'Mesh stats air\nMesh OK.\nMesh stats aluminium\nFailed 1 mesh checks.\n'
            (self.root / ('log.' + cmd[0])).write_text(text + 'End\n')
        with self.assertRaisesRegex(ValueError, 'both Ventola regions'):
            ventola_mesh._logs(self.root)
        (self.root / 'log.splitMeshRegions').write_text('Build : OPENFOAM=2306\nExec : splitMeshRegions\nEnd\n')
        with self.assertRaisesRegex(ValueError, 'Incomplete native log: splitMeshRegions'):
            ventola_mesh._logs(self.root)

    def test_boundary_fragment_is_not_a_generated_region(self):
        folder = self.case / 'constant/air/polyMesh'
        folder.mkdir()
        (folder / 'boundary').write_text('1\n( inlet { type patch; nFaces 6188; startFace 0; } )')
        row = next(p for p in boundary_review(self.case)['patches'] if p['id'] == 'air/inlet')
        self.assertFalse(row['generated'])
        self.assertIn('incomplete_mesh', row['issues'])
        with self.assertRaisesRegex(ValueError, 'VTP patch or time'):
            ventola_mesh._surface(b"<!-- patch='outlet' time='constant' index='0' -->", 'inlet', 6188)

    def test_duplicate_request_reads_previous_failure_and_never_requeues(self):
        preview = ventola_job.preview(self.case)
        request = VentolaRequest(case_path=str(self.case), expected_revision=preview['revision'],
                                 preview_hash=preview['preview_hash'], request_id=str(uuid4()), confirm=True)
        previous = SimpleNamespace(case_path=str(self.case), id='prior', status='failed', error='cancelled',
                                   extra=dict(kind=ventola_mesh.KIND, request_id=request.request_id, stage='queued',
                                              input_revision=preview['revision'], plan=preview))
        with patch.object(jobs, 'all_jobs', return_value=[previous]), patch.object(jobs, 'new') as new:
            self.assertEqual(ventola_job.start(self.case, request)['job_id'], 'prior')
            with self.assertRaises(HTTPException) as conflict:
                ventola_job.start(self.case, request.model_copy(update={'preview_hash': '0' * 64}))
            self.assertEqual(conflict.exception.status_code, 409)
            new.assert_not_called()
        self.assertEqual(jobs.all_jobs(), [])

    @unittest.skipUnless(os.getenv('PREPFOAM_TEST_VENTOLA_MESH'), 'Requires independent stock v2306 mesh outputs')
    def test_native_pair_transaction_reopen_and_surface_currency(self):
        from core.case_inspection import build_case_inspection, inspection_current
        source = Path(os.environ['PREPFOAM_TEST_VENTOLA_MESH']).resolve(strict=True)
        before = case_access.revision(self.case)
        rename = Path.rename

        def fail_second(path, target):
            if target.parent == self.case / 'constant/aluminium/polyMesh':
                raise OSError('interrupted second region')
            return rename(path, target)

        with patch.object(Path, 'rename', fail_second), self.assertRaisesRegex(OSError, 'interrupted second'):
            ventola_mesh.publish(self.case, source, before)
        self.assertEqual(case_access.revision(self.case), before)
        ventola_mesh.empty_target(self.case)
        record = ventola_mesh.publish(self.case, source, before)
        report = build_case_inspection(self.case, 'cooling', case_access.revision)
        self.assertEqual(report['mesh']['synchronization'], 'recorded_inputs_current')
        self.assertEqual(report['mesh']['quality_status'], 'regional_check_recorded')
        self.assertFalse(report['overall']['qualified_to_run'])
        self.assertTrue(inspection_current(self.case, record['revision'], report))
        self.assertEqual(record['source'], 'independent_import')
        self.assertEqual(jobs.all_jobs(), [])
        self.assertEqual(len(record['surfaces']), 8)
        for name, sha in record['surfaces'].items():
            region, patch_name = name.removesuffix('.vtp').split('/')
            args = self.case, region, patch_name, record['revision'], sha
            self.assertEqual(ventola_mesh.surface(*args), (self.case / ventola_mesh.RESULT / name).read_bytes())
        inlet = self.case / ventola_mesh.RESULT / 'air/inlet.vtp'
        args = self.case, 'air', 'inlet', record['revision'], record['surfaces']['air/inlet.vtp']
        inlet.write_bytes(inlet.with_name('outlet.vtp').read_bytes())
        with self.assertRaises(HTTPException) as caught:
            ventola_mesh.surface(*args)
        self.assertEqual(caught.exception.status_code, 409)
        inlet.unlink()
        self.assertFalse(inspection_current(self.case, record['revision'], report))
        self.assertEqual(ventola_mesh.evidence(self.case)['freshness'], 'stale')


if __name__ == '__main__':
    unittest.main()
