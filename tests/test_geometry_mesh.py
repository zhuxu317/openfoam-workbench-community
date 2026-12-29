"""Receipt guards plus opt-in, independently staged stock-2306 CAD meshing."""
import copy
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from fastapi import HTTPException
from core import case_access, geometry_mesh as mesh, geometry_studio as studio, jobs


class PlanTests(unittest.TestCase):
    def test_inlet_outlet_follow_direction_and_keep_all_four_side_faces(self):
        faces = {'-X':'(0 4 6 2)', '+X':'(1 3 7 5)', '-Y':'(0 1 5 4)', '+Y':'(2 6 7 3)',
                 '-Z':'(0 2 3 1)', '+Z':'(4 5 7 6)'}
        for name, face in faces.items():
            value = mesh.MeshPlan(revision='r000001', bodies=['obstacle'], inlet_face=name,
                                  domain_min=[-2,-2,-2], domain_max=[4,3,3], location=[-1,-1,-1])
            block = mesh.dictionaries(value)['system/blockMeshDict']
            opposite = ('-' if name[0] == '+' else '+') + name[1]
            self.assertIn('inlet { type patch; faces (' + face + '); }', block)
            self.assertIn('outlet { type patch; faces (' + faces[opposite] + '); }', block)
            for item in faces.values():
                self.assertEqual(block.count(item), 1)

    def test_external_mesh_plan_has_explicit_bounded_units_and_budget(self):
        value = dict(revision='r000001', bodies=['obstacle'], domain_min=[-2,-2,-2], domain_max=[4,3,3], location=[-1,-1,-1])
        valid = mesh.MeshPlan(**value)
        files = mesh.dictionaries(valid)
        self.assertIn('locationInMesh (-1 -1 -1)', files['system/snappyHexMeshDict'])
        self.assertIn('scale 1;', files['system/blockMeshDict'])
        for change in [dict(cells=[80,80,80]), dict(location=[-2,0,0]), dict(bodies=['bad/name']), dict(refinement=4), dict(max_cells=500001)]:
            with self.assertRaises(ValueError): mesh.MeshPlan(**{**value, **change})


