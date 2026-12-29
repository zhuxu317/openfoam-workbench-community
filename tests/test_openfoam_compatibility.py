import json
from pathlib import Path
from types import SimpleNamespace
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from fastapi import HTTPException
from core.openfoam_compatibility import OPENCFD_VERSIONS, runtime_record, probe_runtime, version_name
from core.case_navigation import build_case_navigation
from core.solver_context import resolve_solver_context, case_solver_context, migrate_workflow_context
from core.solver_source_catalog import catalog_for_context


class OpenCFDCompatibilityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def put(self, relative, content=''):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
        return path

    def test_all_release_identities_preserve_declared_version_without_old_profile(self):
        self.assertEqual(len(OPENCFD_VERSIONS), 5)
        self.put('system/controlDict', 'application simpleFoam;')
        for version in OPENCFD_VERSIONS:
            with self.subTest(version=version):
                result = resolve_solver_context(case=self.root, solver={'application': 'simpleFoam', 'version': version, 'distribution': 'openfoam-com'})
                self.assertEqual(result['solver']['version'], version)
                if version != 'v2206':
                    self.assertIsNone(result['solver']['profile'])
                    self.assertTrue(result['solver']['needsReview'])
                nav = build_case_navigation(self.root, result)
                self.assertTrue(nav['compatibility']['in_target_range'])
                self.assertFalse(nav['compatibility']['execution_verified'])

    def test_native_sst_model_keywords_and_regional_source_mapping_across_release_targets(self):
        self.put('system/controlDict', 'application chtMultiRegionSimpleFoam;')
        self.put('constant/regionProperties', 'regions ( fluid (air) solid (metal) );')
        self.put('0.orig/air/p_rgh', 'class volScalarField;')
        self.put('0.orig/air/U', 'class volVectorField;')
        self.put('constant/air/thermophysicalProperties', 'thermoType { type heRhoThermo; }')
        self.put('constant/air/polyMesh/boundary')
        self.put('constant/metal/polyMesh/boundary')
        for region in ('air', 'metal'):
            for name in ('fvSchemes', 'fvSolution'): self.put(f'system/{region}/{name}')
        for version in OPENCFD_VERSIONS:
            for keyword in ('model', 'RASModel'):
                with self.subTest(version=version, keyword=keyword):
                    self.put('constant/air/turbulenceProperties', f'simulationType RAS; RAS {{ {keyword} kOmegaSST; }}')
                    context = resolve_solver_context(case=self.root, solver={'application': 'chtMultiRegionSimpleFoam', 'version': version})
                    self.assertIn('turbulence.kOmegaSST', context['resolvedPhysicsContext']['effectiveModels'])
                    before = {p: p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
                    nav = build_case_navigation(self.root, context)
                    physics = next(n for n in nav['nodes'] if n['id'] == 'physics')
                    flow = next(n for n in physics['children'] if n['relatedModelId'] == 'transport.newtonian')
                    paths = {ref['path'] for ref in flow['refs']}
                    self.assertIn('0.orig/air/p_rgh', paths)
                    self.assertIn('constant/air/thermophysicalProperties', paths)
                    self.assertNotIn('0.orig/metal/U', paths)
                    numerics = next(n for n in nav['nodes'] if n['id'] == 'numerics')
                    self.assertNotIn('system/fvSolution', {r['path'] for r in numerics['refs']})
                    self.assertEqual(numerics['status'], 'present')
                    self.assertEqual(before, {p: p.read_bytes() for p in self.root.rglob('*') if p.is_file()})
        for context in ('solver', 'solver_physics'):
            catalog = catalog_for_context(self.root, context, lambda **kw: SimpleNamespace(**kw))
            self.assertIn('system/air/fvSolution', {row.path for row in catalog})

    def test_unknown_turbulence_is_retained_for_review_and_comment_does_not_select_sst(self):
        self.put('system/controlDict', 'application simpleFoam;')
        self.put('constant/turbulenceProperties', '// RASModel kOmegaSST;\nsimulationType RAS; RAS { model customClosure; }')
        result = resolve_solver_context(case=self.root)
        self.assertIn('unknown.turbulence-customclosure', result['physics']['effectiveModels'])
        self.assertNotIn('turbulence.kOmegaSST', result['physics']['effectiveModels'])
        self.assertTrue(result['resolvedPhysicsContext']['needsReview'])
        again = resolve_solver_context(case=self.root, physics=result['physics'])
        self.assertEqual(again['physics']['effectiveModels'], result['physics']['effectiveModels'])

    def test_explicit_unknown_profile_and_distribution_are_never_relabelled(self):
        self.put('system/controlDict', 'application simpleFoam;')
        for distribution, version in [('openfoam-com', 'v2606'), ('openfoam-org', '12'), ('fm-firefoam', 'v2306')]:
            result = resolve_solver_context(case=self.root, solver={'application': 'simpleFoam', 'version': version, 'distribution': distribution, 'profile': 'custom-runtime'})
            self.assertEqual(result['solver']['profile'], 'custom-runtime')
            self.assertEqual(result['solver']['version'], version)
            self.assertEqual(result['solver']['distribution'], distribution)
            self.assertTrue(result['solver']['needsReview'])

    def test_single_region_does_not_require_region_properties(self):
        self.put('system/controlDict', 'application simpleFoam;')
        self.put('constant/polyMesh/boundary')
        nav = build_case_navigation(self.root)
        region = next(n for n in nav['nodes'] if n['id'] == 'regions_interfaces')
        self.assertEqual(region['status'], 'present')
        self.assertNotIn('constant/regionProperties', {r['path'] for r in region['refs']})

    def test_import_provenance_version_does_not_acquire_legacy_execution_profile(self):
        self.put('system/controlDict', 'application simpleFoam;')
        self.put('.prepfoam/tutorial-source.json', json.dumps({'openfoam_version': 'OpenFOAM-v2606'}))
        result = case_solver_context(self.root)
        self.assertEqual(result['solver']['version'], 'OpenFOAM-v2606')
        self.assertIsNone(result['solver']['profile'])
        self.assertTrue(result['solver']['needsReview'])
        self.assertEqual(build_case_navigation(self.root, result)['compatibility']['declared_version'], 'v2606')
        loaded = migrate_workflow_context({'solverConfig': {}}, case=self.root)
        self.assertEqual(loaded['solver']['version'], 'OpenFOAM-v2606')
        self.assertIsNone(loaded['solver']['profile'])

    def test_runtime_endpoint_checks_case_scope_before_probe_and_reports_identity_only(self):
        from api import solver as api
        with patch.object(api, '_case_under_root', side_effect=HTTPException(403, 'Outside workspace')), patch('core.openfoam_compatibility.probe_runtime') as probe:
            with self.assertRaises(HTTPException): api.inspect_openfoam_runtime('/outside', 'chosen')
            probe.assert_not_called()
        self.put('system/controlDict', 'application simpleFoam;')
        self.put('.viscfd_metadata.json', json.dumps({'workflow': {'solver': {'application': 'simpleFoam', 'version': 'v2606', 'distribution': 'openfoam-com'}}}))
        with patch.object(api, '_case_under_root', return_value=self.root), patch('core.openfoam_compatibility.probe_runtime', return_value={'version': 'v2606', 'status': 'identity_verified'}):
            result = api.inspect_openfoam_runtime(str(self.root), 'chosen')
        self.assertTrue(result['version_match'])
        self.assertFalse(result['execution_verified'])

    def runtime(self):
        self.put('etc/bashrc', '# configured installation')
        self.put('META-INFO/api-info', 'api=2606\npatch=260701\n')
        executable = self.put('platforms/test/bin/simpleFoam')
        checkmesh = self.put('platforms/test/bin/checkMesh')
        return executable, checkmesh

    def test_probe_requires_actual_identity_and_owned_executables_without_running_solver(self):
        executable, checkmesh = self.runtime()
        blockmesh = self.put('platforms/test/bin/blockMesh')
        dictionary = self.put('platforms/test/bin/foamDictionary')
        for path in (executable, checkmesh, blockmesh, dictionary):
            path.chmod(0o700)
        output = f'v2606\n{self.root}\n{executable}\n{checkmesh}\n{blockmesh}\n{dictionary}\n'
        with patch('core.openfoam_compatibility.runtime_roots', return_value={'chosen': str(self.root)}), patch('core.openfoam_compatibility.subprocess.run') as run:
            run.return_value = SimpleNamespace(stdout=output)
            result = probe_runtime('chosen', 'simpleFoam')
            self.assertEqual(result['status'], 'identity_verified')
            self.assertTrue(result['solver_available'])
            self.assertTrue(result['blockmesh_available'])
            self.assertTrue(result['dictionary_available'])
            self.assertFalse(result['execution_verified'])
            self.assertEqual(run.call_args.args[0][-1], 'simpleFoam')
            self.assertIn('command -v', run.call_args.args[0][2])
            run.return_value = SimpleNamespace(stdout=output.replace('v2606', 'v2206'))
            self.assertEqual(probe_runtime('chosen', 'simpleFoam')['status'], 'identity_mismatch')
            run.return_value = SimpleNamespace(stdout=f'v2606\n{self.root}\n{Path(__file__).resolve()}\n{checkmesh}\n{blockmesh}\n{dictionary}\n')
            self.assertFalse(probe_runtime('chosen', 'simpleFoam')['solver_available'])
            with self.assertRaises(HTTPException): probe_runtime('chosen', 'simpleFoam; touch bad')
            with self.assertRaises(HTTPException): probe_runtime('unknown', 'simpleFoam')
            run.side_effect = subprocess.TimeoutExpired('bash', 12)
            self.assertEqual(probe_runtime('chosen', 'simpleFoam')['status'], 'probe_failed')

    def test_inspection_uses_the_installed_search_path_without_invoking_any_tools(self):
        from shlex import quote
        self.put('META-INFO/api-info', 'api=2206\n')
        self.put('etc/bashrc', f'WM_PROJECT_VERSION=v2206\nWM_PROJECT_DIR={quote(str(self.root))}\nPATH="$WM_PROJECT_DIR/bin"\n')
        for name in ('pimpleFoam', 'checkMesh', 'blockMesh', 'foamDictionary'):
            self.put('bin/'+name, '#!/bin/sh\necho started > "$0.ran"\n').chmod(0o700)
        with patch('core.openfoam_compatibility.runtime_roots', return_value={'fixture': str(self.root)}):
            observed = probe_runtime('fixture', 'pimpleFoam')
            self.assertEqual(observed['status'], 'identity_verified')
            self.assertTrue(all(observed[key] for key in ('solver_available','checkmesh_available','blockmesh_available','dictionary_available')))
            (self.root/'bin/blockMesh').chmod(0o600)
            (self.root/'bin/foamDictionary').unlink()
            missing = probe_runtime('fixture', 'pimpleFoam')
            self.assertFalse(missing['blockmesh_available'])
            self.assertFalse(missing['dictionary_available'])
            self.assertTrue(missing['solver_available'])
            self.assertFalse(list(self.root.rglob('*.ran')))

    def test_installation_directory_name_is_not_version_evidence(self):
        self.put('etc/bashrc')
        record = runtime_record('v2606', str(self.root))
        self.assertFalse(record['in_target_range'])
        self.assertEqual(record['version'], 'unknown')
        self.assertEqual(version_name('OpenFOAM-v2606'), 'v2606')
        self.assertEqual(version_name('12'), 'unknown')

    def test_regional_write_uses_explicit_case_root_and_retains_unknown_dictionary_entries(self):
        from core import solver_sources
        self.put('system/controlDict', 'application simpleFoam;')
        path = self.put('system/air/fvSolution', 'customBlock { customKeyword 7; }\n')
        content = 'customBlock { customKeyword 8; }\n'
        profile = SimpleNamespace(bashrc=str(self.root / 'etc/bashrc'), environment_exports=())
        with patch.object(solver_sources, 'solver_profile_for_case', return_value=profile) as select, patch.object(solver_sources.subprocess, 'run', return_value=SimpleNamespace(returncode=0)) as run:
            solver_sources.validated_source_write(path, path.name, content, case=self.root)
        select.assert_called_once_with(self.root, 'simpleFoam', None)
        self.assertEqual(run.call_args.kwargs['cwd'], str(self.root))
        self.assertEqual(path.read_text(), content)

    def test_wrong_version_writer_is_rejected_before_creating_candidate_or_running_tools(self):
        from core import solver_sources
        self.put('system/controlDict', 'application simpleFoam;')
        self.put('.prepfoam/tutorial-source.json', json.dumps({'openfoam_version': 'v2606'}))
        path = self.put('system/fvSolution', 'customBlock { keepMe 1; }')
        before = path.read_bytes()
        with patch.object(solver_sources.subprocess, 'run') as run:
            with self.assertRaises(HTTPException) as error:
                solver_sources.validated_source_write(path, path.name, 'customBlock { keepMe 2; }', case=self.root)
            self.assertEqual(error.exception.status_code, 422)
            run.assert_not_called()
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(list(path.parent.glob('*.visioncfd-validate')), [])

    def test_reading_existing_newer_dictionary_never_bootstraps_or_requires_an_old_runtime(self):
        from api import solver as api
        path = self.put('system/fvSolution', 'customBlock { keepMe 1; }')
        with patch.object(api, 'source_path', return_value=path), patch.object(api, '_ensure_solver_sources') as bootstrap:
            result = api.read_source(api.SourceReadRequest(case_path=str(self.root), name='fvSolution', application='simpleFoam'))
        self.assertEqual(result.content, path.read_text())
        bootstrap.assert_not_called()


if __name__ == '__main__': unittest.main()
