import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from core import project_environment as env, case_access, native_case
from core.case_documents import LIMIT, document_revision


class ProjectEnvironmentTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.case=Path(self.temp.name);(self.case/'system').mkdir();(self.case/'constant').mkdir()
        (self.case/'system/controlDict').write_text('application simpleFoam;')
        self.envpatch=patch.dict(os.environ,{'PREPFOAM_PLUGIN_DB':str(self.case/'state/plugin.sqlite3')});self.envpatch.start();self.addCleanup(self.envpatch.stop)
        self.idle=patch('core.jobs.latest_for_case',return_value=None);self.idle.start();self.addCleanup(self.idle.stop)
        self.runtime={'id':'chosen','version':'v2506','distribution':'openfoam-com','status':'identity_verified','solver_available':True,'checkmesh_available':True,
                      'application':'simpleFoam','fingerprint':'a'*64,'release_channel':'unclassified','package_version':'', 'root':'/trusted/2506','bashrc':'/trusted/2506/etc/bashrc'}
        self.probe=patch.object(env,'probe_runtime',side_effect=lambda *args:dict(self.runtime));self.probe.start();self.addCleanup(self.probe.stop)
        self.selection=env.Selection(runtime_id='chosen',capabilities=['native-flow','rans'],knowledge=['opencfd-reference-2506'])

    def channel(self):
        from tests.test_case_preparation import flow_configuration
        from core.solvers import get_solver
        (self.case/'system/controlDict').unlink()
        config = flow_configuration()
        config.update(editor_origin='manual_box_v1',schema_version=2)
        (self.case/'.prepfoam_configuration.json').write_text(json.dumps(config))
        self.runtime.update(version='v2206',application='pimpleFoam',blockmesh_available=True,
                            dictionary_available=True,bashrc=get_solver('pimpleFoam-v2206').bashrc)
        self.selection = env.Selection(runtime_id='chosen',capabilities=['native-flow'])

    def test_channel_preview_never_prepares_files_and_checks_native_application_after_binding(self):
        self.channel()
        initial = case_access.revision(self.case)
        state = env.get(self.case)
        self.assertEqual(state['application'], 'pimpleFoam')
        self.assertEqual(state['requirements']['source'], 'template')
        self.assertEqual(state['requirements']['version'], 'v2206')
        self.assertEqual(state['requirements']['capabilities'], ['native-flow'])
        self.assertEqual(state['setup']['status'], 'unbound')
        receipt = env.preview(self.case,self.selection)
        self.assertTrue(receipt['tools']['blockmesh_available'])
        self.assertEqual(case_access.revision(self.case),initial)
        self.assertFalse((self.case/env.FILE).exists())
        self.assertFalse((self.case/'system/controlDict').exists())
        with self.assertRaises(HTTPException):
            env.require_tool_runtime(self.case,self.runtime)
        with self.assertRaises(HTTPException) as error:
            native_case.runtime('pimpleFoam', case=self.case)
        self.assertEqual(error.exception.status_code, 409)
        result = self.bind()
        self.assertEqual(result['setup']['status'],'ready')
        self.assertFalse((self.case/'system/blockMeshDict').exists())
        control = self.case/'system/controlDict'
        control.write_text('application pimpleFoam;')
        self.assertEqual(env.get(self.case)['requirements']['source'],'controlDict')
        self.assertEqual(env.get(self.case)['setup']['status'],'ready')
        for bad in ('application simpleFoam;', 'application $app;', 'application simpleFoam; application pimpleFoam;', ''):
            with self.subTest(bad=bad):
                control.write_text(bad)
                with self.assertRaises(HTTPException):
                    env.require_tool_runtime(self.case,self.runtime)
                self.assertNotEqual(env.get(self.case)['setup']['status'],'ready')
                self.assertEqual(control.read_text(),bad)

    def test_environment_preview_rejects_stale_case_and_empty_workspace_is_inspect_only(self):
        from api import case as api
        self.channel()
        with patch.object(api, '_plan_case', return_value=self.case):
            request = api.EnvironmentRequest(case_path=str(self.case), case_revision='d'*64, selection=self.selection)
            with self.assertRaises(HTTPException) as failure:
                api.preview_environment(request)
            self.assertEqual(failure.exception.status_code, 409)
            request.case_revision = case_access.revision(self.case)
            result = api.preview_environment(request)
            self.assertEqual(result['requirements']['source'], 'template')
            self.assertFalse((self.case/env.FILE).exists())
        self.assertEqual(api.project_environment()['status'], 'no_case')

    def test_preview_requires_the_teaching_version_and_all_owned_tools(self):
        self.channel()
        for key,bad in [('solver_available',False),('blockmesh_available',False),('checkmesh_available',False),
                        ('dictionary_available',False),('version','v2306'),('bashrc','/unrelated/etc/bashrc')]:
            with self.subTest(key=key),patch.dict(self.runtime,{key:bad}),self.assertRaises(HTTPException):
                env.preview(self.case,self.selection)
        self.assertFalse((self.case/env.FILE).exists())
        self.bind()
        self.runtime['fingerprint']='d'*64
        self.assertEqual(env.get(self.case)['setup']['status'],'needs_review')

    def test_remote_compute_and_unverified_files_never_probe_the_local_installation(self):
        self.channel()
        from core.case_deployment import DOCUMENT
        target = self.case / DOCUMENT
        target.parent.mkdir(exist_ok=True)
        for doc,blocker in [({'compute':{'mode':'direct','host':'remote'}}, 'remote_workbench_required'),
                            ({'compute':{'mode':'slurm','host':'cluster'}}, 'remote_workbench_required'),
                            ({'files':{'mode':'remote','host':'other'}}, 'case_location_unverified')]:
            with self.subTest(doc=doc):
                target.write_text(json.dumps(doc))
                state=env.get(self.case)
                self.assertEqual(state['setup']['status'],blocker)
                self.assertEqual(state['inventory']['runtimes'],[])
                with self.assertRaises(HTTPException):
                    env.preview(self.case,self.selection)
                with self.assertRaises(HTTPException):
                    env.inspect_installation(self.case,'chosen')
                env.probe_runtime.assert_not_called()
        target.unlink()
        self.bind()
        with patch('core.case_deployment.workspace',return_value={'workspace_id':'another-workspace'}):
            with self.assertRaises(HTTPException):
                env.bound_runtime(self.case,'pimpleFoam')

    def test_empty_host_can_be_inspected_without_guessed_application_or_binding(self):
        (self.case/'system/controlDict').unlink()
        observed=env.inspect_installation(None,'chosen','simpleFoam')
        self.assertEqual(observed['application'],'simpleFoam')
        self.assertEqual(env.get(self.case)['requirements']['issue'],'application_required')
        with self.assertRaises(HTTPException):
            env.preview(self.case,self.selection)
        self.assertFalse((self.case/env.FILE).exists())

    def bind(self):
        preview=env.preview(self.case,self.selection)
        return env.save(self.case,self.selection,document_revision(b''),preview['case_revision'],preview['preview_hash'])

    def test_binding_pins_packages_preserves_native_inputs_and_changes_case_revision(self):
        before=(self.case/'system/controlDict').read_bytes();revision=case_access.revision(self.case)
        result=self.bind()
        self.assertEqual(result['status'],'bound');self.assertNotEqual(case_access.revision(self.case),revision)
        self.assertEqual(before,(self.case/'system/controlDict').read_bytes())
        record=env.stored(self.case)
        self.assertEqual(record['binding']['version'],'v2506')
        self.assertTrue(record['packages']['capabilities'][0]['sha256'])
        self.assertEqual(env.knowledge_context(self.case)['packages'][0]['id'],'opencfd-reference-2506')
        self.assertEqual(env.bound_runtime(self.case,'simpleFoam')['identity'],'a'*64)

    def test_save_rejects_changed_inputs_and_old_preview_runtime(self):
        preview=env.preview(self.case,self.selection)
        (self.case/'system/controlDict').write_text('application simpleFoam; endTime 5;')
        with self.assertRaises(HTTPException) as e:env.save(self.case,self.selection,document_revision(b''),preview['case_revision'],preview['preview_hash'])
        self.assertEqual(e.exception.status_code,409)
        preview=env.preview(self.case,self.selection);self.runtime['fingerprint']='b'*64
        with self.assertRaises(HTTPException) as e:env.save(self.case,self.selection,document_revision(b''),preview['case_revision'],preview['preview_hash'])
        self.assertEqual(e.exception.status_code,409);self.assertFalse((self.case/env.FILE).exists())

    def test_rc_requires_explicit_acceptance_and_old_case_versions_need_migration(self):
        self.runtime['release_channel']='prerelease'
        with self.assertRaises(HTTPException):env.preview(self.case,self.selection)
        self.selection.accept_prerelease=True;env.preview(self.case,self.selection)
        (self.case/'.viscfd_metadata.json').write_text(json.dumps({'workflow':{'solver':{'application':'simpleFoam','version':'v2206','distribution':'openfoam-com'}}}))
        with self.assertRaises(HTTPException) as e:env.preview(self.case,self.selection)
        self.assertIn('migrated copy',e.exception.detail)

    def test_wrong_or_unpinned_packages_and_knowledge_cannot_enable_execution(self):
        for changes in ({'capabilities':[]},{'knowledge':['opencfd-reference-2606']},{'capabilities':['unknown']},{'capabilities':['native-flow','native-flow']}):
            selection=self.selection.model_copy(update=changes)
            with self.assertRaises(HTTPException):env.preview(self.case,selection)
        self.bind();self.runtime['fingerprint']='c'*64
        with self.assertRaises(HTTPException):env.bound_runtime(self.case,'simpleFoam')

    def test_running_case_blocks_binding_and_bound_runtime_is_frozen_in_preflight(self):
        preview=env.preview(self.case,self.selection)
        with patch.object(case_access,'check_idle',side_effect=HTTPException(409,'Case busy')):
            with self.assertRaises(HTTPException):env.save(self.case,self.selection,document_revision(b''),preview['case_revision'],preview['preview_hash'])
        self.bind()
        actual=native_case.runtime('simpleFoam',case=self.case)
        self.assertEqual(actual['version'],'v2506');self.assertIn('environment',actual)

    def test_changed_native_models_and_other_adapter_runtimes_require_review(self):
        self.selection.capabilities=['native-flow'];self.bind()
        (self.case/'constant/turbulenceProperties').write_text('simulationType RAS; RAS { model kOmegaSST; }')
        with self.assertRaises(HTTPException):env.bound_runtime(self.case,'simpleFoam')
        (self.case/'constant/turbulenceProperties').unlink()
        with self.assertRaises(HTTPException):env.require_tool_runtime(self.case,{'version':'v2306','bashrc':'/other/etc/bashrc'})

    def test_fm_is_inspectable_but_cannot_be_bound_or_selected_as_supported_solver(self):
        from core.solvers import get_solver
        from core.solver_catalog import solver_list_payload
        marker=self.case/'.prepfoam/solver-profile.json';marker.parent.mkdir();marker.write_text('{"profile":"fm-firefoam-v2306"}')
        (self.case/'system/controlDict').write_text('application fireFoam;')
        self.assertEqual(env.get(self.case,False)['status'],'migration_required')
        with self.assertRaises(HTTPException):env.preview(self.case,self.selection)
        self.assertFalse(get_solver('fm-firefoam-v2306').available())
        self.assertEqual(get_solver('fireFoam').key,'openfoam-firefoam-v2206')
        from core.solver_context import normalize_solver
        self.assertEqual(normalize_solver(solver={'application':'fireFoam'})['profile'],'openfoam-firefoam-v2206')
        self.assertFalse(any(s['key'].startswith('fm-') for s in solver_list_payload()['solvers']))
        marker.unlink()
        from api import case as case_api
        with patch.object(case_api,'_tutorial_version',return_value='OpenFOAM-v2306'):
            self.assertIsNone(case_api._tutorial_descriptor(self.case)['solver_profile'])
        self.assertFalse(env.retired_fm(self.case))

    def test_tampered_reference_index_is_not_sent_to_agent_context(self):
        self.bind();path=self.case/env.FILE;record=json.loads(path.read_text())
        record['packages']['knowledge'][0]['entries'][0]['url']='https://untrusted.invalid'
        path.write_text(json.dumps(record))
        self.assertEqual(env.knowledge_context(self.case)['status'],'stale')
        self.assertEqual(env.knowledge_context(self.case)['packages'],[])

    def test_document_paths_are_case_scoped_and_corrupt_bindings_are_retained(self):
        folder=self.case/'.prepfoam';folder.mkdir();target=folder/'environment.json';target.write_text('{bad json')
        with self.assertRaises(HTTPException):env.stored(self.case)
        self.assertEqual(target.read_text(),'{bad json')

    def test_api_schema_rejects_unknown_selection_fields(self):
        from api.case import EnvironmentRequest
        from pydantic import ValidationError
        with self.assertRaises(ValidationError):EnvironmentRequest(case_path=str(self.case),selection={'runtime_id':'chosen','command':'arbitrary'})

    def list_case(self, name, provenance=None):
        case = self.case / 'catalog' / name
        (case / 'constant').mkdir(parents=True)
        (case / 'system').mkdir()
        (case / 'system/controlDict').write_text('FoamFile { version 2.0; }\napplication simpleFoam;')
        blockmesh = Path(__file__).parent / 'fixtures/cases/pitzdaily/system/blockMeshDict'
        shutil.copyfile(blockmesh, case / 'system/blockMeshDict')
        if provenance is not None:
            (case / '.prepfoam').mkdir()
            (case / '.prepfoam/import-provenance.json').write_text(provenance)
        return case

    def test_list_reports_saved_binding_first_then_explicit_import_versions(self):
        from api import case as case_api

        bound = self.list_case('bound', '{"openfoam_version":"v2206"}')
        preview = env.preview(bound, self.selection)
        env.save(bound, self.selection, document_revision(b''), preview['case_revision'], preview['preview_hash'])
        env.probe_runtime.reset_mock()
        imported = self.list_case('imported', '{"openfoam_version":"OpenFOAM-v2712_270101","version_evidence":"source archive"}')
        self.list_case('foundation', '{"openfoam_version":"OpenFOAM-13"}')
        self.list_case('legacy_name_v2306')
        self.list_case('undetermined', '{"openfoam_version":null}')
        (imported / '0').mkdir()
        (imported / '1').mkdir()
        before = (bound / env.FILE).read_bytes()

        app = FastAPI()
        app.include_router(case_api.router, prefix='/api')
        with (
            patch.object(case_api, 'CASES_ROOT', bound.parent),
            patch('core.case_paths.DEFAULT_CASES_ROOT', bound.parent),
            TestClient(app) as client,
        ):
            response = client.get('/api/case/list')
            loaded = client.post('/api/case/load', json={'case_path': str(imported)})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(loaded.status_code, 200, loaded.text)
        self.assertEqual(loaded.json()['case_path'], str(imported))
        rows = {row['name']: row for row in response.json()['cases']}
        self.assertEqual({name: (row['openfoam_version'], row['version_source']) for name, row in rows.items()}, {
            'bound': ('v2506', 'environment_binding'),
            'imported': ('v2712', 'import_provenance'),
            'foundation': ('13', 'import_provenance'),
            'legacy_name_v2306': (None, None),
            'undetermined': (None, None),
        })
        self.assertEqual(rows['imported']['path'], str(imported))
        self.assertEqual(rows['imported']['mesh_kind'], 'blockMesh')
        self.assertTrue(rows['imported']['has_results'])
        self.assertEqual(rows['imported']['n_time_dirs'], 2)
        self.assertEqual((bound / env.FILE).read_bytes(), before)
        self.assertFalse((imported / env.FILE).exists())
        env.probe_runtime.assert_not_called()

    def test_list_ignores_unsafe_invalid_and_ambiguous_metadata(self):
        from api import case as case_api

        valid = '{"openfoam_version":"v2306"}'
        fallback = self.list_case('fallback', valid)
        (fallback / env.FILE).write_text('{"binding":{"version":"v2206"}}')
        metadata = {
            'array': '["v2306","v2406"]',
            'ambiguous': '{"openfoam_version":"v2306","openfoam_version":"v2406"}',
            'mixed': '{"openfoam_version":"v2306 / v2406"}',
            'nested': '{"record":{"openfoam_version":"v2306"}}',
            'numeric': '{"openfoam_version":2306}',
            'oversized': valid.ljust(LIMIT + 1),
            'truncated': '{"openfoam_version":',
        }
        for name, provenance in metadata.items():
            self.list_case(name, provenance)
        external = self.case / 'external.json'
        external.write_text(valid)
        linked = self.list_case('linked')
        (linked / '.prepfoam').mkdir()
        (linked / '.prepfoam/import-provenance.json').symlink_to(external)
        linked_parent = self.list_case('linked-parent')
        (linked_parent / '.prepfoam').symlink_to(fallback / '.prepfoam', target_is_directory=True)
        alias = fallback.parent / 'linked-case'
        alias.symlink_to(fallback, target_is_directory=True)
        self.assertEqual(env.recorded_case_version(alias), (None, None))
        with (
            patch.object(case_api, 'CASES_ROOT', fallback.parent),
            patch('core.case_paths.DEFAULT_CASES_ROOT', fallback.parent),
        ):
            rows = case_api.list_loadable_cases()['cases']
            self.assertNotIn(alias.name, {row['name'] for row in rows})
            with self.assertRaises(HTTPException) as denied:
                case_api.preview_native_case(str(alias))
            self.assertEqual(denied.exception.status_code, 400)
        self.assertEqual({row['name']: (row['openfoam_version'], row['version_source']) for row in rows}, {
            'fallback': ('v2306', 'import_provenance'),
            **{name: (None, None) for name in (*metadata, 'linked', 'linked-parent')},
        })


if __name__=='__main__':unittest.main()
