import fcntl
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from core import runtime_identity


class RuntimeIdentityTests(unittest.TestCase):
    def tearDown(self):
        runtime_identity.release_workspace_lock()

    def test_case_root_lock_rejects_a_second_backend_and_recovers(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            lock_path = root / '.prepfoam/backend.lock'
            lock_path.parent.mkdir()
            with lock_path.open('w') as owner:
                fcntl.flock(owner, fcntl.LOCK_EX | fcntl.LOCK_NB)
                with self.assertRaisesRegex(RuntimeError, 'Another Workbench backend'):
                    runtime_identity.acquire_workspace_lock(root)
                fcntl.flock(owner, fcntl.LOCK_UN)
            runtime_identity.acquire_workspace_lock(root)
            self.assertEqual('held', runtime_identity.identity()['workspace_lock'])
            runtime_identity.release_workspace_lock()
            self.assertEqual('not_enforced', runtime_identity.identity()['workspace_lock'])

    def test_preview_readiness_requires_entry_script_and_history(self):
        with TemporaryDirectory() as tmp, patch.dict(os.environ, {'PREPFOAM_FRONTEND_MODE':'preview'}), \
                patch.object(runtime_identity,'PROJECT_ROOT',Path(tmp)), \
                patch.object(runtime_identity,'DEFAULT_CASES_ROOT',Path(tmp)), \
                patch('core.jobs.history_available',return_value=True) as db:
            dist = Path(tmp)/'frontend/dist'
            (dist/'.vite').mkdir(parents=True)
            self.assertFalse(runtime_identity.readiness()['ready'])
            (dist/'.vite/manifest.json').write_text('{"index.html":{"file":"entry.js"}}')
            (dist/'index.html').write_text('<script src="entry.js"></script>')
            self.assertFalse(runtime_identity.readiness()['checks']['main_script'])
            (dist/'entry.js').write_text('export {}')
            self.assertTrue(runtime_identity.readiness()['ready'])
            db.return_value = False
            self.assertFalse(runtime_identity.readiness()['ready'])

    def test_identity_does_not_invent_ports_or_frontend_build(self):
        with patch.dict(os.environ, {'PREPFOAM_BACKEND_PORT': '8017', 'PREPFOAM_FRONTEND_PORT': 'not-a-port',
                                     'PREPFOAM_FRONTEND_MODE': 'dev'}):
            result = runtime_identity.identity()
        self.assertEqual(8017, result['backend_port'])
        self.assertIsNone(result['frontend_port'])
        self.assertEqual('dev', result['frontend_build']['mode'])
        self.assertIsNone(result['frontend_build']['build_sha256'])
        self.assertIsInstance(result['source_dirty'], bool)


if __name__ == '__main__':
    unittest.main()
