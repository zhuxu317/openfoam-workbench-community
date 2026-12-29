import copy,json,sys
from pathlib import Path
import tempfile,unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
from fastapi import HTTPException
from core import post_processing as post,jobs,case_access


class NativeResultsTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup);self.base=Path(temp.name);self.case=self.base/'case';self.case.mkdir()
        self.registry=patch.object(jobs,'_REGISTRY',jobs.JobRegistry(self.base/'jobs.db'));self.registry.start();self.addCleanup(self.registry.stop)
        self.native(self.case)

    def native(self,case):
        (case/'system').mkdir(parents=True,exist_ok=True)
        (case/'system/controlDict').write_text('application chtMultiRegionSimpleFoam; functions { flux_air { type wallHeatFlux; region air; patches (air_to_plate); } custom { type vendorHeatFlux; fields (T); } }')
        for time in ('0','1000'):
            for region in ('air','plate'):
                path=case/time/region/'T';path.parent.mkdir(parents=True,exist_ok=True)
                path.write_text('FoamFile { class volScalarField; object T; } dimensions [0 0 0 1 0 0 0]; internalField uniform 300;')
        boundary=case/'constant/air/polyMesh/boundary';boundary.parent.mkdir(parents=True,exist_ok=True)
        boundary.write_text('/* native header */\nFoamFile { class polyBoundaryMesh; }\n// * * OpenFOAM separator\n1\n(\nair_to_plate { type mappedWall; nFaces 10; startFace 0; }\n)\n// End')
        path=case/'postProcessing/air/flux_air/0/wallHeatFlux.dat';path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text('# Time patch min max integral\n0 air_to_plate -3 5 0\n1 air_to_plate -2 7 0.12\n1 other_wall 1 2 -0.12\n')
        (case/'log.chtMultiRegionSimpleFoam').write_text('Time = 1000\nEnd\n')

    def test_named_scene_only_save_preserves_other_definitions_and_native_inputs(self):
        revision=case_access.revision(self.case)
        plan=post.save_plan(self.case,post.Plan(locations=[post.Location(id='wall',name='Wall',kind='patch',patches=['air_to_plate'])],
            quantities=[post.Quantity(id='q',name='Heat rate',operation='integral')]),post.read_plan(self.case)['revision'],revision)
        scene=post.Scene(id='temperature',name='Temperature overview',view=post.SceneView(mode='results',
            settings={'field':'customT','snapshot':'case_1000','range':{'auto':False,'min':273.,'max':400.}},
            camera=post.SceneCamera(position=(1,2,3),focalPoint=(0,0,0),viewUp=(0,0,1))))
        result=post.save_scene(self.case,scene,'',plan['revision'],revision)
        self.assertEqual(plan['document']['locations'],result['document']['locations'])
        self.assertEqual(plan['document']['quantities'],result['document']['quantities'])
        self.assertEqual('customT',result['document']['scenes'][0]['view']['settings']['field'])
        with self.assertRaises(HTTPException) as error:post.save_scene(self.case,scene,'',plan['revision'],revision)
        self.assertEqual(409,error.exception.status_code)
        removed=post.save_scene(self.case,None,scene.id,result['revision'],revision)
        self.assertEqual([],removed['document']['scenes']);self.assertEqual(revision,case_access.revision(self.case))
        self.assertEqual([],jobs.all_jobs())

    def test_scene_schema_accepts_intent_only_but_rejects_invalid_cameras_and_unbounded_settings(self):
        self.assertIsNone(post.Scene(id='legacy',name='Existing intent').view)
        for camera in ({'position':[0,0,0],'focalPoint':[0,0,0],'viewUp':[0,0,1]},
                       {'position':[float('inf'),0,0],'focalPoint':[0,0,0],'viewUp':[0,0,1]}):
            with self.assertRaises(ValueError):post.SceneCamera.model_validate(camera)
        for settings in ({'x':float('nan')},{'custom':'x'*24001}):
            with self.assertRaises(ValueError):post.SceneView(mode='geometry',settings=settings)

    def test_scene_inventory_never_converts_or_builds_derived_surfaces(self):
        from api import results
        (self.case/'constant/air/polyMesh/points').write_text('prepared mesh')
        before={p.relative_to(self.case).as_posix():p.read_bytes() for p in self.case.rglob('*') if p.is_file()}
        with (patch.object(results,'_run_foam_to_vtk',side_effect=AssertionError('No conversion')),
              patch.object(results,'_build_result_surfaces',side_effect=AssertionError('No derived output')),
              patch.object(results,'_static_case_prefix',return_value='/fixture')):
            with self.assertRaises(HTTPException) as error:results._materialize_vtk_response(self.case,False,'air',existing_only=True)
            self.assertEqual(409,error.exception.status_code)
            (self.case/'VTK_air/air').mkdir(parents=True);(self.case/'VTK_air/air/placeholder').write_text('prepared')
            result=results._materialize_vtk_response(self.case,False,'air',existing_only=True,static_prefix='/fixture')
            self.assertEqual('air',result.region);self.assertEqual([],result.snapshots)
        self.assertEqual(before,{p.relative_to(self.case).as_posix():p.read_bytes() for p in self.case.rglob('*') if p.is_file() and 'VTK_air' not in p.parts})

    def test_scene_inventory_reuses_only_existing_fresh_internal_surface_cache(self):
        from api import results
        import os
        snapshot=self.case/'VTK/case_1';snapshot.mkdir(parents=True)
        native=snapshot/'internal.vtu';native.write_text('<VTKFile/>')
        surface=self.case/'postProcessing/resultPreview/case_1/internal_surface.vtp'
        surface.parent.mkdir(parents=True);surface.write_text('<VTKFile/>')
        before={p.relative_to(self.case).as_posix():p.read_bytes() for p in self.case.rglob('*') if p.is_file()}
        with (patch.object(results,'_run_foam_to_vtk',side_effect=AssertionError('No conversion')),
              patch.object(results,'_build_result_surfaces',side_effect=AssertionError('No cache builder')),
              patch.object(results,'_static_case_prefix',return_value='/fixture')):
            value=results._materialize_vtk_response(self.case,False,'region0',existing_only=True)
            self.assertEqual('case_1',value.internal_surfaces[0].snapshot)
            self.assertIsNone(value.internal_surfaces[0].points)
            self.assertIsNone(value.internal_surfaces[0].cells)
            self.assertEqual('/fixture/postProcessing/resultPreview/case_1/internal_surface.vtp',value.internal_surfaces[0].static_url)
            self.assertEqual(before,{p.relative_to(self.case).as_posix():p.read_bytes() for p in self.case.rglob('*') if p.is_file()})
            os.utime(surface,ns=(0,0))
            self.assertEqual([],results._materialize_vtk_response(self.case,False,'region0',existing_only=True).internal_surfaces)

            refreshed = surface.with_name("internal_surface_v2.vtp")
            refreshed.write_text(
                '<VTKFile type="PolyData"><PolyData><Piece NumberOfPoints="441" NumberOfVerts="0" '
                'NumberOfLines="0" NumberOfStrips="0" NumberOfPolys="400"></Piece></PolyData></VTKFile>'
            )
            cached = results._existing_result_surfaces(self.case, [snapshot], "/fixture")
            self.assertEqual("/fixture/postProcessing/resultPreview/case_1/internal_surface_v2.vtp", cached[0].static_url)
            self.assertEqual((441, 400), (cached[0].points, cached[0].cells))
            surface.touch()
            os.utime(refreshed, ns=(0, 0))
            self.assertEqual([], results._existing_result_surfaces(self.case, [snapshot], "/fixture"))

    def test_preview_counts_include_all_cell_types_and_distinguish_unknown(self):
        from api.results import _cached_surface_counts
        path = self.case / "preview.vtp"
        header = ('<Piece NumberOfLines="2" NumberOfVerts="1" NumberOfPoints="28" '
                  'NumberOfStrips="3" NumberOfPolys="10">')
        path.write_text(header)
        self.assertEqual((28, 16), _cached_surface_counts(path))
        path.write_text(header.replace('NumberOfPoints="28"', 'NumberOfPoints="bad"'))
        self.assertEqual((None, None), _cached_surface_counts(path))
        path.write_text(" " * 8192 + header)
        self.assertEqual((None, None), _cached_surface_counts(path))

    def test_result_convergence_keeps_region_and_linear_tolerances_distinct(self):
        path = self.case / 'system/air/fvSolution'
        path.parent.mkdir()
        path.write_text('solvers { p { tolerance 1e-8; relTol 0; } } SIMPLE { residualControl { p 1e-4; } }')
        (self.case / 'log.solver').write_text('Time = 3\nTime = 4\nSolving for p, Initial residual = 0.1, Final residual = 1e-6, No Iterations 2\n')
        data = post.catalog(self.case)['sources'][0]['convergence']
        self.assertEqual(data['files'], ['system/air/fvSolution'])
        self.assertEqual([(r['kind'],r['value']) for r in data['controls']],
                         [('linear','1e-8'), ('linear','0'), ('residualControl','1e-4')])
        self.assertEqual(data['samples'][0]['time'], 4)
        self.assertEqual(data['samples'][0]['residuals']['p']['final'], 1e-6)
        self.assertIn('residualControl',post.evidence(self.case,'case',data['files'][0])['text'])

    def test_inventory_is_read_only_and_keeps_native_regions_types_and_zero_initial_state(self):
        before={p.relative_to(self.case).as_posix():p.read_bytes() for p in self.case.rglob('*') if p.is_file()}
        with patch('subprocess.run',side_effect=AssertionError('No native execution')):
            catalog=post.catalog(self.case)
        source=catalog['sources'][0]
        self.assertEqual(['0','1000'],source['times']);self.assertEqual(['air','plate'],source['regions'])
        self.assertEqual({'wallHeatFlux','vendorHeatFlux'},{o['type'] for o in source['objects']})
        self.assertTrue(any(f['initial'] for f in source['fields']));self.assertTrue(any(not f['initial'] for f in source['fields']))
        self.assertEqual('air_to_plate',source['patches'][0]['name'])
        self.assertEqual(before,{p.relative_to(self.case).as_posix():p.read_bytes() for p in self.case.rglob('*') if p.is_file()})

    def test_only_registered_case_owned_run_directories_are_discovered_and_staleness_is_explicit(self):
        orphan=self.case/'.prepfoam/results/cht/orphan';self.native(orphan)
        job=jobs.new(str(self.case),str(self.base/'job.log'),kind='cht-verification',input_revision=case_access.revision(self.case))
        native=self.case/f'.prepfoam/results/cht/{job.id}';self.native(native)
        other=self.base/'other';other.mkdir();foreign=jobs.new(str(other),str(self.base/'foreign.log'),kind='cht-verification')
        sources=post.catalog(self.case)['sources'];self.assertEqual(['case','cht:'+job.id],[s['id'] for s in sources])
        self.assertTrue(sources[1]['current'])
        (self.case/'system/controlDict').write_text('application changedFoam;')
        self.assertFalse(post.catalog(self.case)['sources'][1]['current'])
        with self.assertRaises(HTTPException):post.select_source(self.case,'cht:'+foreign.id)
        with self.assertRaises(HTTPException):post.select_source(self.case,'cht:orphan')

    def test_numeric_table_preserves_signed_zero_values_patch_groups_and_bounded_sources(self):
        source=post.catalog(self.case)['sources'][0];row=source['tables'][0]
        value=post.table(self.case,'case',row['id']);series={s['name']:s['points'] for s in value['series']}
        self.assertEqual([[0.,0.],[1.,.12]],series['air_to_plate · integral'])
        self.assertEqual([[1.,-.12]],series['other_wall · integral'])
        self.assertEqual('Iteration',value['axis']);self.assertFalse(value['tail_only'])
        selected=post.table(self.case,'case',row['id'],point_limit=2,series_limit=1,preferred_series=['air_to_plate · integral'])
        self.assertEqual('air_to_plate · integral',selected['series'][0]['name'])
        self.assertEqual([[0.,0.],[1.,.12]],selected['series'][0]['points'])
        raw=post.evidence(self.case,'case',row['path']);self.assertTrue(raw['read_only']);self.assertIn('# Time',raw['text'])
        with self.assertRaises(HTTPException):post.evidence(self.case,'case','../private')
        with self.assertRaises(HTTPException):post.table(self.case,'case','unknown')

    def test_literal_local_includes_are_bounded_and_dynamic_entries_remain_unresolved(self):
        (self.case/'system/controlDict').write_text('functions {\n#include "reports"\n#includeFunc vendorMetric\n}')
        (self.case/'system/reports').write_text('myReport { type probes; fields (T); }\n#include "reports"\n')
        objects,unknown=post.observed_functions(self.case)
        self.assertEqual(['myReport'],[o['name'] for o in objects]);self.assertTrue(any('vendorMetric' in u['expression'] for u in unknown))
        (self.case/'system/reports').unlink()
        (self.base/'outside').write_text('secret')
        (self.case/'system/reports').symlink_to(self.base/'outside')
        with self.assertRaises(HTTPException) as caught:post.catalog(self.case)
        self.assertEqual(403,caught.exception.status_code)

    def test_definitions_preview_cas_reference_validation_and_native_revision_are_independent(self):
        before=case_access.revision(self.case);saved=post.read_plan(self.case)
        document=post.Plan(locations=[post.Location(id='inlet',name='Inlet surface',kind='patch',region='air',patches=['air_to_plate'])],
             quantities=[post.Quantity(id='temperature',name='Inlet mean temperature',location_id='inlet',operation='areaAverage',unit='K')])
        post.save_plan(self.case,document,saved['revision'],before,True)
        self.assertFalse((self.case/post.DOCUMENT).exists())
        result=post.save_plan(self.case,document,saved['revision'],before)
        self.assertEqual(before,case_access.revision(self.case));self.assertFalse(result['native_files_changed'])
        with self.assertRaises(HTTPException) as caught:post.save_plan(self.case,document,saved['revision'],before)
        self.assertEqual(409,caught.exception.status_code)
        invalid=document.model_dump();invalid['quantities'][0]['location_id']='missing'
        with self.assertRaises(ValueError):post.Plan.model_validate(invalid)
        with self.assertRaises(ValueError):post.Location(id='bad',name='bad',kind='plane',normal=[0,0,0])
        invalid=copy.deepcopy(document.model_dump());invalid['locations'][0]['origin']=[float('nan'),0,0]
        with self.assertRaises(ValueError):post.Plan.model_validate(invalid)

    def test_field_headers_support_compression_and_missing_outputs_do_not_invent_results(self):
        import gzip
        p=self.case/'1000/air/U.gz'
        with gzip.open(p,'wt') as handle:handle.write('FoamFile { class volVectorField; object U; } dimensions [0 1 -1 0 0 0 0];')
        source=post.catalog(self.case)['sources'][0]
        self.assertIn('U',[f['name'] for f in source['fields']]);self.assertFalse(any(f['name']=='Cd' for f in source['fields']))
        empty=self.base/'empty';empty.mkdir()
        self.assertEqual([],post.catalog(empty)['sources'][0]['fields'])

    def test_sampled_coordinates_and_compressed_tables_keep_their_actual_first_axis(self):
        import gzip
        path=self.case/'postProcessing/cut/1000/line.xy.gz';path.parent.mkdir(parents=True)
        with gzip.open(path,'wt') as stream:stream.write('# distance T\n0 300\n1 310\n')
        observed=post.catalog(self.case)['sources'][0]
        row=next(t for t in observed['tables'] if t['file']=='line.xy.gz')
        result=post.table(self.case,'case',row['id'])
        self.assertEqual('distance · native coordinate',result['axis']);self.assertEqual('T',result['series'][0]['name'])
        self.assertEqual([[0.,300.],[1.,310.]],result['series'][0]['points']);self.assertFalse(result['head_only'])


