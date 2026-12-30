import hashlib
import json
import re
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from scripts import package_codex_plugin as packaging


class PluginPackagingTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.plugin = self.root / 'plugins/openfoam-workbench'
        manifest = '.agents/plugins/marketplace.json'
        self.write(self.root / manifest, (Path(__file__).resolve().parents[1] / manifest).read_text())
        self.files = {
            '.codex-plugin/plugin.json': '{"name":"openfoam-workbench","version":"0.0.1"}',
            'plugin.json': '{"name":"openfoam-workbench","version":"0.0.1"}',
            'package.json': '{"version":"0.0.1"}',
            'mcp.json': '{}',
            'README.md': '[Guide](../../docs/engineering/CODEX_DEVELOPMENT_HANDOFF.md)',
            'skills/workbench/SKILL.md': '# Skill',
            'skills/openfoam/SKILL.md': '# OpenFOAM',
            'skills/openfoam/agents/openai.yaml': 'interface: {}',
            'skills/workbench/references/development-handoff.md': '# Handoff',
            **{f'dist/{name}': '// synthetic bundle' for name in packaging.ENTRY_POINTS},
            'LICENSE': 'Synthetic project license',
            'dist/THIRD_PARTY_NOTICES.txt': 'synthetic test notice',
            'dist/setup-host.py': '# synthetic helper',
            'dist/workbench-server.zip': 'synthetic archive bytes',
        }
        for name, content in self.files.items():
            self.write(self.plugin / name, content)
        self.write(self.root / 'release.json', '{"schema_version":1,"version":"0.0.1"}')
        self.write(self.root / 'frontend/package.json', '{"version":"0.0.1"}')
        self.write(self.root / 'frontend/package-lock.json', '{"version":"0.0.1","packages":{"":{"version":"0.0.1"}}}')
        self.write(self.plugin / 'package-lock.json', '{"version":"0.0.1","packages":{"":{"version":"0.0.1"}}}')
        for name in packaging.DELIVERY_DOCS:
            self.write(self.root / name, '# Synthetic guide\n')

    def marketplace(self, *extra):
        tracked = ['plugins/openfoam-workbench/' + name for name in (*self.files, *extra)
                   if name.startswith('skills/')]
        with patch.object(packaging, '_tracked', return_value=tracked):
            return packaging.marketplace_members(self.root)

    @staticmethod
    def write(path, content):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding='utf-8')

    def test_patch_bump_checks_all_inputs_before_writing_and_preserves_dependencies(self):
        for name in packaging.INSTALL_GUIDES:
            self.write(self.root / name, 'Install 0.0.1')
        lock = self.root / 'frontend/package-lock.json'
        self.write(lock, '{"version":"0.0.1","packages":{"":{"version":"0.0.1"},"dep":{"version":"0.0.1"}}}')
        self.write(self.plugin / 'README.md', 'Missing release name')
        with self.assertRaises(ValueError):
            packaging.bump_patch(self.root)
        self.assertEqual('0.0.1', packaging.checked_release(self.root))
        self.write(self.plugin / 'README.md', 'Install 0.0.1')
        self.assertEqual('0.0.2', packaging.bump_patch(self.root))
        self.assertEqual('0.0.1', json.loads(lock.read_text())['packages']['dep']['version'])
        for name in packaging.INSTALL_GUIDES:
            self.assertEqual('Install 0.0.2', (self.root / name).read_text())

    def test_references_and_guides_included_without_private_files(self):
        for name in ('credentials.json', '.env', 'node_modules/secret.js',
                     'dist/debug.log', 'dist/obsolete.cjs', 'skills/workbench/private.json', 'skills/openfoam/agents/local.yaml',
                     'skills/workbench/notes.md', 'skills/workbench/references/untracked.md', 'skills/workbench/references/session.json'):
            self.write(self.plugin / name, 'SENSITIVE_TEST_SENTINEL')
        members = self.marketplace()
        self.assertIn(packaging.HANDOFF_REFERENCE, members)
        self.assertIn('plugins/openfoam-workbench/skills/openfoam/SKILL.md', members)
        self.assertIn('plugins/openfoam-workbench/skills/openfoam/agents/openai.yaml', members)
        self.assertIn('release.json', members)
        for name in packaging.DELIVERY_DOCS:
            self.assertIn(name, members)
        self.assertNotIn(b'SENSITIVE_TEST_SENTINEL', b''.join(members.values()))
        marketplace = json.loads(members['.agents/plugins/marketplace.json'])
        self.assertEqual('openfoam-workbench-preview', marketplace['name'])
        self.assertEqual('./plugins/openfoam-workbench', marketplace['plugins'][0]['source']['path'])
        self.assertIn(b'(docs/engineering/', members['README.md'])

    def test_zip_and_git_tree_have_identical_members_and_deterministic_bytes(self):
        members = self.marketplace()
        first, second = self.root / 'first.zip', self.root / 'second.zip'
        tree = self.root / 'marketplace'
        packaging.write_archive(first, members)
        packaging.write_archive(second, dict(reversed(list(members.items()))))
        packaging.write_marketplace(tree, members)
        self.assertEqual(hashlib.sha256(first.read_bytes()).hexdigest(),
                         hashlib.sha256(second.read_bytes()).hexdigest())
        self.assertEqual(set(members), {p.relative_to(tree).as_posix() for p in tree.rglob('*') if p.is_file()})
        with zipfile.ZipFile(first) as archive:
            self.assertIsNone(archive.testzip())
            self.assertEqual(len(members), len(archive.namelist()))
            for name, data in members.items():
                self.assertEqual(data, archive.read('openfoam-workbench-plugin/' + name))
                self.assertEqual(data, (tree / name).read_bytes())

    def test_existing_tree_and_zip_are_never_overwritten(self):
        tree, archive = self.root / 'kept-tree', self.root / 'kept.zip'
        self.write(tree / 'keep.txt', 'kept')
        self.write(archive, 'kept')
        with self.assertRaises(FileExistsError):
            packaging.write_marketplace(tree, {'keep.txt': b'changed'})
        with self.assertRaises(FileExistsError):
            packaging.write_archive(archive, {'keep.txt': b'changed'})
        self.assertEqual('kept', (tree / 'keep.txt').read_text())
        self.assertEqual('kept', archive.read_text())

    def test_output_symlink_is_not_followed(self):
        target, link = self.root / 'existing', self.root / 'linked'
        target.mkdir()
        link.symlink_to(target, target_is_directory=True)
        with self.assertRaises(FileExistsError):
            packaging.write_marketplace(link, {'unexpected': b'no'})
        self.assertEqual([], list(target.iterdir()))

    def test_unsafe_members_rejected_before_directory_creation(self):
        for name in ('../escape', '/absolute', 'nested/../../escape', 'C:/absolute', 'nested\\escape'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                packaging.write_marketplace(self.root / 'invalid', {name: b'no'})
            self.assertFalse((self.root / 'invalid').exists())

    def test_reference_symlink_is_rejected(self):
        outside = self.root / 'private.md'
        self.write(outside, 'SENSITIVE_TEST_SENTINEL')
        (self.plugin / 'skills/workbench/references/linked.md').symlink_to(outside)
        with self.assertRaisesRegex(ValueError, 'symlink'):
            self.marketplace('skills/workbench/references/linked.md')

    def test_server_bundle_includes_handoff_reference_and_no_case_data(self):
        self.write(self.root / 'backend/main.py', '# synthetic backend')
        self.write(self.root / 'data/cases/private/input', 'SENSITIVE_TEST_SENTINEL')
        output = self.root / 'server.zip'
        with patch.object(packaging.subprocess, 'check_output', return_value='backend/main.py\0'):
            packaging.server_bundle(self.root, output)
            args = packaging.subprocess.check_output.call_args.args[0]
            self.assertIn('--cached', args)
            self.assertNotIn('--others', args)
        with zipfile.ZipFile(output) as archive:
            self.assertIn(packaging.HANDOFF_REFERENCE, archive.namelist())
            self.assertIn('release.json', archive.namelist())
            for name in ('LICENSE', 'THIRD_PARTY_NOTICES.md', 'harness/common/backward_step_COPYING'):
                self.assertIn(name, archive.namelist())
            self.assertIn('docs/engineering/CODEX_DEVELOPMENT_HANDOFF.md', archive.namelist())
            self.assertNotIn('data/cases/private/input', archive.namelist())
            self.assertEqual(b'0.0.1\n', archive.read('WORKBENCH_PLUGIN_RELEASE'))

    def test_real_server_bundle_keeps_all_manifested_viewer_assets(self):
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'server.zip'
            packaging.server_bundle(root, output)
            manifest = json.loads((root / 'frontend/public/yacv/build.json').read_text(encoding='utf-8'))
            with zipfile.ZipFile(output) as archive:
                for name, expected in manifest['artifacts'].items():
                    self.assertEqual(hashlib.sha256(archive.read('frontend/public/yacv/' + name)).hexdigest(), expected, name)
                self.assertIn('tools/requirements-geometry-studio.txt', archive.namelist())
                self.assertIn('frontend/public/demos.html', archive.namelist())
                self.assertFalse(any(path.startswith('scripts/rotor37/') for path in archive.namelist()))
                editor = 'scripts/workbench_local_editor.mjs'
                self.assertEqual((root / editor).read_bytes(), archive.read(editor))
                self.assertIn('examples/geometry-studio/filleted-bracket/model-spec.json', archive.namelist())

    def test_real_server_bundle_keeps_complete_tutorial_projects(self):
        root = Path(__file__).resolve().parents[1]
        tutorials = root / 'examples/tutorial-projects'
        self.assertEqual({'car-aero-tutorial','datacenter-cooling-tutorial','fm-cartons-tutorial','cht-two-layer-tutorial',
                          'electronics-cooling-ventola','urban-heatwave-campus','simple-rotor-tutorial'},
                         {path.parent.name for path in tutorials.glob('*/bundle-manifest.json')})
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'server.zip'
            packaging.server_bundle(root, output)
            with zipfile.ZipFile(output) as archive:
                for source in tutorials.rglob('*'):
                    if source.is_file():
                        name = source.relative_to(root).as_posix()
                        self.assertEqual(source.read_bytes(), archive.read(name), name)

    def test_home_shortcut_matches_one_packaged_launcher(self):
        plugin = Path(__file__).resolve().parents[1] / 'plugins/openfoam-workbench'
        manifest = json.loads((plugin / '.codex-plugin/plugin.json').read_text(encoding='utf-8'))
        self.assertEqual('/openfoam', manifest['interface']['defaultPrompt'][0])
        skills = plugin / manifest['skills']
        launchers = [p for p in skills.glob('*/SKILL.md')
                     if p.parent.name in {'openfoam', 'openfoam-workbench'}]
        self.assertEqual([skills / 'openfoam/SKILL.md'], launchers)
        launcher = launchers[0].read_text(encoding='utf-8')
        self.assertIn('name: openfoam\n', launcher)
        self.assertIn('/openfoam-workbench', launcher)
        self.assertIn('workbench_launch({})', launcher)
        self.assertTrue((skills / 'openfoam/agents/openai.yaml').is_file())

    def test_plugin_readme_links_ship_in_the_marketplace(self):
        root = Path(__file__).resolve().parents[1]
        readme = (root / 'plugins/openfoam-workbench/README.md').read_text()
        guides = re.findall(r'\]\(\.\./\.\./(docs/[^)#]+)', readme)
        self.assertTrue(guides)
        self.assertFalse(set(guides) - set(packaging.DELIVERY_DOCS))

    def test_real_skill_links_to_packaged_reference(self):
        root = Path(__file__).resolve().parents[1]
        skill = root / 'plugins/openfoam-workbench/skills/workbench/SKILL.md'
        reference = root / packaging.HANDOFF_REFERENCE
        self.assertIn('(references/development-handoff.md)', skill.read_text(encoding='utf-8'))
        self.assertTrue(reference.is_file())
        self.assertIn('Planned, Not Available', reference.read_text(encoding='utf-8'))

    def test_cli_rejects_existing_or_overlapping_outputs_before_build(self):
        existing = self.root / 'existing'
        existing.mkdir()
        for tree, archive in ((existing, self.root / 'unused.zip'),
                              (self.root / 'new-tree', self.root / 'new-tree/inside.zip')):
            with self.subTest(tree=tree), patch('sys.argv', [
                'package_codex_plugin.py', '--output', str(archive), '--marketplace-output', str(tree)
            ]), patch.object(packaging.subprocess, 'run') as build, patch('sys.stderr'):
                with self.assertRaises(SystemExit) as error:
                    packaging.main()
                self.assertEqual(2, error.exception.code)
                build.assert_not_called()
                self.assertFalse(archive.exists())


if __name__ == '__main__':
    unittest.main()
