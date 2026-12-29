from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from api import case as api
from core import case_paths


class NativePreviewTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.case = root / 'raw'
        for part in ('system', '0.orig', 'constant', '0.04/plate'):
            (self.case / part).mkdir(parents=True)
        (self.case / 'system/controlDict').write_text('application simpleFoam;')
        (self.case / '0.04/plate/T').write_text('internalField uniform 329;')
        for obj, attr in ((case_paths, 'DEFAULT_CASES_ROOT'), (api, 'CASES_ROOT')):
            mock = patch.object(obj, attr, root)
            mock.start()
            self.addCleanup(mock.stop)
        app = FastAPI()
        app.include_router(api.router)
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def read(self, entry='', **kwargs):
        return self.client.get('/case/native-preview', params={'case_path': str(self.case), 'entry': entry, **kwargs})

    def test_native_reads_leave_original_unchanged(self):
        def snapshot():
            return {p.relative_to(self.case): p.read_bytes() if p.is_file() else None for p in self.case.rglob('*')}
        macro = self.case / 'system/blockMeshDict.m4'
        macro.write_text("syscmd(touch DANGER)")
        before = snapshot()
        self.assertTrue(api.list_loadable_cases()['cases'][0]['native_browse'])
        self.assertTrue(self.read(check_mesh=True).json()['browse_first'])
        self.assertIn('0.04', [e['name'] for e in self.read().json()['entries']])
        self.assertEqual(self.read('system/blockMeshDict.m4').json()['text'], macro.read_text())
        self.assertEqual(self.read('0.04/plate/T').json()['text'], 'internalField uniform 329;')
        self.assertEqual(before, snapshot())

    def test_only_unsupported_geometry_redirects(self):
        for text, expected in [('vertices ((1 0 $z));', True), ('vertices ((0 0 0)); patches ();', True),
                               ('vertices ((0 0 0)); // $z\nblocks (hex $grading);', False)]:
            (self.case / 'system/blockMeshDict').write_text(text)
            self.assertEqual(self.read(check_mesh=True).json()['browse_first'], expected)

    def test_rejects_traversal_links_and_limits_reads(self):
        (self.case / 'system/link').symlink_to(self.case / '0.orig', target_is_directory=True)
        (self.case / 'system/out').symlink_to(self.case / 'system/controlDict')
        for key in ('../etc/passwd', '/etc', 'system//controlDict', 'system/.secret', 'Allrun', 'system/link/U', 'system/out'):
            self.assertIn(self.read(key).status_code, (400, 404), key)
        (self.case / '0.orig/U').write_bytes(b'\0binary')
        self.assertTrue(self.read('0.orig/U').json()['binary'])
        (self.case / '0.orig/U').write_text('1' * 300000)
        data = self.read('0.orig/U').json()
        self.assertTrue(data['truncated'])
        self.assertEqual(len(data['text']), 262144)