@unittest.skipUnless(os.environ.get('PREPFOAM_NATIVE_GEOMETRY_MESH') == '1', 'Explicit stock-2306 geometry-to-native-mesh gate')
class NativeMeshTests(unittest.TestCase):
    def test_real_cad_native_mesh_publication_display_freshness_and_recovery(self):
        root = Path(tempfile.mkdtemp(prefix='ofw-native-geometry-mesh-'))
        self.addCleanup(lambda: print('Native geometry mesh evidence:', root))
        case = root / 'case'; (case / 'system').mkdir(parents=True); (case / 'constant').mkdir()
        (case / 'system/controlDict').write_text('application simpleFoam;\n')
        native_before = (case / 'system/controlDict').read_bytes()
        with patch.object(jobs, '_REGISTRY', jobs.JobRegistry(root / 'jobs.sqlite3')):
            opened = studio.open_session(case, 'native-mesh', 'build123d', None)
            session = studio.GeometrySession(case, opened['session_id'])
            session.operation(studio.Operation(type='box', id='obstacle', size=[1,1,1]))
            manifest = session.commit(); studio.import_revision(case, manifest['revision'], None)
            plan = mesh.MeshPlan(revision=manifest['revision'], bodies=['obstacle'],
                domain_min=[-2,-2,-2], domain_max=[4,3,3], location=[-1,-1,-1], cells=[24,20,20], refinement=0, snap=False, max_cells=100000)
            (case / 'constant').rmdir()
            before = case_access.revision(case)
            reviewed = mesh.preview(case, plan)
            self.assertEqual(reviewed['runtime']['version'].lstrip('v'), '2306')
            self.assertFalse((case / 'constant/polyMesh').exists())
            self.assertEqual(case_access.revision(case), before)
            job, created = mesh.start(case, reviewed['preview_id'], before, True)
            self.assertTrue(created)
            repeated, created = mesh.start(case, reviewed['preview_id'], before, True)
            self.assertFalse(created); self.assertEqual(repeated.id, job.id)
            mesh.execute(case, job.id)
            record = jobs.get(job.id)
            self.assertEqual(record.status, 'done', record.error)
            result = mesh.status(case)
            self.assertEqual(result['status'], 'current', result)
            self.assertGreater(result['evidence']['quality']['cells'], 100)
            names = [row['name'] for row in mesh.display(case)['patches']]
            self.assertEqual(set(names), {'inlet', 'outlet', 'farfield', 'obstacle'})
            self.assertEqual(len(names), len(set(names)))
            self.assertEqual((case / 'system/controlDict').read_bytes(), native_before)
            self.assertFalse(any(case.glob('[1-9]*')))
            points = case / 'constant/polyMesh/points'; saved = points.read_bytes()
            points.write_bytes(saved + b'\n// external edit\n')
            self.assertEqual(mesh.status(case)['status'], 'stale')
            points.write_bytes(saved)
            self.assertEqual(mesh.status(case)['status'], 'current')
            reviewed = mesh.preview(case, plan)
            job, _ = mesh.start(case, reviewed['preview_id'], case_access.revision(case), True)
            mesh.execute(case, job.id)
            self.assertEqual(jobs.get(job.id).status, 'done', jobs.get(job.id).error)
            result = mesh.status(case)
            self.assertEqual(result['status'], 'current')
            previous = case / result['evidence']['previous_mesh']
            self.assertEqual((previous / 'points').read_bytes(), saved)
            saved = points.read_bytes()
            receipt_before = (case / mesh.RECORD).read_bytes()
            reviewed = mesh.preview(case, plan)
            job, _ = mesh.start(case, reviewed['preview_id'], case_access.revision(case), True)
            original_write = mesh.write_json
            def fail_receipt(path, value):
                if Path(path) == case / mesh.RECORD: raise OSError('Fixture receipt disk failure')
                return original_write(path, value)
            with patch.object(mesh, 'write_json', side_effect=fail_receipt):
                mesh.execute(case, job.id)
            self.assertEqual(jobs.get(job.id).status, 'failed')
            self.assertEqual(points.read_bytes(), saved)
            self.assertEqual((case / mesh.RECORD).read_bytes(), receipt_before)
            self.assertEqual(mesh.status(case)['status'], 'current')
            self.assertFalse(list((case / 'constant').glob('.geometry-mesh-*')))
            # Failed native inputs cannot replace the accepted mesh.
            reviewed = mesh.preview(case, plan)
            job, _ = mesh.start(case, reviewed['preview_id'], case_access.revision(case), True)
            request = Path(job.log_path).parent / 'request.json'
            data = studio.read_json(request); data['files']['system/snappyHexMeshDict'] = 'invalid dictionary;'
            studio.write_json(request, data)
            mesh.execute(case, job.id)
            self.assertEqual(jobs.get(job.id).status, 'failed')
            self.assertEqual(points.read_bytes(), saved)
            self.assertEqual(mesh.status(case)['status'], 'current')
            # Solver/field-only edits do not require re-meshing the same geometry.
            (case / 'system/controlDict').write_text('application simpleFoam; endTime 9;\n')
            self.assertEqual(mesh.status(case)['status'], 'current')
            active_path = case / 'geometry/active.json'; saved_active = active_path.read_bytes()
            current = studio.read_json(active_path); current['geometry_hash'] = 'f' * 64
            studio.write_json(active_path, current)
            self.assertEqual(mesh.status(case)['status'], 'stale')
            active_path.write_bytes(saved_active)
            (case / 'system/controlDict').write_bytes(native_before)
            self.assertEqual(mesh.status(case)['status'], 'current')
            from core.geometry_workbench import workflow_patch
            workflow = workflow_patch(case)
            workflow['caseStatus'].update(has_mesh=True, mesh_freshness='current')
            studio.write_json(root / 'fixture.json', {'workflow': workflow, 'display': mesh.display(case),
                'evidence': mesh.status(case)['evidence']})
            # Generic process recovery may see End, but publication must belong to this job.
            orphan = jobs.new(str(case), str(root / 'orphan.log'), kind='geometry-mesh')
            jobs.finish(orphan.id, 0)
            from api.geometry_studio import mesh_status
            from core import case_paths
            with patch.object(case_paths, 'DEFAULT_CASES_ROOT', root):
                projected = mesh_status(str(case), orphan.id)
            self.assertEqual(projected['status'], 'current')
            self.assertEqual(projected['job']['status'], 'failed')
            self.assertFalse(projected['job']['published'])


if __name__ == '__main__': unittest.main()