from tests import test_codex_bridge as helpers
class PostProcessingTransportTests(unittest.TestCase):
    pair=helpers.CodexBridgeTests.pair
    call=helpers.CodexBridgeTests.call
    def setUp(self):
        helpers.CodexBridgeTests.setUp(self)
        from api import results
        self.client.app.include_router(results.router)

    def _cartesian_run(self):
        # Two cells, unequal widths. x=1 is their shared face, not two samples.
        mesh = self.case / 'constant/polyMesh'
        mesh.mkdir(parents=True, exist_ok=True)
        points = [(x, y, z) for x in (0, 1, 3) for y in (0, 2) for z in (0, 1)]
        faces = [(4, 5, 7, 6), (0, 1, 3, 2), (8, 9, 11, 10)]
        for ix in [0, 4]:
            for i, j in [(0, 1), (2, 3), (0, 2), (1, 3)]:
                faces.append((ix+i, ix+j, ix+j+4, ix+i+4))

        def write_list(name, kind, entries):
            text = 'FoamFile { format ascii; object %s; class %s; }\n' % (name, kind)
            (mesh / name).write_text(text + str(len(entries)) + '\n(\n' + '\n'.join(entries) + '\n)\n')

        write_list('points', 'vectorField', ['(%d %d %d)' % p for p in points])
        write_list('faces', 'faceList', ['4(%d %d %d %d)' % face for face in faces])
        write_list('owner', 'labelList', ['0', '0', '1'] + ['0']*4 + ['1']*4)
        write_list('neighbour', 'labelList', ['1'])
        time = self.case / '0.04'
        time.mkdir(exist_ok=True)
        field = time / 'U'
        field.write_text('FoamFile {format ascii; class volVectorField; object U;}\n'
                         'dimensions [0 1 -1 0 0 0 0]; internalField nonuniform List<vector> 2 '
                         '((0.02 1 0) (0.04 4 0));\n')
        return field

    def test_workbench_and_plugin_share_exact_saved_plane_and_read_only_velocity(self):
        field = self._cartesian_run()
        revision = case_access.revision(self.case)
        location = post.Location(id='mid', name='Mid section', kind='plane', origin=[1, 0, 0],
                                 normal=[-2, 0, 0], mesh_basis=post.mesh_basis(self.case, ''))
        plan = post.save_plan(self.case, post.Plan(locations=[location]), post.read_plan(self.case)['revision'], revision)
        args = {'location_id': 'mid', 'document_revision': plan['revision']}
        payload = {'case_id': self.record['case_id'], 'expected_revision': revision, 'request_id': 'section-read',
                   'action': {'kind': 'post_processing', 'command': {'mode': 'section', **args}}}
        before = {p: p.read_bytes() for p in self.case.rglob('*') if p.is_file()}
        with patch('subprocess.run', side_effect=AssertionError('No command allowed')):
            shared = self.call('POST', 'execute', payload)
            self.assertEqual(200, shared.status_code, shared.text)
            ui = self.client.get('/results/section', params={'case_path': str(self.case),
                                 'input_revision': revision, **args})
        self.assertEqual(200, ui.status_code, ui.text)
        self.assertEqual(shared.json()['post_processing'], ui.json())
        self.assertEqual(shared.json()['case_id'], self.record['case_id'])
        self.assertEqual(shared.json()['revision'], revision)
        self.assertEqual(before, {p: p.read_bytes() for p in self.case.rglob('*') if p.is_file()})
        self.assertIn('point (1.0 0 0);', ui.json()['dictionary'])
        sample = ui.json()['sample']
        self.assertEqual([.02, 1, 0], sample['mean_u_m_s'])
        self.assertEqual((1, 2., -.02, -2400.), (sample['cells'], sample['area_m2'], sample['normal_u_m_s'], sample['flow_l_min']))
        self.assertEqual('0.04/U', sample['field'])
        from core.section_sampling import observe
        location.normal = [0, 1, 0]
        location.origin = [0, 1, 0]
        weighted = observe(self.case, location)['sample']
        self.assertEqual((2, 3., 3.), (weighted['cells'], weighted['area_m2'], weighted['normal_u_m_s']))
        location.normal = [1, 1, 0]
        self.assertEqual('axisOnly', observe(self.case, location)['reason'])
        with self.assertRaises(HTTPException) as conflict:
            post.read_section(self.case, 'mid', '0'*64, revision)
        self.assertEqual(409, conflict.exception.status_code)
        field.write_text(field.read_text().replace('0 1 -1', '0 2 -2'))
        self.assertNotIn('sample', post.read_section(self.case, 'mid', plan['revision'], revision))
        field.unlink()
        self.assertNotIn('sample', post.read_section(self.case, 'mid', plan['revision'], revision))
        self.assertEqual([], jobs.all_jobs())

    def test_sampling_review_is_independent_until_the_exact_location_is_confirmed(self):
        native_revision = case_access.revision(self.case)
        definitions = post.read_plan(self.case)
        command = {
            'mode': 'stage-location-review',
            'document_revision': definitions['revision'],
            'review_revision': '',
            'location': {'id': 'section', 'name': 'Midspan', 'kind': 'plane', 'source_id': 'case',
                         'region': '', 'origin': [0.02, 0.01, 0], 'normal': [0, 0, 1],
                         'mesh_basis': post.mesh_basis(self.case, '')},
        }
        payload = {'case_id': self.record['case_id'], 'expected_revision': native_revision,
                   'request_id': 'section-review', 'action': {'kind': 'post_processing', 'command': command}}
        preview = self.call('POST', 'execute', {**payload, 'preview': True})
        self.assertEqual(200, preview.status_code, preview.text)
        self.assertEqual('validated', preview.json()['status'])
        self.assertFalse((self.case / post.LOCATION_REVIEW).exists())
        missing_normal = {**command, 'location': {k: v for k, v in command['location'].items() if k != 'normal'}}
        self.assertEqual(422, self.call('POST', 'execute', {**payload, 'action': {**payload['action'], 'command': missing_normal}}).status_code)

        staged = self.call('POST', 'execute', payload)
        self.assertEqual(200, staged.status_code, staged.text)
        self.assertEqual('location_review_staged', staged.json()['status'])
        self.assertEqual(staged.json(), self.call('POST', 'execute', payload).json())
        review = staged.json()['result']['location_review']
        self.assertEqual('pending', review['status'])
        self.assertFalse((self.case / post.DOCUMENT).exists())
        for endpoint in ('/results/catalog', '/results/definitions'):
            observed = self.client.get(endpoint, params={'case_path': str(self.case)})
            self.assertEqual(200, observed.status_code, observed.text)
            self.assertEqual(review, observed.json()['location_review'])

        different = {**command, 'location': {**command['location'], 'origin': [0, 0.1, 0]}}
        concurrent = {**payload, 'request_id': 'alternate-review', 'action': {'kind': 'post_processing', 'command': different}}
        self.assertEqual(409, self.call('POST', 'execute', concurrent).status_code)
        self.assertEqual(review, post.read_location_review(self.case, definitions))

        document = {**definitions['document'], 'locations': [review['location']]}
        via_browser = self.client.put('/results/definitions', json={
            'case_path': str(self.case), 'document': document,
            'expected_revision': definitions['revision'], 'input_revision': native_revision,
        })
        self.assertEqual(409, via_browser.status_code, via_browser.text)
        save = {'mode': 'save', 'document_revision': definitions['revision'],
                'review_revision': review['revision'], 'document': document}
        apply = {**payload, 'request_id': 'section-apply', 'action': {'kind': 'post_processing', 'command': save}}
        self.assertEqual(409, self.call('POST', 'execute', apply).status_code)
        without_review = {key: value for key, value in save.items() if key != 'review_revision'}
        self.assertEqual(409, self.call('POST', 'execute', {**apply,
            'action': {**apply['action'], 'command': without_review}}).status_code)
        tampered = {**document, 'locations': [{**review['location'], 'origin': [0, 0, 0]}]}
        self.assertEqual(409, self.call('POST', 'execute', {**apply, 'confirm': True,
            'action': {**apply['action'], 'command': {**save, 'document': tampered}}}).status_code)
        self.assertEqual(200, self.call('POST', 'execute', {**apply, 'preview': True}).status_code)
        self.assertFalse((self.case / post.DOCUMENT).exists())
        saved = self.call('POST', 'execute', {**apply, 'confirm': True})
        self.assertEqual(200, saved.status_code, saved.text)
        self.assertEqual('definitions_saved', saved.json()['status'])
        observed = self.client.get('/results/definitions', params={'case_path': str(self.case)}).json()
        self.assertEqual('stale', observed['location_review']['status'])
        self.assertEqual(document, observed['document'])
        self.assertEqual(native_revision, case_access.revision(self.case))
        self.assertEqual([], jobs.all_jobs())

    def test_sampling_review_expires_if_the_case_inputs_or_source_change(self):
        revision = case_access.revision(self.case)
        definitions = post.read_plan(self.case)
        location = {'id': 'probe', 'name': 'Point', 'kind': 'point', 'source_id': 'case',
                    'region': '', 'origin': [0.01, 0, 0], 'mesh_basis': '0' * 24}
        stage = {'mode': 'stage-location-review', 'document_revision': definitions['revision'],
                 'review_revision': '', 'location': location}
        payload = {'case_id': self.record['case_id'], 'expected_revision': revision, 'request_id': 'probe-stage',
                   'action': {'kind': 'post_processing', 'command': stage}}
        self.assertEqual(409, self.call('POST', 'execute', payload).status_code)
        location['mesh_basis'] = post.mesh_basis(self.case, '')
        self.assertEqual(200, self.call('POST', 'execute', payload).status_code)
        path = self.case / 'system/controlDict'
        path.write_text(path.read_text() + '\n// external saved edit\n')
        observed = self.client.get('/results/definitions', params={'case_path': str(self.case)}).json()
        self.assertNotEqual(revision, observed['input_revision'])
        self.assertEqual('stale', observed['location_review']['status'])
        self.assertEqual(definitions['revision'], observed['revision'])

    def test_plugin_and_ui_share_exact_definitions_without_jobs_or_native_mutation(self):
        revision=case_access.revision(self.case)
        payload={'case_id':self.record['case_id'],'expected_revision':revision,'request_id':'post-read',
                 'action':{'kind':'post_processing','command':{'mode':'catalog'}}}
        response=self.call('POST','execute',payload);self.assertEqual(200,response.status_code,response.text)
        plan=response.json()['post_processing']['plan'];document=plan['document']
        document['quantities']=[{'id':'custom','name':'Custom result','operation':'vendorOperation','notes':'Needs native review'}]
        payload.update(request_id='post-save',action={'kind':'post_processing','command':{'mode':'save','document_revision':plan['revision'],'document':document}})
        preview=self.call('POST','execute',{**payload,'preview':True});self.assertEqual(200,preview.status_code,preview.text)
        saved=self.call('POST','execute',payload);self.assertEqual(200,saved.status_code,saved.text)
        self.assertEqual(saved.json(),self.call('POST','execute',payload).json())
        self.assertEqual(revision,case_access.revision(self.case));self.assertEqual([],jobs.all_jobs())
        self.assertEqual(200,self.client.get('/codex-bridge/connections',headers=self.ui).status_code)
        current=self.client.get('/results/catalog',params={'case_path':str(self.case)});self.assertEqual(200,current.status_code,current.text)
        self.assertEqual('custom',current.json()['plan']['document']['quantities'][0]['id'])
        plan=self.client.get('/results/definitions',params={'case_path':str(self.case)}).json()
        scene={'id':'overview','name':'Overview','view':{'mode':'geometry','settings':{}}}
        saved=self.client.put('/results/scenes',json={'case_path':str(self.case),'expected_revision':plan['revision'],
            'input_revision':revision,'scene':scene})
        self.assertEqual(200,saved.status_code,saved.text)
        self.assertEqual('custom',saved.json()['document']['quantities'][0]['id'])
        payload.update(request_id='post-read-scene',action={'kind':'post_processing','command':{'mode':'catalog'}})
        shared=self.call('POST','execute',payload)
        self.assertEqual(200,shared.status_code,shared.text)
        self.assertEqual('overview',shared.json()['post_processing']['plan']['document']['scenes'][0]['id'])
        self.assertEqual(revision,case_access.revision(self.case));self.assertEqual([],jobs.all_jobs())
