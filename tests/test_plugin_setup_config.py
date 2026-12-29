import importlib.util
from pathlib import Path
import shutil
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('plugin_setup_host', ROOT / 'plugins/openfoam-workbench/scripts/setup-host.py')
setup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(setup)


class PluginSetupConfigTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / 'backend').mkdir()
        (self.root / 'backend/main.py').write_text('')
        (self.root / 'scripts').mkdir()
        shutil.copy2(ROOT / 'scripts/workbench.py', self.root / 'scripts/workbench.py')

    def test_optional_paths_stay_unknown_and_update_requires_revision(self):
        info = setup.configure_tools(self.root, {})
        self.assertEqual('configuration', info['state'])
        self.assertIsNone(info['tools']['paraview'])
        self.assertFalse((self.root / '.workbench-machine.json').exists())
        proposed = {'paraview': '/opt/paraview/bin/paraview', 'freecad_cmd': None}
        self.assertEqual('confirmation_required', setup.configure_tools(self.root, {'tools': proposed})['state'])
        self.assertEqual('configuration_conflict', setup.configure_tools(self.root, {'tools': proposed, 'confirm': True})['state'])
        applied = setup.configure_tools(self.root, {'tools': proposed, 'confirm': True, 'expected_revision': info['config_revision']})
        self.assertEqual('configured', applied['state'])
        self.assertTrue(applied['restart_required'])
        self.assertEqual('missing', next(c for c in applied['diagnostics']['checks'] if c['tool'] == 'paraview')['status'])
        self.assertIsNone(applied['tools']['openfoam_root'])
        self.assertNotEqual(applied['config_revision'], info['config_revision'])

    def test_unknown_keys_and_symlinks_rejected(self):
        with self.assertRaises(ValueError):
            setup.configure_tools(self.root, {'tools': {'arbitrary_command': 'x'}})
        with self.assertRaises(ValueError):
            setup.configure_tools(self.root, {'tools': {'paraview': '/tmp/a;bad'}})
        (self.root / '.workbench-machine.json').symlink_to(self.root / 'outside')
        with self.assertRaises(ValueError):
            setup.configure_tools(self.root, {})
