import copy,io,json,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
from fastapi import HTTPException
from core import custom_systems as systems,case_access,jobs

def example():
    manifest=systems.Manifest(id='example.cad',version='1.0.0',name='External CAD',software='External desktop CAD',
        ports=[systems.Port(id='source',label='Source',direction='in',data_type='geometry'),systems.Port(id='result',label='Geometry',direction='out',data_type='geometry')],
        parameters=[systems.Parameter(name='length',label='Length',unit='mm',minimum=1,binding='D1@Sketch1')])
    return systems.Project(plugins=[systems.Plugin(manifest=manifest)],instances=[systems.Instance(id='body_a',type_id=manifest.id,title='Body A',values={'length':30}),systems.Instance(id='body_b',type_id=manifest.id,title='Body B',values={'length':20})])

class CustomSystemTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup);self.root=Path(temp.name);self.case=self.root/'case';self.case.mkdir()
        (self.case/'system').mkdir();(self.case/'system/controlDict').write_text('application simpleFoam;')
        registry=patch.object(jobs,'_REGISTRY',jobs.JobRegistry(self.root/'jobs.db'));registry.start();self.addCleanup(registry.stop)
        self.revision=case_access.revision(self.case)
    def save(self,document=None):return systems.save_project(self.case,document or example(),systems.read_project(self.case)['revision'],self.revision)

    def test_shared_registry_and_multiple_instances_preserve_native_inputs(self):
        before={p.relative_to(self.case):p.read_bytes() for p in self.case.rglob('*') if p.is_file()}
        with patch('subprocess.run',side_effect=AssertionError('No external execution')):
            saved=self.save();catalog=systems.catalog(self.case)
        self.assertEqual(['body_a','body_b'],[i['id'] for i in saved['document']['instances']])
        self.assertEqual(7,len(catalog['builtins']['systems']));self.assertFalse(catalog['execution']['automatic_cad_control'])
        for p,b in before.items():self.assertEqual(b,(self.case/p).read_bytes())
        self.assertEqual(self.revision,case_access.revision(self.case));self.assertEqual([],jobs.all_jobs())

    def test_layout_keeps_builtin_and_custom_positions_with_typed_links_and_revision_checks(self):
        document = example().model_dump()
        document.update(positions={'geometry':[16,28], 'simplefoam':[50,3], 'body_a':[18,53]},
                        links=[{'source':'geometry-out','target':'simplefoam-geometry-in'},
                               {'source':'body_a:result','target':'body_b:source'}])
        original = systems.read_project(self.case)
        saved = self.save(document)
        current = systems.read_project(self.case)
        self.assertEqual(saved['document']['positions'],document['positions'])
        self.assertEqual(current['document']['links'],document['links'])
        self.assertEqual(current['input_revision'],self.revision)
        with self.assertRaises(HTTPException) as conflict:
            systems.save_project(self.case,document,original['revision'],self.revision)
        self.assertEqual(conflict.exception.status_code,409)
        for point in ({'unknown_system':[50,50]}, {'geometry':[101,0]}):
            with self.assertRaises(ValueError):
                systems.Project.model_validate({**document,'positions':point})
        self.assertEqual(current,systems.read_project(self.case))

    def test_project_accepts_more_than_seven_instances_and_keeps_instance_identity(self):
        doc=example();doc.instances=[systems.Instance(id='body_'+str(i),type_id='example.cad',title='Body '+str(i)) for i in range(12)]
        saved=self.save(doc);self.assertEqual(12,len(saved['document']['instances']))

    def test_typed_ports_cycles_duplicates_and_unknown_parameters_are_rejected(self):
        doc=example().model_dump()
        for links in ([{'source':'body_a:result','target':'body_b:source'},{'source':'body_b:result','target':'body_a:source'}],
                      [{'source':'body_a:result','target':'report-results-in'}],
                      [{'source':'body_a:result','target':'simplefoam-geometry-in'},{'source':'body_b:result','target':'simplefoam-geometry-in'}]):
            with self.assertRaises(ValueError):systems.Project.model_validate({**doc,'links':links})
        for values in ({'length':0},{'length':True},{'unknown':30},{'length':float('inf')}):
            changed=copy.deepcopy(doc);changed['instances'][0]['values']=values
            with self.assertRaises(ValueError):systems.Project.model_validate(changed)
        valid=systems.Project.model_validate({**doc,'links':[{'source':'body_a:result','target':'simplefoam-geometry-in'}]})
        self.assertEqual(1,len(valid.links))

    def test_file_receipt_hash_parameter_snapshot_staleness_and_explicit_units(self):
        saved=self.save();content=b'solid fixture\nendsolid fixture\n'
        registered=systems.receive_file(self.case,'body_a','result','fixture.stl',io.BytesIO(content),'mm',True,saved['revision'],self.revision)
        record,path=systems.resolve_artifact(self.case,registered['artifact']['id'])
        self.assertEqual(content,path.read_bytes());self.assertEqual({'length':30},record['parameters'])
        self.assertEqual('recorded',registered['artifact_states'][record['id']])
        doc=registered['document'];doc['instances'][0]['values']['length']=40
        changed=systems.save_project(self.case,doc,registered['revision'],self.revision)
        self.assertEqual('stale',changed['artifact_states'][record['id']]);self.assertEqual(content,path.read_bytes())
        path.write_bytes(b'changed')
        with self.assertRaises(HTTPException):systems.resolve_artifact(self.case,record['id'])
        self.assertEqual(self.revision,case_access.revision(self.case))

    def test_conflict_preview_and_receipt_tampering_do_not_write(self):
        observed=systems.read_project(self.case)
        systems.save_project(self.case,example(),observed['revision'],self.revision,True)
        self.assertFalse((self.case/systems.DOCUMENT).exists())
        saved=self.save()
        with self.assertRaises(HTTPException) as conflict:systems.save_project(self.case,example(),observed['revision'],self.revision)
        self.assertEqual(409,conflict.exception.status_code)
        with self.assertRaises(HTTPException):systems.receive_file(self.case,'body_a','result','../x.step',io.BytesIO(b'x'),'mm',False,saved['revision'],self.revision)
        with self.assertRaises(HTTPException):systems.receive_file(self.case,'body_a','result','x.exe',io.BytesIO(b'x'),'mm',False,saved['revision'],self.revision)
        self.assertEqual(saved['revision'],systems.read_project(self.case)['revision'])

    def test_pinned_manifest_is_data_and_never_runs_git_hooks_or_shell(self):
        raw=json.dumps(example().plugins[0].manifest.model_dump()).encode()
        class Response(io.BytesIO):
            def geturl(self):return 'https://raw.githubusercontent.com/example/cad/'+'a'*40+'/system.json'
        with patch.object(systems,'urlopen',return_value=Response(raw)),patch('subprocess.run',side_effect=AssertionError('No code installation')):
            plugin=systems.fetch_git_manifest('https://github.com/example/cad','a'*40)
        self.assertEqual('a'*40,plugin.commit)
        for url,revision in [('file:///private','a'*40),('https://localhost/private','a'*40),('https://github.com/example/cad','main')]:
            with self.assertRaises(HTTPException):systems.fetch_git_manifest(url,revision)
        for change in ({'adapter':'shell'},{'entrypoint':'malicious.py'},{'min_workbench':'999.0.0'}):
            with self.assertRaises(ValueError):systems.Manifest.model_validate({**example().plugins[0].manifest.model_dump(),**change})

    def test_inbox_and_saved_document_links_cannot_escape_case(self):
        self.save();directory=self.case/'.prepfoam/system-artifacts';directory.symlink_to(self.root,target_is_directory=True)
        with self.assertRaises(HTTPException):systems.receive_file(self.case,'body_a','result','x.step',io.BytesIO(b'x'),'mm',False,systems.read_project(self.case)['revision'],self.revision)
        self.assertFalse((self.root/'body_a').exists())

    def test_registered_artifacts_require_archive_and_pinned_type_definitions(self):
        saved=self.save();registered=systems.receive_file(self.case,'body_a','result','x.step',io.BytesIO(b'fixture'),'mm',False,saved['revision'],self.revision)
        doc=copy.deepcopy(registered['document']);doc['artifacts']=[]
        with self.assertRaises(HTTPException):systems.save_project(self.case,doc,registered['revision'],self.revision)
        doc=copy.deepcopy(registered['document']);doc['plugins'][0]['manifest']['version']='2.0.0'
        with self.assertRaises(HTTPException):systems.save_project(self.case,doc,registered['revision'],self.revision)
        doc=copy.deepcopy(registered['document']);doc['instances'][0]['archived']=True
        self.assertTrue(systems.save_project(self.case,doc,registered['revision'],self.revision)['document']['instances'][0]['archived'])

    def test_remove_restore_and_hidden_builtin_layout_preserve_files_and_native_revision(self):
        saved=self.save();registered=systems.receive_file(self.case,'body_a','result','retained.step',io.BytesIO(b'original CAD'),'mm',True,saved['revision'],self.revision)
        record,path=systems.resolve_artifact(self.case,registered['artifact']['id'])
        doc=copy.deepcopy(registered['document']);doc['instances'][0]['archived']=True;doc['hidden_systems']=['geometry']
        removed=systems.save_project(self.case,doc,registered['revision'],self.revision)
        self.assertTrue(removed['document']['instances'][0]['archived']);self.assertEqual(['geometry'],systems.read_project(self.case)['document']['hidden_systems'])
        self.assertEqual(b'original CAD',path.read_bytes());self.assertEqual(record,systems.resolve_artifact(self.case,record['id'])[0])
        doc=removed['document'];doc['instances'][0]['archived']=False;doc['hidden_systems']=[]
        restored=systems.save_project(self.case,doc,removed['revision'],self.revision)
        self.assertFalse(restored['document']['instances'][0]['archived']);self.assertEqual(self.revision,case_access.revision(self.case));self.assertEqual([],jobs.all_jobs())
        for hidden in (['unknown'],['geometry','geometry']):
            with self.assertRaises(ValueError):systems.Project(hidden_systems=hidden)
        invalid=example().model_dump();invalid['hidden_systems']=['geometry'];invalid['links']=[{'source':'geometry-out','target':'body_a:source'}]
        with self.assertRaises(ValueError):systems.Project.model_validate(invalid)

