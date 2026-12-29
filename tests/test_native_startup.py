import copy
import hashlib
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from fastapi import HTTPException
from core import case_access, jobs, native_case, native_startup as startup
from core.case_check import mesh_log_evidence, saved_case_status


class NativeStartupTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(); self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name); self.case = self.root / 'case'; self.case.mkdir()
        for folder in ('0', 'system', 'constant/polyMesh'): (self.case / folder).mkdir(parents=True, exist_ok=True)
        self.write('system/controlDict', 'application simpleFoam;\nendTime 100;\ndeltaT 1;\nfunctions {}\n')
        self.write('system/fvSchemes', 'ddtSchemes { default steadyState; }')
        self.write('system/fvSolution', 'SIMPLE { nNonOrthogonalCorrectors 0; }')
        self.write('0/U', 'FoamFile { class volVectorField; format ascii; }\ninternalField uniform (1 0 0);')
        for name in ('points', 'faces', 'owner', 'boundary'): self.write('constant/polyMesh/' + name, 'native mesh')
        self.mock_runtime = patch.object(native_case, 'runtime', return_value={'version': 'v2306', 'root': str(self.root / 'foam'), 'bashrc': '/trusted/etc/bashrc', 'identity': 'a' * 64})
        self.mock_runtime.start(); self.addCleanup(self.mock_runtime.stop)
        registry = patch.object(jobs, '_REGISTRY', jobs.JobRegistry(self.root / 'jobs.db')); registry.start(); self.addCleanup(registry.stop)
        self.environment = patch.dict(os.environ, {'PREPFOAM_PLUGIN_DB': str(self.root / 'plugin.db')}); self.environment.start(); self.addCleanup(self.environment.stop)

    def write(self, name, text):
        path = self.case / name; path.parent.mkdir(parents=True, exist_ok=True); path.write_text(text); return path

    def test_preflight_closes_includes_preserves_custom_models_and_never_runs_case(self):
        self.write('constant/vendorModel', '#include "./models/settings"\ntype proprietaryModel;')
        self.write('constant/models/settings', 'coefficient 12;')
        with patch('subprocess.run', side_effect=AssertionError('No native command')):
            value = native_case.preflight(self.case, probe_runtime=False)
        self.assertTrue(value['ready']); self.assertEqual('present', value['dependencies'][0]['status'])
        self.assertIn('constant/models/settings', value['input_hashes'])
        self.assertEqual([], jobs.all_jobs())

    def test_missing_escaped_macro_cyclic_and_executable_inputs_remain_explicit(self):
        for text, code in [('#include "missing"', 'missing_dependency'),
                           ('#include "../../outside"', 'external_dependency'),
                           ('#include "$FOAM_CASE/secret"', 'include_unresolved'),
                           ('#include "vendorModel"', 'include_cycle'),
                           ('x #codeStream { code #{ puts("x"); #}; }', 'executable_input'),
                           ('type codedFixedValue;', 'executable_input'),
                           ('type "codedFixedValue";', 'executable_input'),
                           ('code #{ unsafe(); #};', 'executable_input'),
                           ('libs ("/tmp/custom.so");', 'external_library'),
                           ('motionSolverLibs ("/tmp/custom.so");', 'external_library')]:
            with self.subTest(code=code):
                self.write('constant/vendorModel', text)
                result = native_case.preflight(self.case)
                self.assertFalse(result['ready']); self.assertIn(code, [f['code'] for f in result['findings']])

    def test_axis_distinguishes_local_euler_from_physical_time_and_steady(self):
        for scheme, kind, unit in [('steadyState', 'iteration', 'iterations'), ('localEuler', 'pseudo', 'iterations'), ('Euler', 'time', 's'), ('vendorScheme', 'unknown', '')]:
            self.write('system/fvSchemes', 'ddtSchemes { default ' + scheme + '; }')
            result = native_case.time_axis(self.case)
            self.assertEqual((kind, unit), (result['kind'], result['unit']))

    def test_large_field_middle_dependencies_are_not_lost_and_small_comments_are_inert(self):
        self.write('constant/largeField', 'x' * 1100000 + '\n#include "../../outside"\n' + 'y' * 1100000)
        self.assertIn('external_dependency', [f['code'] for f in native_case.preflight(self.case)['findings']])
        (self.case / 'constant/largeField').unlink()
        self.write('constant/comment', '// Example: #codeStream is deliberately unused\nvalue 4;')
        self.assertTrue(native_case.preflight(self.case)['ready'])
        self.write('constant/binaryArray', 'FoamFile { format binary; }\n' + '#{' * 20000)
        self.assertTrue(native_case.preflight(self.case)['ready'])

    def test_geometry_extension_does_not_hide_an_executable_dictionary_reference(self):
        self.write('constant/triSurface/masked.obj', 'type codedFixedValue;')
        self.write('constant/reference', '#include "triSurface/masked.obj"')
        self.assertIn('geometry_dictionary_include', [f['code'] for f in native_case.preflight(self.case)['findings']])
        (self.case / 'constant/reference').unlink()
        self.write('0/masked.stl', 'type codedFixedValue;')
        self.assertIn('executable_input', [f['code'] for f in native_case.preflight(self.case)['findings']])

    def test_regions_aggregate_exit_zero_failures_and_unknown_completion(self):
        log = 'Mesh stats air\n cells: 100\n Mesh non-orthogonality Max: 40\n Failed 2 mesh checks.\nMesh stats solid\n cells: 20\n Mesh non-orthogonality Max: 60\n Mesh OK.\n'
        row = mesh_log_evidence(log)
        self.assertEqual(120, row['cells']); self.assertFalse(row['check_mesh_ok'])
        self.assertEqual(2, row['failed_checks']); self.assertEqual(60, row['max_non_orthogonality'])
        self.assertEqual(2, len(row['regions'])); self.assertIsNone(mesh_log_evidence('Mesh stats\n cells: 1\n')['check_mesh_ok'])

    def test_saved_quality_and_large_regional_mesh_changes_share_currency(self):
        path = self.write('constant/air/polyMesh/points', 'x' * (2 * 1024 * 1024 + 1))
        first = case_access.revision(self.case)
        path.write_text('y' * (2 * 1024 * 1024 + 1))
        self.assertNotEqual(first, case_access.revision(self.case))
        self.write('log.checkMesh', 'Mesh stats air\n cells: 4\nFailed 1 mesh checks.\n')
        evidence = saved_case_status(self.case, {}, case_access.revision(self.case), None)
        self.assertEqual('failed', evidence['mesh_quality']); self.assertEqual(4, evidence['mesh_cells'])

    def test_prepared_initial_fields_and_profile_scope_are_required(self):
        self.write('.viscfd_metadata.json', '{"workflow":{"solverConfig":{"profile":"simpleFoam-v2206"}}}')
        self.assertFalse(native_case.eligible(self.case))
        (self.case / '.viscfd_metadata.json').unlink()
        (self.case / '0/U').unlink(); (self.case / '0').rmdir()
        self.assertIn('initial_fields_missing', [r['code'] for r in native_case.preflight(self.case)['findings']])
        self.write('.prepfoam_configuration.json', '{}')
        self.assertFalse(native_case.eligible(self.case))

    def test_limits_and_exact_preview_change_with_dependencies(self):
        for values in ({'steps': 101}, {'steps': True}, {'wall_seconds': 301}, {'memory_mb': 8193}, {'delta_t': float('nan')}):
            with self.assertRaises(ValueError): startup.Command(**values)
        original = startup.plan(self.case, startup.Command())
        self.write('constant/custom', 'value 3;')
        current = startup.plan(self.case, startup.Command())
        self.assertNotEqual(original['preview_hash'], current['preview_hash'])

    def test_run_folder_budget_measures_retained_files_and_rejects_excess(self):
        folder = self.root / 'run'; folder.mkdir(); (folder / 'log.solver').write_text('x' * 100)
        self.assertEqual(100, startup.check_run_size(folder, 100))
        with self.assertRaises(ValueError): startup.check_run_size(folder, 99)

    def test_new_operation_requires_confirmation_exact_preview_and_current_revision(self):
        from core import plugin_workspace as store
        command = startup.Command(mode='start')
        reviewed = startup.plan(self.case, command)
        request = {'case_id': 'native-case', 'expected_revision': case_access.revision(self.case), 'request_id': 'one',
                   'action': {'kind': 'native_startup', 'command': command.model_dump()}, 'preview': False, 'confirm': False}
        with patch.object(store, 'resolve_case', return_value=self.case):
            for confirm, preview_hash, status in [(False, '', 409), (True, '', 409)]:
                request['confirm'] = confirm; request['action']['command']['preview_hash'] = preview_hash
                with self.assertRaises(HTTPException) as error: startup.operate('owner', request)
                self.assertEqual(status, error.exception.status_code)
            request['action']['command']['preview_hash'] = reviewed['preview_hash']
            self.write('system/fvSolution', 'SIMPLE { nNonOrthogonalCorrectors 1; }')
            with self.assertRaises(HTTPException) as error: startup.operate('owner', request)
            self.assertEqual(409, error.exception.status_code)
        self.assertEqual([], jobs.all_jobs())

    def test_launch_failure_is_retained_and_same_request_does_not_restart(self):
        from core import plugin_workspace as store,managed_native
        available={'state':'available','can_queue':True,'profile':{'ranks':1,'memory_min_mib':512,'memory_max_mib':2560}}
        with patch.object(managed_native,'availability',return_value=available):
            command=startup.Command(mode='start',memory_mb=2048);reviewed=startup.plan(self.case,command)
            request={'case_id':'native-case','expected_revision':case_access.revision(self.case),'request_id':'one',
                'action':{'kind':'native_startup','command':{**command.model_dump(),'preview_hash':reviewed['preview_hash']}},'preview':False,'confirm':True}
            with patch.object(store,'resolve_case',return_value=self.case),patch.object(managed_native,'create',side_effect=OSError('owner unavailable')) as create:
                first=startup.operate('owner',request);second=startup.operate('owner',request)
                self.assertEqual(first,second);self.assertEqual('failed',second['status']);self.assertEqual(1,create.call_count)
                changed=copy.deepcopy(request);changed['action']['command']['steps']=3
                with self.assertRaises(HTTPException):startup.operate('owner',changed)
        record=jobs.all_jobs()[0];self.assertEqual('failed',record.status)
        self.assertEqual('managed_native_not_submitted',record.managed_admission['terminal_receipt']['kind'])


    def test_native_output_is_distinct_and_becomes_historical_after_input_change(self):
        from core.post_processing import source_roots
        reviewed = startup.plan(self.case, startup.Command())
        log = self.root / 'log'; log.write_text('End\n')
        job = jobs.new(str(self.case), str(log), kind=startup.KIND, input_revision=reviewed['input_revision'], plan=reviewed,
                       result={'times': ['0', '1'], 'mesh': mesh_log_evidence('Mesh stats\n cells: 12\n Failed 2 mesh checks.\n')})
        (self.case / startup.RELATIVE / job.id / '1').mkdir(parents=True)
        jobs.finish(job.id, 0)
        rows = source_roots(self.case); self.assertTrue(rows[1]['current']); self.assertTrue(rows[1]['id'].startswith('native:'))
        saved = saved_case_status(self.case, {}, case_access.revision(self.case), None)
        self.assertEqual('failed', saved['mesh_quality']); self.assertEqual('recorded_inputs_current', saved['mesh_evidence']['freshness'])
        self.assertEqual(12, saved['mesh_cells'])
        self.assertTrue(saved['has_native_results']); self.assertEqual('done', saved['native_startup_task']['status'])
        self.write('system/fvSolution', 'changed;')
        self.assertFalse(source_roots(self.case)[1]['current'])
        updated = saved_case_status(self.case, {}, case_access.revision(self.case), None)
        self.assertFalse(updated['native_results_current'])


if __name__ == '__main__': unittest.main()
