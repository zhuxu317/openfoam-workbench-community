"""Shipped viewer integrity and reproducible source provenance, without a browser."""
import hashlib
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


class YacvVendorTests(unittest.TestCase):
    def test_shipped_assets_match_the_pinned_source_export(self):
        root = ROOT / 'frontend/public/yacv'
        manifest = json.loads((root / 'build.json').read_text())
        sha = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
        self.assertEqual(manifest['revision'], '5d2c0cd5fec8c94f0f5c245bfe18863cde4746c6')
        self.assertEqual(manifest['patch_sha256'], sha(ROOT / 'tools/yacv/workbench.patch'))
        self.assertEqual(manifest['status'], 'exported')
        self.assertTrue(manifest['small_build'])
        actual = {p.relative_to(root).as_posix() for p in root.rglob('*') if p.is_file() and p.name != 'build.json'}
        self.assertEqual(actual, set(manifest['artifacts']))
        for name, expected in manifest['artifacts'].items():
            path = (root / name).resolve()
            self.assertTrue(path.is_relative_to(root.resolve()))
            self.assertEqual(sha(path), expected, name)
            self.assertNotEqual(path.suffix, '.map')
        self.assertTrue((root / 'YACV-LICENSE').is_file())
        self.assertIn('workbench-bridge.js', (root / 'index.html').read_text())


if __name__ == '__main__':
    unittest.main()
