import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from fastapi import HTTPException
from core import runtime_solver_catalog as catalog


class RuntimeSolverCatalogTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.root = self.base / 'runtime'
        (self.root / 'META-INFO').mkdir(parents=True)
        self.bin = self.root / 'platforms/selected/bin'
        self.bin.mkdir(parents=True)
        self.case = self.base / 'case'
        (self.case / 'system').mkdir(parents=True)
        (self.case / 'system/controlDict').write_text('application simpleFoam;')
        self.runtime = {'id': 'stock-test', 'root': str(self.root), 'version': 'v2306',
                        'executable': str(self.bin / 'simpleFoam'), 'bashrc': str(self.root / 'etc/bashrc'),
                        'fingerprint': 'a' * 64, 'release_channel': 'unclassified'}
        self.executable('simpleFoam')
        self.manifest(['incompressible/simpleFoam'])

    def executable(self, name):
        target = self.bin / name
        target.write_text('#!/bin/sh\nexit 73\n')
        target.chmod(0o755)
        return target

    def manifest(self, names):
        (self.root / 'META-INFO/manifest.txt').write_text('api=2306\n' + ''.join(
            '100644 blob ' + 'a' * 40 + '\tapplications/solvers/' + name + '/Make/files\n'
            for name in names))

    def state(self, status='bound'):
        return {'revision': 'saved-binding', 'application': 'simpleFoam', 'status': status,
                'record': {'binding': self.runtime, 'packages': {'capabilities': [], 'knowledge': []}}}

    def payload(self, state=None):
        with patch.object(catalog.project_environment, 'get', return_value=state or self.state()), \
             patch.object(catalog.project_environment, 'bound_runtime', return_value=self.runtime):
            return catalog.runtime_solver_catalog_payload(self.case)

    def test_versions_use_actual_manifest_and_executables_not_a_version_allowlist(self):
        self.executable('interFoam')
        self.executable('rhoSimpleFoam')
        self.executable('blockMesh')
        self.executable('unknownFoam')
        for version, names in [('v2206', ['multiphase/interFoam']), ('v2306', ['compressible/rhoSimpleFoam']),
                               ('v2406', []), ('v2506', ['multiphase/interFoam', 'compressible/rhoSimpleFoam']),
                               ('v2606', ['compressible/rhoSimpleFoam'])]:
            with self.subTest(version=version):
                self.runtime['version'] = version
                self.manifest(['incompressible/simpleFoam', 'basic/notInstalledFoam', *names])
                result = self.payload()
                self.assertEqual(result['runtime']['version'], version)
                self.assertEqual({row['application'] for row in result['solvers']},
                                 {'simpleFoam', *(name.split('/')[-1] for name in names)})
                self.assertTrue(all(not row['execution_verified'] for row in result['solvers']))
                self.assertEqual(next(row for row in result['solvers'] if row['application'] == 'simpleFoam')['integration'], 'native-preflight')

    def test_new_metadata_and_changed_permissions_are_seen_without_stale_cache(self):
        first = self.payload()
        self.executable('rhoCentralFoam')
        self.manifest(['incompressible/simpleFoam', 'compressible/rhoCentralFoam'])
        second = self.payload()
        self.assertEqual(second['count'], 2)
        self.assertNotEqual(first['catalog_revision'], second['catalog_revision'])
        (self.bin / 'rhoCentralFoam').chmod(0o644)
        self.assertEqual(self.payload()['count'], 1)

    def test_unknown_unbound_or_changed_runtime_never_reuses_a_prior_list(self):
        for status in ['unbound', 'migration_required']:
            with self.subTest(status=status), patch.object(catalog.project_environment, 'get', return_value=self.state(status)), \
                 patch.object(catalog.project_environment, 'bound_runtime') as probe:
                result = catalog.runtime_solver_catalog_payload(self.case)
                self.assertEqual(result['status'], status)
                self.assertEqual(result['solvers'], [])
                probe.assert_not_called()
        for code in [404, 409, 422]:
            with patch.object(catalog.project_environment, 'get', return_value=self.state()), \
                 patch.object(catalog.project_environment, 'bound_runtime', side_effect=HTTPException(code, 'Review binding')):
                result = catalog.runtime_solver_catalog_payload(self.case)
                self.assertEqual(result['status'], 'needs_review')
                self.assertEqual(result['solvers'], [])

    def test_catalog_does_not_execute_programs_or_change_case_files(self):
        before = {str(path.relative_to(self.base)): path.read_bytes() for path in self.base.rglob('*') if path.is_file()}
        with patch('subprocess.run', side_effect=AssertionError('Executable discovery must not run solver programs')):
            result = self.payload()
        after = {str(path.relative_to(self.base)): path.read_bytes() for path in self.base.rglob('*') if path.is_file()}
        self.assertEqual(before, after)
        self.assertFalse(result['execution_verified'])

    def test_external_symlinks_and_utility_manifest_paths_are_excluded(self):
        external = self.base / 'externalFoam'
        external.write_text('do not run')
        external.chmod(0o755)
        (self.bin / 'externalFoam').symlink_to(external)
        self.executable('blockMesh')
        self.manifest(['incompressible/simpleFoam', 'other/externalFoam'])
        with (self.root / 'META-INFO/manifest.txt').open('a') as stream:
            stream.write('100644 blob ' + 'f' * 40 + '\tapplications/utilities/mesh/blockMesh/Make/files\n')
        self.assertEqual([row['application'] for row in self.payload()['solvers']], ['simpleFoam'])

    def test_full_source_make_declarations_can_name_a_different_executable(self):
        make = self.root / 'applications/solvers/heatTransfer/sourceDirectory/Make'
        make.mkdir(parents=True)
        (make / 'files').write_text('solver.C\nEXE = $(FOAM_APPBIN)/heatTestFoam\n')
        self.executable('heatTestFoam')
        row = next(row for row in self.payload()['solvers'] if row['application'] == 'heatTestFoam')
        self.assertEqual(row['evidence'], 'solver-make-files')
        self.assertEqual(row['category'], 'heatTransfer')

    def test_binary_only_tutorial_fallback_is_literal_and_does_not_include_preprocessing(self):
        (self.root / 'META-INFO/manifest.txt').unlink()
        self.executable('interFoam')
        self.executable('blockMesh')
        for relative, content in [('multiphase/example/system', '/* application bad; */\napplication interFoam;'),
                                  ('preProcessing/example/system', 'application blockMesh;')]:
            folder = self.root / 'tutorials' / relative
            folder.mkdir(parents=True)
            (folder / 'controlDict').write_text(content)
        result = self.payload()
        self.assertEqual({row['application'] for row in result['solvers']}, {'simpleFoam', 'interFoam'})
        self.assertIn('literal-stock-tutorial', result['coverage'])

    def test_absent_or_oversized_metadata_is_explicit_and_rc_label_is_retained(self):
        (self.root / 'META-INFO/manifest.txt').unlink()
        self.runtime['release_channel'] = 'prerelease'
        result = self.payload()
        self.assertEqual(result['status'], 'partial')
        self.assertEqual(result['runtime']['release_channel'], 'prerelease')
        self.manifest(['incompressible/simpleFoam'])
        with patch.object(catalog, 'MAX_METADATA_BYTES', 10):
            result = self.payload()
        self.assertEqual(result['status'], 'discovery_unavailable')
        self.assertEqual(result['solvers'], [])

    def test_http_endpoints_resolve_case_in_their_existing_security_boundary(self):
        from api import solver as api, codex_bridge
        with patch.object(api, '_case_under_root', return_value=self.case) as resolve, \
             patch.object(catalog, 'runtime_solver_catalog_payload', return_value={'status': 'unbound'}) as build:
            self.assertEqual(api.runtime_solver_catalog('/requested/'), {'status': 'unbound', 'requested_case_path': '/requested/'})
            resolve.assert_called_once_with('/requested/')
            build.assert_called_once_with(self.case)
        with patch.object(codex_bridge.service, 'resolve_case', return_value=self.case) as resolve, \
             patch.object(codex_bridge.service, 'note_target'), \
             patch.object(catalog, 'runtime_solver_catalog_payload', return_value={'status': 'unbound'}):
            result = codex_bridge.installed_solver_catalog('case-a', {'identity_id': 'test'})
            self.assertEqual(result, {'case_id': 'case-a', 'status': 'unbound'})
            resolve.assert_called_once_with('case-a')


if __name__ == '__main__':
    unittest.main()
