import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from xml.etree import ElementTree

from scripts.package_codex_plugin import checked_release


ROOT = Path(__file__).resolve().parents[1]


class ReleaseContractTests(unittest.TestCase):
    def test_all_delivered_components_match_release(self):
        self.assertEqual(checked_release(ROOT), json.loads((ROOT / 'release.json').read_text())['version'])

    def test_license_scope_and_package_metadata(self):
        license_text = (ROOT / 'LICENSE').read_bytes()
        self.assertIn(b'MIT License', license_text)
        self.assertIn('OpenFOAM-derived', (ROOT / 'THIRD_PARTY_NOTICES.md').read_text())
        for folder in ('frontend', 'plugins/openfoam-workbench', 'vscode-extension'):
            base = ROOT / folder
            self.assertEqual('MIT', json.loads((base / 'package.json').read_text())['license'], folder)
            lock = json.loads((base / 'package-lock.json').read_text())
            self.assertEqual('MIT', lock['packages']['']['license'], folder)
            if folder != 'frontend':
                self.assertEqual(license_text, (base / 'LICENSE').read_bytes())

    def test_current_install_guides_use_the_release_archive_name(self):
        version = checked_release(ROOT)
        for file in ('docs/CODEX_PLUGIN_CLIENT_INSTALL.md', 'plugins/openfoam-workbench/README.md'):
            guide = (ROOT / file).read_text()
            self.assertIn(f'openfoam-workbench-plugin-{version}-preview.zip', guide, file)
        self.assertIn(f'**{version}**', (ROOT / 'docs/CODEX_PLUGIN_CLIENT_INSTALL.md').read_text())

    def test_repo_marketplace_points_at_tracked_plugin_source(self):
        marketplace = json.loads((ROOT / '.agents/plugins/marketplace.json').read_text())
        self.assertEqual('openfoam-workbench-preview', marketplace['name'])
        self.assertEqual('openfoam-workbench', marketplace['plugins'][0]['name'])
        self.assertEqual('./plugins/openfoam-workbench', marketplace['plugins'][0]['source']['path'])
        self.assertTrue((ROOT / marketplace['plugins'][0]['source']['path']).is_dir())

    def test_mismatched_component_is_rejected(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            names = (
                'release.json', 'frontend/package.json', 'frontend/package-lock.json',
                'plugins/openfoam-workbench/package.json',
                'plugins/openfoam-workbench/package-lock.json',
                'plugins/openfoam-workbench/plugin.json',
                'plugins/openfoam-workbench/.codex-plugin/plugin.json',
            )
            for name in names:
                target = root / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes((ROOT / name).read_bytes())
            manifest = root / 'plugins/openfoam-workbench/plugin.json'
            value = json.loads(manifest.read_text())
            value['version'] = '0.0.0'
            manifest.write_text(json.dumps(value))
            with self.assertRaisesRegex(ValueError, 'Release version mismatch'):
                checked_release(root)
            manifest.write_bytes((ROOT / manifest.relative_to(root)).read_bytes())
            lock = root / 'frontend/package-lock.json'
            value = json.loads(lock.read_text())
            value['packages']['']['version'] = '0.0.0'
            lock.write_text(json.dumps(value))
            with self.assertRaisesRegex(ValueError, 'Release version mismatch: frontend/package-lock.json'):
                checked_release(root)

    def test_published_examples_match_source_receipts(self):
        for receipt in (ROOT / 'examples/tutorial-projects').glob('*/bundle-manifest.json'):
            files = json.loads(receipt.read_text())['files']
            case = receipt.parent / 'case'
            for name, digest in files.items():
                path = case / name
                with self.subTest(source=path.relative_to(ROOT)):
                    self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), digest)

    def test_gallery_uses_self_contained_template_drawings(self):
        assets = ROOT / 'frontend/src/assets/template-covers'
        for preview, template in [('francis', 'francis99'), ('cooling', 'electronics-cooling-ventola')]:
            gallery = ROOT / 'frontend/public/demos' / f'{preview}.svg'
            self.assertEqual(gallery.read_bytes(), (assets / f'{template}.svg').read_bytes())
        for path in assets.glob('*.svg'):
            with self.subTest(drawing=path.name):
                for element in ElementTree.parse(path).iter():
                    self.assertNotIn(element.tag.split('}')[-1], ('image', 'script', 'foreignObject'))
                    for key, value in element.attrib.items():
                        if key.split('}')[-1] == 'href':
                            self.assertTrue(value.startswith('#'), value)