from tests import test_codex_bridge as helpers
class SystemTransportTests(unittest.TestCase):
    pair=helpers.CodexBridgeTests.pair
    call=helpers.CodexBridgeTests.call
    def setUp(self):
        helpers.CodexBridgeTests.setUp(self)
        from api.systems import router
        self.client.app.include_router(router)
    def test_multipart_exchange_and_read_only_download_share_cas(self):
        revision=case_access.revision(self.case)
        saved=systems.save_project(self.case,example(),systems.read_project(self.case)['revision'],revision)
        data={'case_path':str(self.case),'instance_id':'body_a','port_id':'result','expected_revision':saved['revision'],'input_revision':revision,'units':'mm','parameters_confirmed':'true'}
        response=self.client.post('/systems/artifacts',data=data,files={'file':('sample.stl',b'solid sample\nendsolid sample\n','model/stl')})
        self.assertEqual(200,response.status_code,response.text);artifact=response.json()['artifact']
        downloaded=self.client.get('/systems/artifact',params={'case_path':str(self.case),'artifact_id':artifact['id']})
        self.assertEqual(b'solid sample\nendsolid sample\n',downloaded.content)
        self.assertIn('attachment',downloaded.headers['content-disposition'])
        stale=self.client.post('/systems/artifacts',data=data,files={'file':('sample.stl',b'changed','model/stl')})
        self.assertEqual(409,stale.status_code);self.assertEqual(revision,case_access.revision(self.case))
    def test_plugin_and_gui_share_definitions_request_and_file_receipts(self):
        revision=case_access.revision(self.case)
        operation={'case_id':self.record['case_id'],'expected_revision':revision,'request_id':'systems-catalog','action':{'kind':'custom_systems','command':{'mode':'catalog'}}}
        response=self.call('POST','execute',operation);self.assertEqual(200,response.status_code,response.text)
        project=response.json()['systems']['project']
        operation.update(request_id='systems-save',action={'kind':'custom_systems','command':{'mode':'save','document':example().model_dump(),'document_revision':project['revision']}})
        preview=self.call('POST','execute',{**operation,'preview':True});self.assertEqual(200,preview.status_code,preview.text)
        saved=self.call('POST','execute',operation);self.assertEqual(200,saved.status_code,saved.text)
        self.assertEqual(saved.json(),self.call('POST','execute',operation).json())
        doc=self.client.get('/systems/project',params={'case_path':str(self.case)}).json()['project']
        self.assertEqual(2,len(doc['document']['instances']))
        operation.update(request_id='systems-request',action={'kind':'custom_systems','command':{'mode':'request','instance_id':'body_a'}})
        request=self.call('POST','execute',operation);self.assertEqual(200,request.status_code,request.text)
        self.assertEqual({'length':30},request.json()['systems']['instance']['values'])
        inbox=self.case/'.prepfoam/system-inbox/body_a';inbox.mkdir(parents=True);(inbox/'part.step').write_text('fixture')
        operation.update(request_id='systems-record',action={'kind':'custom_systems','command':{'mode':'record','instance_id':'body_a','port_id':'result','filename':'part.step','units':'mm','document_revision':doc['revision']}})
        recorded=self.call('POST','execute',operation);self.assertEqual(200,recorded.status_code,recorded.text)
        self.assertFalse(recorded.json()['case_inputs_changed']);self.assertEqual(revision,case_access.revision(self.case));self.assertEqual([],jobs.all_jobs())
